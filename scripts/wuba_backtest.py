#!/usr/bin/env python3
"""
雾吧组合 · A股四策略历史回测引擎 (无未来函数 · 含T+1与印花税佣金)

核心规则：
  1. T 日收盘触发信号 -> T+1 日开盘价买入（若一字涨停买不进则跳过）。
  2. 严格遵守 A 股 T+1：买入当天不可卖出，T+2 起检查止损/追踪止盈/到期平仓。
  3. 交易成本：买入佣金 0.025%，卖出佣金 0.025% + 印花税 0.05%，双边各计滑点 0.08%。
  4. 风控模型联动 investor_profile.md：基于 ATR14 设定硬止损，盈利达标后触发保本追踪止盈。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
from typing import Any

import numpy as np
import pandas as pd

from wuba_indicators import (
    STRATEGY_META,
    build_feature_frame,
    compute_market_regime_series,
    fetch_a_daily_kline,
    is_20pct_board,
    resolve_a_symbol,
)
from wuba_screener import A_CORE_UNIVERSE

BUY_FEE = 0.00025 + 0.0008   # 买入佣金 + 滑点
SELL_FEE = 0.00075 + 0.0008  # 卖出佣金 + 印花税 + 滑点


def backtest_single_stock(
    code: str,
    name: str,
    strategy: str,
    days: int = 420,
    regime_df: pd.DataFrame | None = None,
    use_regime: bool = True,
) -> dict[str, Any]:
    """对单只股票按指定雾吧策略进行历史逐笔信号回测（支持大盘温度开关滤网）。"""
    df_raw = fetch_a_daily_kline(code, days=days)
    if df_raw.empty or len(df_raw) < 90:
        return {"code": code, "name": name, "strategy": strategy, "trades": [], "summary": {}}

    d = build_feature_frame(df_raw, code=code)
    scale_map: dict[str, float] = {}
    if use_regime and regime_df is not None and not regime_df.empty:
        scale_col = f"pos_scale_{strategy}"
        if scale_col in regime_df.columns:
            scale_map = dict(zip(regime_df["date"].astype(str), regime_df[scale_col].astype(float)))

    sig_col = f"sig_{strategy}"
    meta = STRATEGY_META[strategy]
    max_hold = meta["hold_days"][1]
    atr_mult = meta["stop_atr_mult"]
    limit_pct = 19.5 if is_20pct_board(code) else 9.7

    trades: list[dict[str, Any]] = []
    n = len(d)
    i = 60  # 前60天用于指标预热
    while i < n - 2:
        if not bool(d.loc[i, sig_col]):
            i += 1
            continue

        sig_date = str(d.loc[i, "date"])
        scale = scale_map.get(sig_date, 1.0) if (use_regime and scale_map) else 1.0
        if scale <= 0.0:
            i += 1
            continue

        # T+1 开盘买入，检查是否一字涨停买不进
        entry_idx = i + 1
        prev_close = float(d.loc[i, "close"])
        entry_open = float(d.loc[entry_idx, "open"])
        entry_high = float(d.loc[entry_idx, "high"])
        entry_low = float(d.loc[entry_idx, "low"])
        if entry_open >= prev_close * (1 + limit_pct / 100.0) and entry_high == entry_low:
            i += 1
            continue

        atr = float(d.loc[i, "atr14"]) if pd.notna(d.loc[i, "atr14"]) else entry_open * 0.03
        stop_pct = min(0.10, max(0.055, (atr * max(atr_mult, 1.8)) / entry_open))
        stop_price = entry_open * (1.0 - stop_pct)
        target_price = entry_open * (1.0 + stop_pct * meta["target_rr"][1])
        trail_trigger = entry_open * 1.05
        highest_since_entry = entry_high
        trailing_active = False

        exit_idx = min(n - 1, entry_idx + max_hold)
        exit_price = float(d.loc[exit_idx, "close"])
        exit_reason = "持有期满平仓"

        # A 股 T+1：从 entry_idx + 1 开始监控出场（日内防爆仓硬止损 + 收盘破位/移动止盈）
        for j in range(entry_idx + 1, min(n, entry_idx + max_hold + 1)):
            row_o = float(d.loc[j, "open"])
            row_h = float(d.loc[j, "high"])
            row_l = float(d.loc[j, "low"])
            row_c = float(d.loc[j, "close"])
            prev_c_j = float(d.loc[j - 1, "close"])
            ma10_j = float(d.loc[j, "ma10"]) if pd.notna(d.loc[j, "ma10"]) else row_c

            # 跌停一字板无法卖出时顺延
            is_limit_down_locked = (row_c <= prev_c_j * (1 - limit_pct / 100.0)) and (row_h == row_l)
            if is_limit_down_locked:
                continue

            highest_since_entry = max(highest_since_entry, row_h)
            if highest_since_entry >= trail_trigger:
                trailing_active = True

            # 1. 日内触及硬止损（防突发大跌）
            if row_l <= stop_price:
                exit_idx = j
                exit_price = min(row_o, stop_price)
                exit_reason = "触发硬止损"
                break
            # 2. 达到第二止盈目标
            if row_h >= target_price:
                exit_idx = j
                exit_price = max(row_o, target_price)
                exit_reason = "达到第二目标止盈"
                break
            # 3. 已启动移动止盈(浮盈曾≥5%)后，若收盘回撤超 1.6*ATR 或跌破成本+1.5%，收盘止盈
            if trailing_active:
                trail_line = max(entry_open * 1.015, highest_since_entry - atr * 1.6)
                if row_c <= trail_line:
                    exit_idx = j
                    exit_price = row_c
                    exit_reason = "追踪止盈出场"
                    break
            # 4. 持有3天以上若收盘连续弱于 MA10 且亏损，提前趋势止损
            if (j - entry_idx) >= 3 and row_c < ma10_j * 0.985 and row_c < entry_open * 0.97:
                exit_idx = j
                exit_price = row_c
                exit_reason = "跌破MA10趋势止损"
                break
            if j == min(n - 1, entry_idx + max_hold):
                exit_idx = j
                exit_price = row_c
                exit_reason = "持有期满平仓"

        gross_ret = (exit_price / entry_open) - 1.0
        net_ret = ((exit_price * (1.0 - SELL_FEE)) / (entry_open * (1.0 + BUY_FEE))) - 1.0
        trades.append(
            {
                "code": code,
                "name": name,
                "strategy": strategy,
                "signal_date": str(d.loc[i, "date"]),
                "entry_date": str(d.loc[entry_idx, "date"]),
                "entry_price": round(entry_open, 2),
                "exit_date": str(d.loc[exit_idx, "date"]),
                "exit_price": round(exit_price, 2),
                "hold_days": int(exit_idx - entry_idx),
                "gross_ret_pct": round(gross_ret * 100, 2),
                "net_ret_pct": round(net_ret * 100, 2),
                "pos_scale": round(scale, 2),
                "exit_reason": exit_reason,
            }
        )
        i = exit_idx + 1

    return {
        "code": code,
        "name": name,
        "strategy": strategy,
        "trades": trades,
        "summary": summarize_trades(trades),
    }


def summarize_trades(trades: list[dict[str, Any]], pos_weight: float = 0.15) -> dict[str, Any]:
    """统计交易绩效指标并构建等权/单笔仓位净值曲线。"""
    if not trades:
        return {
            "trade_count": 0,
            "win_rate_pct": 0.0,
            "avg_ret_pct": 0.0,
            "profit_factor": 0.0,
            "payoff_ratio": 0.0,
            "total_compounded_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "avg_hold_days": 0.0,
            "equity_curve": [],
        }

    ordered = sorted(trades, key=lambda x: x["exit_date"])
    rets = [t["net_ret_pct"] / 100.0 for t in ordered]
    wins = [r for r in rets if r > 0]
    losses = [r for r in rets if r <= 0]

    win_rate = len(wins) / len(rets) * 100.0
    avg_win = float(np.mean(wins)) if wins else 0.0
    avg_loss = abs(float(np.mean(losses))) if losses else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else (9.99 if avg_win > 0 else 0.0)
    sum_win = sum(wins)
    sum_loss = abs(sum(losses))
    profit_factor = (sum_win / sum_loss) if sum_loss > 0 else (9.99 if sum_win > 0 else 0.0)

    # 按单笔 15% * 大盘温度系数 模拟组合净值曲线（避免单次全仓失真）
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    curve = [{"date": ordered[0]["entry_date"], "nav": 1.0}]
    for t in ordered:
        scale = float(t.get("pos_scale", 1.0))
        r = (t["net_ret_pct"] / 100.0) * (pos_weight * scale)
        equity *= (1.0 + r)
        peak = max(peak, equity)
        dd = (equity / peak - 1.0) * 100.0
        max_dd = min(max_dd, dd)
        curve.append({"date": t["exit_date"], "nav": round(equity, 4)})

    return {
        "trade_count": len(ordered),
        "win_rate_pct": round(win_rate, 1),
        "avg_ret_pct": round(float(np.mean(rets)) * 100, 2),
        "profit_factor": round(profit_factor, 2),
        "payoff_ratio": round(payoff_ratio, 2),
        "total_compounded_pct": round((equity - 1.0) * 100, 2),
        "max_drawdown_pct": round(abs(max_dd), 2),
        "avg_hold_days": round(float(np.mean([t["hold_days"] for t in ordered])), 1),
        "equity_curve": curve,
    }


def run_portfolio_backtest(
    codes: list[str] | None = None,
    strategies: list[str] | None = None,
    days: int = 420,
    use_regime: bool = True,
) -> dict[str, Any]:
    """对股票池运行四大策略横向对比回测。"""
    # 跨全赛道均匀抽样 28 只代表股，避免单一行业周期失真
    target_codes = codes or A_CORE_UNIVERSE[::3][:28]
    target_strats = strategies or ["ultrashort", "bottom", "relay", "breakout"]
    regime_df = compute_market_regime_series(days=days + 100) if use_regime else pd.DataFrame()

    # 并发拉取并缓存 K 线
    resolved: list[tuple[str, str]] = []
    for sym in target_codes:
        try:
            c, n = resolve_a_symbol(sym)
            resolved.append((c, n))
        except Exception:
            continue

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(lambda item: fetch_a_daily_kline(item[0], days=days), resolved))

    results: dict[str, Any] = {}
    for skey in target_strats:
        all_trades: list[dict[str, Any]] = []
        for c, n in resolved:
            res = backtest_single_stock(c, n, skey, days=days, regime_df=regime_df, use_regime=use_regime)
            all_trades.extend(res["trades"])
        summary = summarize_trades(all_trades, pos_weight=0.15)
        results[skey] = {
            "strategy_name": STRATEGY_META[skey]["name"],
            "summary": summary,
            "recent_trades": sorted(all_trades, key=lambda x: x["exit_date"], reverse=True)[:15],
        }

    return {
        "stock_count": len(resolved),
        "days": days,
        "use_regime": use_regime,
        "strategies": results,
    }


def render_backtest_markdown(bt_data: dict[str, Any]) -> str:
    mode_tag = "已启用大盘牛熊温度开关" if bt_data.get("use_regime", True) else "未启用择时（裸跑对比）"
    lines = [
        f"# 雾吧组合 · 四策略历史回测报告（样本 {bt_data['stock_count']} 只 · 近 {bt_data['days']} 天 · {mode_tag}）",
        "",
        "> 回测口径：T日信号 -> T+1开盘买入（过滤一字涨停）；遵守A股T+1制度；扣除佣金/印花税/滑点；单笔模拟仓位 15%。",
        "",
    ]
    rows = []
    for skey, info in bt_data["strategies"].items():
        s = info["summary"]
        rows.append(
            {
                "策略": info["strategy_name"],
                "触发笔数": s["trade_count"],
                "胜率(%)": s["win_rate_pct"],
                "单笔均收益(%)": s["avg_ret_pct"],
                "盈亏比": s["payoff_ratio"],
                "利润因子": s["profit_factor"],
                "组合累计收益(%)": s["total_compounded_pct"],
                "最大回撤(%)": s["max_drawdown_pct"],
                "平均持股(天)": s["avg_hold_days"],
            }
        )
    lines.append(pd.DataFrame(rows).to_markdown(index=False))
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="雾吧组合 · A股策略历史回测引擎")
    parser.add_argument("--symbols", nargs="*", help="指定回测股票代码或名称（默认核心池前24只）")
    parser.add_argument("--strategy", choices=["all", "ultrashort", "bottom", "relay", "breakout"], default="all")
    parser.add_argument("--days", type=int, default=420)
    parser.add_argument("--no-regime", action="store_true", help="关闭大盘温度开关做裸跑对比")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    strats = ["ultrashort", "bottom", "relay", "breakout"] if args.strategy == "all" else [args.strategy]
    res = run_portfolio_backtest(codes=args.symbols, strategies=strats, days=args.days, use_regime=not args.no_regime)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(render_backtest_markdown(res))


if __name__ == "__main__":
    main()
