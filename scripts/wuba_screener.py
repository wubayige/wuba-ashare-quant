#!/usr/bin/env python3
"""
雾吧组合 · A股每日量化选股与交易终端信号导出引擎

功能：
  1. 动态构建 A 股候选池（优先全市场快照初筛 -> 东财限流时自动切换同花顺风口领涨股 + 全赛道高流动性核心池 + 用户自选池）。
  2. 并发运行《雾吧组合》四大策略量化打分：超短 / 底部潜伏 / 顺势中继 / 强势突破。
  3. 自动导出兼容第三方交易终端的信号文件（QMT/PTrade 指令 CSV + 同花顺自选股 TXT）。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

import akshare as ak
import pandas as pd

from wuba_indicators import (
    ROOT_DIR,
    STRATEGY_META,
    evaluate_wuba_stock,
    get_a_code_name_map,
    get_hot_sectors_context,
    get_margin_snapshot,
    get_market_regime,
    load_strategy_weights,
    normalize_a_code,
    safe_float,
)

SIGNALS_DIR = ROOT_DIR / "reports" / "signals"
SIGNALS_DIR.mkdir(parents=True, exist_ok=True)
WATCHLIST_PATH = ROOT_DIR / "profile" / "wuba_watchlist.txt"

# A 股全赛道高流动性代表股票池（覆盖AI算力/半导体/机器人/消费电子/新能源/军工/医药/金融/周期/消费，共90+核心标的）
A_CORE_UNIVERSE: list[str] = [
    # 半导体与算力/AI硬件
    "688981", "688256", "002371", "300308", "300502", "601138", "002463", "603986",
    "688041", "688012", "300474", "002049", "600584", "688008", "300394", "002916",
    # 软件AI应用/信创/云计算
    "002230", "688111", "300033", "300418", "600588", "002415", "002236", "300496",
    # 机器人/工业母机/高端制造
    "002050", "601689", "300124", "688017", "002896", "300024", "601100", "002472",
    # 消费电子/汽车智能化
    "002475", "002594", "601127", "000625", "600660", "601799", "002241", "300433",
    # 新能源/锂电/光伏/电力设备
    "300750", "300274", "601012", "002459", "600406", "002709", "300014", "600089",
    # 军工/低空经济/商业航天
    "600893", "002179", "600760", "000768", "002025", "300775", "688122", "600118",
    # 医药/创新药/医疗器械
    "600276", "300760", "603259", "300015", "000963", "688271", "300759", "002007",
    # 券商/金融科技/银行保险
    "300059", "600030", "601318", "600036", "601688", "601166", "601601", "300033",
    # 资源周期/有色煤炭/化工/航运
    "601899", "603993", "600547", "601088", "600309", "601919", "601600", "600028",
    # 消费/家电/红利公用事业
    "600519", "000858", "000568", "000333", "000651", "600887", "600900", "600941",
]


def load_user_watchlist() -> list[str]:
    """读取用户自定义自选池（如有 profile/wuba_watchlist.txt）。"""
    if not WATCHLIST_PATH.exists():
        return []
    codes: list[str] = []
    for line in WATCHLIST_PATH.read_text(encoding="utf-8").splitlines():
        item = line.strip().split("#")[0].strip()
        if item:
            c = normalize_a_code(item)
            if c.isdigit() and len(c) == 6:
                codes.append(c)
    return codes


def build_daily_universe(
    min_cap_yi: float = 40.0,
    max_candidates: int = 120,
    extra_symbols: list[str] | None = None,
) -> tuple[list[str], str]:
    """
    构建当日选股候选股票池：
      - 优先尝试东财全市场快照初筛活跃且流动性好的标的；
      - 若东财限流，自动回退为：用户自选 + 同花顺当日行业领涨股 + 全赛道核心池。
    """
    code_name = get_a_code_name_map()
    name_to_code = {v: k for k, v in code_name.items()}
    pool: list[str] = []
    seen: set[str] = set()

    def add_code(c: str) -> None:
        nc = normalize_a_code(c)
        if nc.isdigit() and len(nc) == 6 and nc not in seen:
            nm = code_name.get(nc, "")
            if "ST" in nm or "退" in nm:
                return
            seen.add(nc)
            pool.append(nc)

    if extra_symbols:
        for s in extra_symbols:
            nc = normalize_a_code(s)
            if nc.isdigit() and len(nc) == 6:
                add_code(nc)
            elif s in name_to_code:
                add_code(name_to_code[s])

    for uc in load_user_watchlist():
        add_code(uc)

    source_desc = ""
    try:
        spot = ak.stock_zh_a_spot_em()
        if spot is not None and not spot.empty:
            for col in ("最新价", "涨跌幅", "换手率", "总市值", "成交额", "量比"):
                if col in spot.columns:
                    spot[col] = pd.to_numeric(spot[col], errors="coerce")
            spot = spot[~spot["名称"].astype(str).str.contains("ST|退", na=False)]
            spot = spot[
                (spot["最新价"] > 2.5)
                & (spot["总市值"] >= min_cap_yi * 1e8)
                & (spot["成交额"] >= 1.5e8)
            ].copy()

            # 分别从动量/放量/超跌三类各取前 40 只合成高质量初筛池
            spot_hot = spot.sort_values(["量比", "成交额"], ascending=False).head(45)
            spot_up = spot[(spot["涨跌幅"] > 1.5) & (spot["涨跌幅"] < 19.5)].sort_values("成交额", ascending=False).head(40)
            spot_dip = spot[spot["涨跌幅"].between(-7.0, 2.0)].sort_values("换手率", ascending=False).head(35)
            for df_part in (spot_hot, spot_up, spot_dip):
                for c in df_part["代码"].astype(str).tolist():
                    add_code(c)
            source_desc = f"全市场实时快照初筛({len(pool)}只)"
    except Exception:
        pass

    # 注入同花顺当日风口领涨股
    hot_ctx = get_hot_sectors_context()
    for leader_name in hot_ctx.get("hot_leaders", []):
        if leader_name in name_to_code:
            add_code(name_to_code[leader_name])

    # 补齐核心全赛道高流动性股池
    for core_c in A_CORE_UNIVERSE:
        add_code(core_c)
        if len(pool) >= max_candidates:
            break

    if not source_desc:
        source_desc = f"同花顺风口领涨+全赛道高流动性核心池({len(pool)}只)"

    return pool[:max_candidates], source_desc


def _to_terminal_symbol(code: str) -> str:
    """转换为 QMT / PTrade 标准后缀代码 (600519.SH / 000001.SZ / 8xxxxx.BJ)。"""
    if code.startswith(("6", "9")):
        return f"{code}.SH"
    if code.startswith(("4", "8")):
        return f"{code}.BJ"
    return f"{code}.SZ"


def run_daily_scan(
    strategies: list[str] | None = None,
    top_per_strategy: int = 5,
    min_score: float = 55.0,
    min_star: float = 2.5,
    max_candidates: int = 100,
    include_fundamentals: bool = True,
    extra_symbols: list[str] | None = None,
) -> dict[str, Any]:
    """
    执行一次完整的雾吧每日选股扫描，并导出信号与报告。
    """
    target_strats = strategies or ["ultrashort", "bottom", "relay", "breakout"]
    regime_info = get_market_regime()
    hot_ctx = get_hot_sectors_context()
    margin_map = get_margin_snapshot()
    weights_loaded = bool(load_strategy_weights())
    universe, universe_desc = build_daily_universe(
        max_candidates=max_candidates,
        extra_symbols=extra_symbols,
    )

    evaluated: list[dict[str, Any]] = []
    errors: list[str] = []

    def _worker(c: str) -> dict[str, Any] | None:
        return evaluate_wuba_stock(
            c,
            hot_ctx=hot_ctx,
            margin_map=margin_map,
            include_fundamentals=include_fundamentals,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        fut_map = {ex.submit(_worker, c): c for c in universe}
        for fut in concurrent.futures.as_completed(fut_map):
            c = fut_map[fut]
            try:
                res = fut.result()
                if res is not None:
                    evaluated.append(res)
            except Exception as e:
                errors.append(f"{c}: {e}")

    # 过滤掉基本面低于最低星级要求或一字涨停买不进的标的
    picks_by_strategy: dict[str, list[dict[str, Any]]] = {}
    all_signal_rows: list[dict[str, Any]] = []

    for skey in target_strats:
        regime_scale = float(regime_info.get("strategy_scales", {}).get(skey, 1.0))
        candidates: list[dict[str, Any]] = []
        for item in evaluated:
            if item["is_limit_up_locked"]:
                continue
            # 过滤收盘涨停封板标的（实盘无法立即买入）
            limit_th = 19.6 if item.get("is_20pct_board") else 9.8
            if item["pct_1d"] >= limit_th:
                continue
            # 策略纪律约束：底部潜伏不追当日暴涨股，顺势中继不追暴拉股
            if skey == "bottom" and (item["pct_1d"] > 6.5 or item.get("drawdown_120", 0) > -12.0):
                continue
            if skey == "relay" and item["pct_1d"] > 7.5:
                continue
            star = item["fundamentals"].get("star_rating", 3.0)
            if star < min_star:
                continue
            sc_info = item["strategies"][skey]
            sc = sc_info["score"]
            # 当大盘偏弱(scale<0.5)时自动提高入选分门槛 +5 分，优中选优
            eff_min_score = min_score + (5.0 if regime_scale <= 0.5 else 0.0)
            if sc < eff_min_score:
                continue
            # 基于当前指定策略计算专属止损/目标位与仓位，并乘以大盘温度开关系数
            meta = STRATEGY_META[skey]
            close_p = item["close"]
            atr14 = item["atr14"]
            stop_pct = min(0.10, max(0.035, (atr14 * meta["stop_atr_mult"]) / close_p))
            stop_price = round(close_p * (1.0 - stop_pct), 2)
            risk_ps = close_p - stop_price
            tp1 = round(close_p + risk_ps * meta["target_rr"][0], 2)
            tp2 = round(close_p + risk_ps * meta["target_rr"][1], 2)
            max_pos = min(20.0, round(2.5 / stop_pct, 1))
            base_pos = max_pos * min(1.0, max(0.45, sc / 85.0))
            rec_pos = round(base_pos * regime_scale, 1)

            candidates.append(
                {
                    "code": item["code"],
                    "terminal_code": _to_terminal_symbol(item["code"]),
                    "name": item["name"],
                    "trade_date": item["trade_date"],
                    "strategy": skey,
                    "strategy_name": meta["name"],
                    "score": sc,
                    "triggered_count": sc_info["triggered_count"],
                    "total_count": sc_info["total_count"],
                    "triggered_names": sc_info["triggered_names"],
                    "close": close_p,
                    "pct_1d": item["pct_1d"],
                    "pct_5d": item["pct_5d"],
                    "pct_20d": item["pct_20d"],
                    "vol_ratio": item["vol_ratio"],
                    "star_rating": star,
                    "sector_desc": item["sector_desc"],
                    "entry_zone": f"{round(close_p * 0.985, 2)} ~ {round(close_p * 1.01, 2)}",
                    "limit_price": round(close_p * 1.005, 2),
                    "stop_loss": stop_price,
                    "stop_loss_pct": round(stop_pct * 100, 2),
                    "target_1": tp1,
                    "target_2": tp2,
                    "rr_ratio": round((tp1 - close_p) / max(risk_ps, 0.01), 2),
                    "rec_pos_pct": rec_pos,
                    "regime_scale": regime_scale,
                    "hold_days": f"{meta['hold_days'][0]}~{meta['hold_days'][1]}天",
                }
            )

        candidates.sort(key=lambda x: (x["score"], x["triggered_count"]), reverse=True)
        top_list = candidates[:top_per_strategy]
        picks_by_strategy[skey] = top_list
        # 仅当大盘温度开关允许开新仓(regime_scale > 0)时，才输出可执行买入指令到终端CSV
        if regime_scale > 0:
            all_signal_rows.extend(top_list)

    today_str = dt.date.today().strftime("%Y-%m-%d")
    signal_csv_path, watchlist_txt_path = export_terminal_signals(all_signal_rows, today_str)

    payload = {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": evaluated[0]["trade_date"] if evaluated else today_str,
        "universe_desc": universe_desc,
        "scanned_count": len(evaluated),
        "error_count": len(errors),
        "market_regime": regime_info,
        "weights_evolved": weights_loaded,
        "hot_industries": hot_ctx.get("hot_industries", [])[:10],
        "picks_by_strategy": picks_by_strategy,
        "all_evaluated_summary": [
            {
                "code": x["code"],
                "name": x["name"],
                "close": x["close"],
                "pct_1d": x["pct_1d"],
                "best_strategy": x["best_strategy_name"],
                "best_score": x["best_score"],
                "star": x["fundamentals"].get("star_rating"),
                "ultrashort": x["strategies"]["ultrashort"]["score"],
                "bottom": x["strategies"]["bottom"]["score"],
                "relay": x["strategies"]["relay"]["score"],
                "breakout": x["strategies"]["breakout"]["score"],
            }
            for x in sorted(evaluated, key=lambda r: r["best_score"], reverse=True)
        ],
        "exports": {
            "qmt_ptrade_csv": str(signal_csv_path),
            "watchlist_txt": str(watchlist_txt_path),
        },
    }
    return payload


def export_terminal_signals(rows: list[dict[str, Any]], date_str: str) -> tuple[Path, Path]:
    """导出兼容 QMT / PTrade 的交易信号 CSV 及同花顺/东财自选股导入 TXT。"""
    csv_path = SIGNALS_DIR / f"wuba_signals_{date_str}_qmt_ptrade.csv"
    txt_path = SIGNALS_DIR / f"wuba_watchlist_{date_str}_ths.txt"

    headers = [
        "信号日期", "证券代码", "股票名称", "策略名称", "策略得分",
        "方向", "建议下单限价", "参考买入区间", "建议仓位(%)",
        "硬止损价", "止损幅度(%)", "第一止盈位", "第二止盈位", "盈亏比",
        "建议持有期", "基本面星级", "核心触发指标",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for r in rows:
            w.writerow([
                r["trade_date"],
                r["terminal_code"],
                r["name"],
                r["strategy_name"],
                r["score"],
                "BUY",
                r["limit_price"],
                r["entry_zone"],
                r["rec_pos_pct"],
                r["stop_loss"],
                r["stop_loss_pct"],
                r["target_1"],
                r["target_2"],
                r["rr_ratio"],
                r["hold_days"],
                r["star_rating"],
                "|".join(r["triggered_names"]),
            ])

    # 去重导出纯6位A股代码（同花顺/东财/通达信通用导入格式）
    unique_codes: list[str] = []
    seen: set[str] = set()
    for r in rows:
        if r["code"] not in seen:
            seen.add(r["code"])
            unique_codes.append(r["code"])
    txt_path.write_text("\n".join(unique_codes) + ("\n" if unique_codes else ""), encoding="utf-8")

    return csv_path, txt_path


def render_daily_markdown(payload: dict[str, Any]) -> str:
    reg = payload.get("market_regime", {})
    scales = reg.get("strategy_scales", {})
    scale_txt = " | ".join(
        f"{STRATEGY_META[k]['name']}:{scales.get(k, 1.0):.2f}x"
        for k in ("ultrashort", "bottom", "relay", "breakout")
    )
    lines = [
        f"# 雾吧组合 · A股每日量化选股战报 ({payload['trade_date']})",
        "",
        f"- **生成时间**：{payload['generated_at']} | **打分引擎**：{'自进化加权权重' if payload.get('weights_evolved') else '默认等权'}",
        f"- **大盘牛熊温度开关**：**{reg.get('temp_score', 'N/A')}分 · {reg.get('regime_label', '')}**"
        f"（沪深300: {reg.get('hs300_close')} / MA20: {reg.get('hs300_ma20')} | 中证1000: {reg.get('zz1000_close')} / MA20: {reg.get('zz1000_ma20')}）",
        f"  - **建议总仓位上限**：**{reg.get('max_total_exposure_pct', 60)}%** | 策略仓位系数：`{scale_txt}`",
        f"  - **择时指引**：{reg.get('advice', '')}",
        f"- **候选股票池**：{payload['universe_desc']} | 有效扫描 **{payload['scanned_count']}** 只",
        f"- **今日同花顺强风口行业**：{', '.join(payload['hot_industries']) if payload['hot_industries'] else '暂无'}",
        f"- **终端信号导出**：",
        f"  - QMT / PTrade 指令 CSV：`{payload['exports']['qmt_ptrade_csv']}`",
        f"  - 同花顺 / 东财自选股 TXT：`{payload['exports']['watchlist_txt']}`",
        "",
    ]

    for skey, picks in payload["picks_by_strategy"].items():
        meta = STRATEGY_META[skey]
        sc_scale = scales.get(skey, 1.0)
        gate_note = "（⛔ 大盘温度开关已暂停开新仓，仅作观察）" if sc_scale <= 0 else f"（大盘仓位系数 `{sc_scale:.2f}x`）"
        lines.append(f"## {meta['name']}（{meta['en_name']}）{gate_note}")
        lines.append(f"> {meta['desc']} | 建议持有期：{meta['hold_days'][0]}~{meta['hold_days'][1]} 交易日")
        lines.append("")
        if not picks:
            lines.append("_今日暂无满足得分与风控阈值的入选标的。_\n")
            continue
        table_rows = []
        for p in picks:
            table_rows.append(
                {
                    "代码": p["code"],
                    "名称": p["name"],
                    "现价": p["close"],
                    "涨跌%": f"{p['pct_1d']:+.2f}%",
                    "得分": p["score"],
                    "星级": f"{p['star_rating']}★",
                    "触发指标": f"{p['triggered_count']}/{p['total_count']} (" + "、".join(p["triggered_names"][:4]) + ")",
                    "参考买点": p["entry_zone"],
                    "硬止损": f"{p['stop_loss']} (-{p['stop_loss_pct']}%)",
                    "目标1/2": f"{p['target_1']} / {p['target_2']}",
                    "建议仓位": f"{p['rec_pos_pct']}%",
                }
            )
        lines.append(pd.DataFrame(table_rows).to_markdown(index=False))
        lines.append("")

    lines.append("---")
    lines.append("*风险提示：以上选股结果由雾吧四维量化系统基于公开行情数据自动生成，仅供交易研究辅助参考，请严格执行止损纪律。*")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="雾吧组合 · A股每日选股扫描器")
    parser.add_argument(
        "--strategy",
        choices=["all", "ultrashort", "bottom", "relay", "breakout"],
        default="all",
    )
    parser.add_argument("--top", type=int, default=5, help="每个策略保留前 N 只标的")
    parser.add_argument("--min-score", type=float, default=58.0, help="最低策略得分门槛")
    parser.add_argument("--min-star", type=float, default=2.5, help="最低基本面星级")
    parser.add_argument("--max-pool", type=int, default=90, help="扫描池最大股票数")
    parser.add_argument("--fast", action="store_true", help="跳过个股财报抓取以加速扫描")
    parser.add_argument("--extra", nargs="*", help="额外纳入扫描的股票代码或名称")
    args = parser.parse_args()

    strats = ["ultrashort", "bottom", "relay", "breakout"] if args.strategy == "all" else [args.strategy]
    payload = run_daily_scan(
        strategies=strats,
        top_per_strategy=args.top,
        min_score=args.min_score,
        min_star=args.min_star,
        max_candidates=args.max_pool,
        include_fundamentals=not args.fast,
        extra_symbols=args.extra,
    )
    print(render_daily_markdown(payload))


if __name__ == "__main__":
    main()
