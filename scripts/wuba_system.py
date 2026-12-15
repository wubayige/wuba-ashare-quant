#!/usr/bin/env python3
"""
雾吧组合 · A股量化股票交易系统统一控制台 (CLI)

常用命令：
  1. 每日一键选股（推荐每天盘后/盘前执行）：
     .venv/bin/python scripts/wuba_system.py daily
  2. 单只 A 股四策略全指标体检 + 历史回测：
     .venv/bin/python scripts/wuba_system.py analyze 600519
  3. 仅跑四策略历史回测对比：
     .venv/bin/python scripts/wuba_system.py backtest
  4. 将指定标的计划写入投资台账 (portfolio/decision_tracker.csv)：
     .venv/bin/python scripts/wuba_system.py track 300750
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
from pathlib import Path
from typing import Any

from publish_wuba_share import publish_share_html
from render_wuba_dashboard import render_daily_html, render_public_html, render_stock_html
from wuba_backtest import (
    backtest_single_stock,
    render_backtest_markdown,
    run_portfolio_backtest,
)
from wuba_evolve import render_evolution_markdown, run_evolution
from wuba_indicators import (
    ROOT_DIR,
    STRATEGY_META,
    WEIGHTS_PATH,
    evaluate_wuba_stock,
    resolve_a_symbol,
)
from wuba_screener import render_daily_markdown, run_daily_scan

REPORTS_DIR = ROOT_DIR / "reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
TRACKER_PATH = ROOT_DIR / "portfolio" / "decision_tracker.csv"


def append_to_tracker(pick: dict[str, Any], mode_label: str) -> None:
    """将交易计划按现有 17 列规范追加写入 portfolio/decision_tracker.csv。"""
    TRACKER_PATH.parent.mkdir(parents=True, exist_ok=True)
    file_exists = TRACKER_PATH.exists() and TRACKER_PATH.stat().st_size > 0
    row = [
        pick["trade_date"],
        "A股",
        pick["code"],
        pick["name"],
        mode_label,
        f"雾吧{pick.get('score', pick.get('best_score'))}分",
        pick.get("rec_pos_pct") or pick.get("trade_plan", {}).get("rec_pos_pct", ""),
        pick.get("entry_zone") or pick.get("trade_plan", {}).get("entry_zone", ""),
        pick.get("stop_loss") or pick.get("trade_plan", {}).get("stop_loss", ""),
        pick.get("target_1") or pick.get("trade_plan", {}).get("target_1", ""),
        pick.get("target_2") or pick.get("trade_plan", {}).get("target_2", ""),
        pick.get("rr_ratio") or pick.get("trade_plan", {}).get("rr_ratio", ""),
        "观察待买",
        "",
        pick["close"],
        "",
        "触发:" + "/".join(pick.get("triggered_names", [])[:4]),
    ]
    with TRACKER_PATH.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if not file_exists:
            w.writerow([
                "决策日期", "市场", "代码", "名称", "模式", "团队评级", "核定仓位上限%",
                "参考入场区间", "硬止损位", "第一目标位", "第二目标位", "盈亏比",
                "当前状态", "实际入场价", "平仓或现价", "收益率%", "复盘笔记",
            ])
        w.writerow(row)


def _load_evolution_and_tracker() -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    evo_data = None
    if WEIGHTS_PATH.exists():
        try:
            evo_data = json.loads(WEIGHTS_PATH.read_text(encoding="utf-8"))
        except Exception:
            evo_data = None
    trk_rows: list[dict[str, Any]] = []
    if TRACKER_PATH.exists():
        try:
            with TRACKER_PATH.open("r", encoding="utf-8", newline="") as f:
                trk_rows = list(csv.DictReader(f))
        except Exception:
            trk_rows = []
    return evo_data, trk_rows


def cmd_daily(args: argparse.Namespace) -> None:
    if args.auto_evolve:
        print("[自进化] 正在执行盘前/盘后自动复盘与权重更新...")
        run_evolution(days=args.bt_days, save_weights=True)

    strats = ["ultrashort", "bottom", "relay", "breakout"] if args.strategy == "all" else [args.strategy]
    scan_data = run_daily_scan(
        strategies=strats,
        top_per_strategy=args.top,
        min_score=args.min_score,
        min_star=args.min_star,
        max_candidates=args.max_pool,
        include_fundamentals=not args.fast,
        extra_symbols=args.extra,
    )

    bt_data = None
    if not args.no_backtest:
        bt_data = run_portfolio_backtest(strategies=strats, days=args.bt_days)

    if args.record_top:
        recorded = 0
        for skey, picks in scan_data["picks_by_strategy"].items():
            # 仅记录大盘开关允许开新仓的策略标的
            if picks and float(scan_data.get("market_regime", {}).get("strategy_scales", {}).get(skey, 1.0)) > 0:
                append_to_tracker(picks[0], f"雾吧·{STRATEGY_META[skey]['name']}")
                recorded += 1
        print(f"[台账] 已将 {recorded} 只可执行策略领衔标的写入 {TRACKER_PATH}")

    tdate = scan_data["trade_date"]
    md_path = REPORTS_DIR / f"{tdate}_雾吧每日选股战报.md"
    json_path = REPORTS_DIR / f"{tdate}_雾吧每日选股战报.json"
    html_path = REPORTS_DIR / f"{tdate}_雾吧每日选股看板.html"
    fixed_home_html = ROOT_DIR / "雾吧每日看盘主页.html"
    public_share_html = ROOT_DIR / "雾吧每日策略分享版.html"

    md_text = render_daily_markdown(scan_data)
    if bt_data:
        md_text += "\n\n" + render_backtest_markdown(bt_data)

    md_path.write_text(md_text, encoding="utf-8")
    json_path.write_text(json.dumps({"scan": scan_data, "backtest": bt_data}, ensure_ascii=False, indent=2), encoding="utf-8")

    evo_data, trk_rows = _load_evolution_and_tracker()
    render_daily_html(scan_data, bt_data=bt_data, out_path=html_path, evolution_data=evo_data, tracker_rows=trk_rows)
    render_daily_html(scan_data, bt_data=bt_data, out_path=fixed_home_html, evolution_data=evo_data, tracker_rows=trk_rows)
    render_public_html(scan_data, bt_data=bt_data, out_path=public_share_html, evolution_data=evo_data)

    public_url = None
    if args.publish:
        try:
            public_url = publish_share_html(public_share_html)
        except Exception as e:
            print(f"[发布警告] 在线网页推送失败：{e}")

    print(md_text)
    print(f"\n[归档文件]")
    print(f"- 固定每日看盘主页（私人自用）：{fixed_home_html}")
    print(f"- 脱敏策略分享版 HTML（可转发他人）：{public_share_html}")
    if public_url:
        print(f"- 在线公开访问网址（永久固定）：{public_url}")
    print(f"- Markdown 战报：{md_path}")
    print(f"- 历史留档 HTML 看板：{html_path}")
    print(f"- QMT/PTrade 指令 CSV：{scan_data['exports']['qmt_ptrade_csv']}")
    print(f"- 同花顺自选股 TXT：{scan_data['exports']['watchlist_txt']}")


def cmd_analyze(args: argparse.Namespace) -> None:
    data = evaluate_wuba_stock(args.symbol, include_fundamentals=True)
    bt_map: dict[str, Any] = {}
    for skey in ("ultrashort", "bottom", "relay", "breakout"):
        bt_map[skey] = backtest_single_stock(data["code"], data["name"], skey, days=args.bt_days)

    html_path = REPORTS_DIR / f"{data['trade_date']}_{data['name']}_{data['code']}_雾吧体检看板.html"
    json_path = REPORTS_DIR / f"{data['trade_date']}_{data['name']}_{data['code']}_雾吧体检.json"
    render_stock_html(data, bt_map=bt_map, out_path=html_path)
    json_path.write_text(json.dumps({"eval": data, "backtest": bt_map}, ensure_ascii=False, indent=2), encoding="utf-8")

    tp = data["trade_plan"]
    print(f"# 雾吧四策略体检 · {data['name']} ({data['code']}) | {data['trade_date']}")
    print(f"- 最新价：**{data['close']}** ({data['pct_1d']:+.2f}%) | 量比 {data['vol_ratio']} | 基本面 {data['fundamentals']['star_rating']}★ | {data['sector_desc']}")
    print(f"- 筹码结构：获利盘 {data['chip'].get('profit_ratio')}% | 90%集中度 {data['chip'].get('conc_90')}% | 资金流源 `{data['fund_flow_source']}`")
    print(f"- 最佳契合策略：**{data['best_strategy_name']}**（**{data['best_score']} 分**）\n")
    for skey, sinfo in data["strategies"].items():
        bs = bt_map[skey]["summary"]
        print(f"### {sinfo['strategy_name']}：{sinfo['score']} 分（触发 {sinfo['triggered_count']}/{sinfo['total_count']} 项）")
        print(f"- 触发指标：{'、'.join(sinfo['triggered_names']) if sinfo['triggered_names'] else '无'}")
        print(f"- 单股历史回测：{bs['trade_count']}笔 | 胜率 {bs['win_rate_pct']}% | 均收益 {bs['avg_ret_pct']:+.2f}% | 盈亏比 {bs['payoff_ratio']}")
    print(f"\n### 建议交易计划（{data['best_strategy_name']}）")
    print(f"- 买入区间：`{tp['entry_zone']}` | 硬止损：`{tp['stop_loss']}` (-{tp['stop_loss_pct']}%)")
    print(f"- 止盈目标：`{tp['target_1']}` / `{tp['target_2']}` (盈亏比 R/R = {tp['rr_ratio']})")
    print(f"- 风控仓位：**{tp['rec_pos_pct']}%**（上限 {tp['max_pos_pct']}%）| 持有期：{tp['hold_days']}")
    print(f"- 交互式看板：`{html_path}`")


def cmd_backtest(args: argparse.Namespace) -> None:
    strats = ["ultrashort", "bottom", "relay", "breakout"] if args.strategy == "all" else [args.strategy]
    res = run_portfolio_backtest(codes=args.symbols, strategies=strats, days=args.days, use_regime=not args.no_regime)
    md = render_backtest_markdown(res)
    out_md = REPORTS_DIR / f"{dt.date.today().strftime('%Y-%m-%d')}_雾吧策略回测报告.md"
    out_md.write_text(md, encoding="utf-8")
    print(md)
    print(f"已归档：{out_md}")


def cmd_evolve(args: argparse.Namespace) -> None:
    res = run_evolution(days=args.days, save_weights=not args.dry_run)
    print(render_evolution_markdown(res))
    print(f"\n进化报告已保存：{res['report_path']}")


def cmd_publish(args: argparse.Namespace) -> None:
    target_html = Path(args.html) if args.html else (ROOT_DIR / "雾吧每日策略分享版.html")
    url = publish_share_html(target_html)
    print(f"公开分享网址已更新：{url}")


def cmd_track(args: argparse.Namespace) -> None:
    data = evaluate_wuba_stock(args.symbol, include_fundamentals=True)
    best_key = data["best_strategy"]
    pick_like = {
        "trade_date": data["trade_date"],
        "code": data["code"],
        "name": data["name"],
        "close": data["close"],
        "best_score": data["best_score"],
        "triggered_names": data["strategies"][best_key]["triggered_names"],
        "trade_plan": data["trade_plan"],
    }
    append_to_tracker(pick_like, f"雾吧·{data['best_strategy_name']}")
    print(f"已将 {data['name']}({data['code']}) [{data['best_strategy_name']}] 写入 {TRACKER_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="雾吧组合 · A股量化交易系统")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_daily = sub.add_parser("daily", help="执行每日A股四策略选股并导出终端信号与HTML看板")
    p_daily.add_argument("--strategy", choices=["all", "ultrashort", "bottom", "relay", "breakout"], default="all")
    p_daily.add_argument("--top", type=int, default=5)
    p_daily.add_argument("--min-score", type=float, default=56.0)
    p_daily.add_argument("--min-star", type=float, default=2.5)
    p_daily.add_argument("--max-pool", type=int, default=90)
    p_daily.add_argument("--bt-days", type=int, default=420)
    p_daily.add_argument("--fast", action="store_true")
    p_daily.add_argument("--no-backtest", action="store_true")
    p_daily.add_argument("--auto-evolve", action="store_true", help="选股前先运行一轮自动复盘与权重自进化")
    p_daily.add_argument("--record-top", action="store_true", help="自动将各策略第1名登记进投资台账")
    p_daily.add_argument("--publish", action="store_true", help="同步将脱敏分享版发布到 GitHub Pages")
    p_daily.add_argument("--extra", nargs="*", help="额外纳入今日扫描的股票代码或名称")
    p_daily.set_defaults(func=cmd_daily)

    p_ana = sub.add_parser("analyze", help="单只A股四策略全指标体检与历史回测")
    p_ana.add_argument("symbol", help="A股代码或中文简称，如 600519 或 工业富联")
    p_ana.add_argument("--bt-days", type=int, default=420)
    p_ana.set_defaults(func=cmd_analyze)

    p_bt = sub.add_parser("backtest", help="运行四策略历史回测评估")
    p_bt.add_argument("--symbols", nargs="*", help="指定股票列表（默认核心观察池）")
    p_bt.add_argument("--strategy", choices=["all", "ultrashort", "bottom", "relay", "breakout"], default="all")
    p_bt.add_argument("--days", type=int, default=420)
    p_bt.add_argument("--no-regime", action="store_true", help="关闭大盘温度开关做裸跑对比")
    p_bt.set_defaults(func=cmd_backtest)

    p_ev = sub.add_parser("evolve", help="运行自动台账复盘与因子权重自进化")
    p_ev.add_argument("--days", type=int, default=300)
    p_ev.add_argument("--dry-run", action="store_true", help="仅测算不覆盖权重文件")
    p_ev.set_defaults(func=cmd_evolve)

    p_trk = sub.add_parser("track", help="将指定标的雾吧最佳策略计划记入 portfolio/decision_tracker.csv")
    p_trk.add_argument("symbol", help="A股代码或名称")
    p_trk.set_defaults(func=cmd_track)

    p_pub = sub.add_parser("publish", help="手动将本地脱敏分享版推送更新到 GitHub Pages")
    p_pub.add_argument("--html", help="指定要发布的 HTML 文件路径")
    p_pub.set_defaults(func=cmd_publish)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
