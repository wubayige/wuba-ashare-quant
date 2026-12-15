#!/usr/bin/env python3
"""
雾吧组合 · 自动复盘与因子权重自进化引擎 (Self-Evolution Engine)

核心闭环：
  1. 实盘台账自动跟踪复盘：读取 portfolio/decision_tracker.csv 中活跃 A 股记录，
     对照真实 K 线自动判定入场、止损、止盈与最新收益率。
  2. 多样本因子滚动归因 (Walk-Forward)：在无未来函数前提下，统计四大策略
     每个可回测子指标在过去 N 天的真实胜率提升与收益贡献（IC/Lift）。
  3. 贝叶斯收缩平滑进化权重：更新 profile/wuba_weights.json（权重限幅 [0.45, 1.75]），
     防止小样本过拟合，实盘台账结果按 2.0x 权重优先反馈。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from wuba_indicators import (
    ROOT_DIR,
    STRATEGY_META,
    WEIGHTS_PATH,
    build_feature_frame,
    fetch_a_daily_kline,
    resolve_a_symbol,
    safe_float,
)
from wuba_screener import A_CORE_UNIVERSE

TRACKER_PATH = ROOT_DIR / "portfolio" / "decision_tracker.csv"
REPORTS_DIR = ROOT_DIR / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)


def _parse_entry_zone(zone_str: str) -> tuple[float | None, float | None]:
    parts = [p.strip() for p in str(zone_str).replace("～", "~").split("~")]
    if len(parts) == 2:
        return safe_float(parts[0]), safe_float(parts[1])
    v = safe_float(zone_str)
    return (v, v) if v else (None, None)


def refresh_decision_tracker() -> dict[str, Any]:
    """自动核对并刷新 portfolio/decision_tracker.csv 中的 A 股跟踪状态与收益。"""
    if not TRACKER_PATH.exists():
        return {"total": 0, "updated": 0, "closed": 0, "records": []}

    with TRACKER_PATH.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = rows[0].keys() if rows else [
            "决策日期", "市场", "代码", "名称", "模式", "团队评级", "核定仓位上限%",
            "参考入场区间", "硬止损位", "第一目标位", "第二目标位", "盈亏比",
            "当前状态", "实际入场价", "平仓或现价", "收益率%", "复盘笔记",
        ]

    updated_count = 0
    closed_records: list[dict[str, Any]] = []

    for r in rows:
        if r.get("市场") != "A股":
            continue
        status = str(r.get("当前状态", "")).strip()
        code = str(r.get("代码", "")).strip().zfill(6)
        dec_date = str(r.get("决策日期", "")).strip()
        if not code.isdigit():
            continue

        if status in ("观察待买", "持仓中"):
            df = fetch_a_daily_kline(code, days=120)
            if df.empty:
                continue
            after = df[df["date"] > dec_date].reset_index(drop=True)
            if after.empty:
                # 若尚未过决策日次日，只同步最新收盘价
                r["平仓或现价"] = round(float(df.iloc[-1]["close"]), 2)
                continue

            lo_e, hi_e = _parse_entry_zone(r.get("参考入场区间", ""))
            stop_p = safe_float(r.get("硬止损位"))
            tp1 = safe_float(r.get("第一目标位"))
            tp2 = safe_float(r.get("第二目标位"))
            entry_p = safe_float(r.get("实际入场价"))

            for _, bar in after.iterrows():
                bh, bl, bo, bc = float(bar["high"]), float(bar["low"]), float(bar["open"]), float(bar["close"])
                if entry_p is None and lo_e and hi_e:
                    if bl <= hi_e and bh >= lo_e:
                        entry_p = round(min(bo, hi_e) if bo <= hi_e else (lo_e + hi_e) / 2.0, 2)
                        r["实际入场价"] = entry_p
                        r["当前状态"] = "持仓中"
                        status = "持仓中"
                        updated_count += 1
                        continue
                if entry_p is not None and status == "持仓中":
                    if stop_p and bl <= stop_p:
                        exit_p = round(min(bo, stop_p), 2)
                        r["平仓或现价"] = exit_p
                        r["收益率%"] = round((exit_p / entry_p - 1.0) * 100.0, 2)
                        r["当前状态"] = "已止损平仓"
                        status = "已止损平仓"
                        updated_count += 1
                        break
                    if tp2 and bh >= tp2:
                        exit_p = round(max(bo, tp2), 2)
                        r["平仓或现价"] = exit_p
                        r["收益率%"] = round((exit_p / entry_p - 1.0) * 100.0, 2)
                        r["当前状态"] = "第二目标止盈"
                        status = "第二目标止盈"
                        updated_count += 1
                        break
                    if tp1 and bh >= tp1:
                        r["平仓或现价"] = round(bc, 2)
                        r["收益率%"] = round((bc / entry_p - 1.0) * 100.0, 2)
                        r["当前状态"] = "触及第一目标(移动止盈中)"
                        updated_count += 1

            if entry_p is not None and status in ("持仓中", "触及第一目标(移动止盈中)"):
                last_c = float(after.iloc[-1]["close"])
                r["平仓或现价"] = round(last_c, 2)
                r["收益率%"] = round((last_c / entry_p - 1.0) * 100.0, 2)
                updated_count += 1

        ret_val = safe_float(r.get("收益率%"))
        if ret_val is not None and "雾吧" in str(r.get("模式", "")):
            closed_records.append(
                {
                    "code": code,
                    "name": r.get("名称", ""),
                    "mode": r.get("模式", ""),
                    "ret_pct": ret_val,
                    "note": r.get("复盘笔记", ""),
                }
            )

    if rows:
        with TRACKER_PATH.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(fieldnames))
            w.writeheader()
            w.writerows(rows)

    return {
        "total": len(rows),
        "updated": updated_count,
        "feedback_records": closed_records,
    }


def _extract_daily_indicator_matrix(d: pd.DataFrame) -> dict[str, pd.Series]:
    """
    基于 feature frame 向量化提取四大策略对应的核心可回测子指标布尔序列（无未来函数）。
    """
    c = d["close"]
    pct_1d = d["pct_1d"].fillna(0)
    pct_5d = d["pct_5d"].fillna(0)
    pct_20d = d["pct_20d"].fillna(0)
    pct_60d = d["pct_60d"].fillna(0)
    vr = d["vol_ratio"].fillna(1.0)
    clv = d["proxy_flow_pct"].fillna(0)
    flow_gold = (d["flow_ma5"] > d["flow_ma20"]) & (d["flow_ma5"] > 0)
    flow_streak = (d["proxy_flow"] > 0) & (d["proxy_flow"].shift(1) > 0)
    day_up = (c > d["ma10"]) & (d["dif"] > d["dea"])
    w_up = d["w_up"].fillna(False)
    is_vol_king = (d["volume"] >= d["vol_max20"] * 0.95) | (vr >= 1.8)
    dd_120 = d["drawdown_120"].fillna(0)

    # 底部潜伏系列
    deep_vip = dd_120.between(-65.0, -22.0)
    rsi_low = d["rsi14"].rolling(10).min() <= 36.0
    pile_vol = (d["vol_ma5"] >= d["vol_ma20"] * 1.15) & (dd_120 <= -18.0)
    obv_up = (d["obv"] > d["obv"].rolling(15).mean()) & (pct_20d.abs() <= 12.0)
    kdj_low = (d["kdj_k"] > d["kdj_d"]) & (d["kdj_j"].rolling(5).min() < 20.0)
    ice_flame = (d["low"].rolling(5).min() <= d["boll_lower"].rolling(5).min() * 1.01) & (pct_1d > 0.5)
    pot_right = (c > d["ma5"]) & (d["ma5"] > d["ma5"].shift(1)) & (dd_120 <= -15.0)
    vol_accel = vr.between(1.15, 2.8) & (d["volume"] > d["volume"].shift(1))

    # 顺势中继系列
    yang_ratio = (pct_1d > 0).rolling(15).mean()
    long_wave = (d["ma20"] > d["ma60"]) & (c > d["ma20"] * 0.98)
    ma_order = (d["ma10"] > d["ma20"]) & (d["ma20"] > d["ma60"])
    near_ma = ((d["low"].rolling(4).min() - d["ma20"]).abs() / d["ma20"] <= 0.035) | (
        (d["low"].rolling(4).min() - d["ma10"]).abs() / d["ma10"] <= 0.025
    )
    gold_pullback = long_wave & near_ma & (pct_1d >= 0) & (pct_20d > 2.0)

    # 强势突破系列
    stage_high = c > d["high_20_prev"]
    strong_shape = (c > d["ma5"]) & (d["ma5"] > d["ma10"]) & (d["ma10"] > d["ma20"])
    big_yang = (pct_1d >= d["big_yang_thresh"]) & (d["body_pct"] >= d["big_yang_thresh"] * 0.7)
    dragon_up = (pct_5d >= 8.0) & (pct_20d >= 10.0)
    re_strength = (pct_5d >= 6.0) & (pct_1d > 2.0) & (c >= d["boll_upper"] * 0.97)
    bungee = (c.shift(1).rolling(9).min() < d["ma20"].shift(1).rolling(9).min() * 1.01) & (c > d["ma20"]) & (pct_1d >= 3.5)

    return {
        # 超短
        "超级资金": clv >= 3.5,
        "大户资金": clv >= 2.5,
        "散户资金": clv > 0.5,
        "资金造势": flow_streak,
        "资金金叉": flow_gold,
        "周期共振": day_up & w_up,
        "量王叠现": is_vol_king & (pct_1d > 0),
        # 底部潜伏
        "深跌VIP": deep_vip,
        "趋势顶底": rsi_low,
        "极区堆量阿尔法": pile_vol,
        "资金潜龙": obv_up,
        "海底寻龙": kdj_low,
        "冰谷火焰": ice_flame,
        "锅底右侧": pot_right,
        "冲量变速": vol_accel,
        # 顺势中继
        "资金博弈": (d["proxy_flow"].rolling(5).sum() > 0) & (yang_ratio >= 0.5),
        "小步上扬": (yang_ratio >= 0.53) & (pct_20d > 0),
        "长波中继": long_wave,
        "龙腾四海": (pct_60d >= 8.0) & (pct_20d >= 0),
        "大单比率": clv > 1.0,
        "按步就班": ma_order,
        "黄金回踩": gold_pullback,
        "周线上摆": w_up,
        # 强势突破
        "阶段新高": stage_high,
        "形态走强": strong_shape,
        "强势再起": re_strength,
        "大阳起势": big_yang,
        "大单推升": (vr >= 1.6) & (clv > 2.0),
        "强龙起势": dragon_up,
        "蹦极新生": bungee,
    }


STRATEGY_FACTOR_MAP: dict[str, tuple[int, list[str]]] = {
    "ultrashort": (4, ["超级资金", "大户资金", "散户资金", "资金造势", "资金金叉", "周期共振", "量王叠现"]),
    "bottom": (15, ["深跌VIP", "趋势顶底", "极区堆量阿尔法", "资金潜龙", "海底寻龙", "冰谷火焰", "锅底右侧", "冲量变速"]),
    "relay": (12, ["资金博弈", "小步上扬", "长波中继", "龙腾四海", "大单比率", "按步就班", "黄金回踩", "周线上摆"]),
    "breakout": (10, ["超级资金", "资金金叉", "资金造势", "阶段新高", "形态走强", "强势再起", "大阳起势", "大单推升", "强龙起势", "量王叠现", "蹦极新生"]),
}


def run_evolution(
    codes: list[str] | None = None,
    days: int = 300,
    save_weights: bool = True,
) -> dict[str, Any]:
    """执行台账复盘 + 多样本因子胜率归因，输出进化后的新权重并写入 profile/wuba_weights.json。"""
    tracker_res = refresh_decision_tracker()
    target_codes = codes or A_CORE_UNIVERSE[::3][:24]

    resolved: list[tuple[str, str]] = []
    for sym in target_codes:
        try:
            c, n = resolve_a_symbol(sym)
            resolved.append((c, n))
        except Exception:
            continue

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        dfs = list(ex.map(lambda item: (item[0], fetch_a_daily_kline(item[0], days=days)), resolved))

    # 收集每个因子的样本池：(触发后未来H天净收益列表) vs (基准未来H天收益)
    stats: dict[str, dict[str, list[float]]] = {
        skey: {fname: [] for fname in flist}
        for skey, (_, flist) in STRATEGY_FACTOR_MAP.items()
    }
    base_rets: dict[str, list[float]] = {skey: [] for skey in STRATEGY_FACTOR_MAP}

    for code, df_raw in dfs:
        if df_raw.empty or len(df_raw) < 100:
            continue
        d = build_feature_frame(df_raw, code=code)
        fmat = _extract_daily_indicator_matrix(d)
        open_next = d["open"].shift(-1)

        for skey, (hold_h, flist) in STRATEGY_FACTOR_MAP.items():
            # T+1 开盘买入，持有 hold_h 天后收盘卖出，扣除双边千1.5成本
            close_exit = d["close"].shift(-(1 + hold_h))
            fwd_ret = ((close_exit * 0.9985) / (open_next * 1.001) - 1.0) * 100.0
            valid = (~d["is_limit_up_locked"]) & fwd_ret.notna() & (d.index >= 60)
            base_vals = fwd_ret[valid].tolist()
            base_rets[skey].extend(base_vals)

            for fname in flist:
                mask = valid & fmat[fname].fillna(False)
                if mask.any():
                    stats[skey][fname].extend(fwd_ret[mask].tolist())

    # 叠加实盘/台账记录的 2.0x 反馈权重
    for rec in tracker_res.get("feedback_records", []):
        mode = str(rec.get("mode", ""))
        note = str(rec.get("note", ""))
        ret_pct = float(rec.get("ret_pct", 0.0))
        for skey, meta in STRATEGY_META.items():
            if meta["name"] in mode:
                for fname in STRATEGY_FACTOR_MAP[skey][1]:
                    if fname in note:
                        # 实盘样本按 2 倍次数强化影响
                        stats[skey][fname].extend([ret_pct, ret_pct])

    new_weights: dict[str, dict[str, float]] = {}
    attribution_rows: list[dict[str, Any]] = []

    for skey, (_, flist) in STRATEGY_FACTOR_MAP.items():
        new_weights[skey] = {}
        b_arr = np.array(base_rets[skey], dtype=float)
        base_win = float((b_arr > 0).mean() * 100.0) if len(b_arr) else 50.0
        base_mean = float(np.mean(b_arr)) if len(b_arr) else 0.0

        for fname in flist:
            arr = np.array(stats[skey][fname], dtype=float)
            n_on = len(arr)
            if n_on >= 10:
                win_on = float((arr > 0).mean() * 100.0)
                mean_on = float(np.mean(arr))
                win_lift = win_on - base_win
                ret_lift = mean_on - base_mean
                # 综合胜率提升与超额收益提升计算因子边际优势
                edge = (win_lift / 12.0) * 0.5 + (ret_lift / 2.0) * 0.5
                conf = min(1.0, n_on / 120.0)
                w_val = round(float(np.clip(1.0 + conf * edge * 0.6, 0.45, 1.75)), 2)
            else:
                win_on = base_win
                mean_on = base_mean
                win_lift = 0.0
                ret_lift = 0.0
                w_val = 1.0

            new_weights[skey][fname] = w_val
            attribution_rows.append(
                {
                    "策略": STRATEGY_META[skey]["name"],
                    "指标": fname,
                    "样本数": n_on,
                    "触发胜率(%)": round(win_on, 1),
                    "基准胜率(%)": round(base_win, 1),
                    "胜率提升(%)": round(win_lift, 1),
                    "平均收益(%)": round(mean_on, 2),
                    "超额收益(%)": round(ret_lift, 2),
                    "进化权重": w_val,
                }
            )

    today_str = dt.date.today().strftime("%Y-%m-%d")
    payload = {
        "updated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sample_stocks": len(resolved),
        "lookback_days": days,
        "tracker_summary": tracker_res,
        "weights": new_weights,
        "attribution": attribution_rows,
    }
    if save_weights:
        WEIGHTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        WEIGHTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md = render_evolution_markdown(payload)
    md_path = REPORTS_DIR / f"{today_str}_雾吧策略进化报告.md"
    md_path.write_text(md, encoding="utf-8")
    payload["report_path"] = str(md_path)
    return payload


def render_evolution_markdown(payload: dict[str, Any]) -> str:
    trk = payload.get("tracker_summary", {})
    lines = [
        f"# 雾吧组合 · 策略自我进化与因子归因报告 ({payload['updated_at']})",
        "",
        f"- **历史滚动样本**：{payload['sample_stocks']} 只跨行业 A 股 · 近 {payload['lookback_days']} 天",
        f"- **台账复盘更新**：累计台账 {trk.get('total', 0)} 条 | 本次刷新 {trk.get('updated', 0)} 条 | 实盘反馈样本 {len(trk.get('feedback_records', []))} 条",
        f"- **权重配置文件**：`{WEIGHTS_PATH}`（所有后续每日选股自动按进化权重打分）",
        "",
        "## 各策略子指标胜率归因与进化权重明细",
        "",
    ]
    df_attr = pd.DataFrame(payload["attribution"])
    if not df_attr.empty:
        lines.append(df_attr.to_markdown(index=False))
    lines.append("")
    lines.append("> 说明：权重 > 1.0 代表该因子在过去周期显著提升了胜率或超额收益，系统自动加权；权重 < 1.0 代表近期假信号偏多，系统自动降权（限制在 0.45~1.75 之间防过拟合）。")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="雾吧组合 · 策略复盘与因子权重自进化")
    parser.add_argument("--days", type=int, default=300, help="滚动归因历史窗口天数")
    parser.add_argument("--dry-run", action="store_true", help="仅测算输出不覆盖 wuba_weights.json")
    args = parser.parse_args()

    res = run_evolution(days=args.days, save_weights=not args.dry_run)
    print(render_evolution_markdown(res))
    print(f"\n进化报告已保存：{res['report_path']}")


if __name__ == "__main__":
    main()
