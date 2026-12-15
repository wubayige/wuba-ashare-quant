#!/usr/bin/env python3
"""
将 deep_decision.py 生成的深度决策 JSON 渲染为高颜值、离线可交互的 HTML 决策看板。

用法:
  .venv/bin/python scripts/render_dashboard.py reports/2026-12-08_贵州茅台_深度决策.json
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def esc(val: object) -> str:
    return html.escape(str(val if val is not None else "N/A"))


def render_html(data: dict) -> str:
    symbol = esc(data.get("symbol", "标的"))
    date = esc(data.get("date", ""))
    headline = esc(data.get("headline_verdict", ""))
    rating = esc(data.get("final_rating", ""))
    pos = esc(data.get("final_position_pct", 0))
    rv = data.get("research_verdict", {})
    tp = data.get("trade_plan", {})
    rk = data.get("risk_verdict", {})
    analysts = data.get("phase1_analysts", [])
    debate = data.get("phase2_debate", {})
    risk_ops = data.get("risk_opinions", [])

    # 四维评分卡片
    analyst_cards = []
    for a in analysts:
        score = float(a.get("score_1_to_10", 5))
        pct = max(0, min(100, score * 10))
        color = "#10b981" if score >= 7 else ("#f59e0b" if score >= 5 else "#ef4444")
        bulls = "".join(f"<li>+ {esc(x)}</li>" for x in a.get("key_bullish_points", [])[:3])
        risks = "".join(f"<li>- {esc(x)}</li>" for x in a.get("key_risk_points", [])[:3])
        analyst_cards.append(
            f"""
            <div class="card">
              <div class="card-head">
                <span class="role-title">{esc(a.get('analyst'))}</span>
                <span class="badge" style="background:{color}22;color:{color};border:1px solid {color}55">{score:.1f} / 10 · {esc(a.get('stance'))}</span>
              </div>
              <div class="bar-bg"><div class="bar-fill" style="width:{pct}%;background:{color}"></div></div>
              <p class="summary">{esc(a.get('summary'))}</p>
              <div class="mini-grid">
                <div><div class="sub-label pos">亮点/支撑</div><ul class="bullet">{bulls}</ul></div>
                <div><div class="sub-label neg">隐患/阻力</div><ul class="bullet">{risks}</ul></div>
              </div>
              <div class="metric-foot">关键锚点：{esc(a.get('key_metrics_or_levels'))}</div>
            </div>
            """
        )

    # 分档挂单表格
    tranche_rows = []
    for tr in tp.get("entry_tranches", []):
        tranche_rows.append(
            f"<tr><td>{esc(tr.get('tranche'))}</td><td><strong>{esc(tr.get('price_zone'))}</strong></td>"
            f"<td>{esc(tr.get('weight_pct_of_target'))}</td><td>{esc(tr.get('trigger_condition'))}</td></tr>"
        )

    # 三派风控卡片
    risk_cards = []
    for ro in risk_ops:
        risk_cards.append(
            f"""
            <div class="card compact">
              <div class="card-head">
                <span class="role-title">{esc(ro.get('analyst'))}</span>
                <span class="badge">{esc(ro.get('stance'))} · 建议上限 {esc(ro.get('suggested_max_position_pct'))}%</span>
              </div>
              <p class="summary">{esc(ro.get('stress_test_or_opportunity'))}</p>
              <div class="metric-foot">修正建议：{esc(ro.get('modification_advice'))}</div>
            </div>
            """
        )

    redlines = "".join(f"<li>{esc(r)}</li>" for r in rk.get("hard_risk_redlines", []))
    triggers = "".join(f"<li>{esc(t)}</li>" for t in rv.get("tracking_triggers", []))
    targets = " / ".join(esc(x) for x in tp.get("take_profit_targets", []))

    r1_bull = debate.get("r1_bull", {})
    r1_bear = debate.get("r1_bear", {})
    r2_bull = debate.get("r2_bull", {})
    r2_bear = debate.get("r2_bear", {})

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>交易分析团队决策看板 · {symbol}</title>
<style>
  :root {{
    --bg: #0b1120; --panel: #111827; --border: #1f2937; --text: #f3f4f6;
    --muted: #9ca3af; --accent: #38bdf8; --green: #10b981; --red: #ef4444; --amber: #f59e0b;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px; background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    line-height: 1.6;
  }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  .hero {{
    background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%);
    border: 1px solid #334155; border-radius: 16px; padding: 24px 28px; margin-bottom: 24px;
  }}
  .hero-top {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }}
  .title {{ font-size: 26px; font-weight: 700; margin: 0; }}
  .subtitle {{ color: var(--muted); font-size: 13px; margin-top: 4px; }}
  .verdict-box {{
    margin-top: 16px; padding: 14px 18px; border-radius: 12px;
    background: rgba(56, 189, 248, 0.1); border-left: 4px solid var(--accent); font-size: 15px;
  }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-top: 18px; }}
  .kpi {{ background: #0b1222; border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-val {{ font-size: 18px; font-weight: 700; margin-top: 4px; color: #fff; }}
  h2 {{ font-size: 18px; margin: 28px 0 12px; display: flex; align-items: center; gap: 8px; color: #e2e8f0; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; }}
  .grid-3 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }}
  .card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 18px; }}
  .card.compact {{ padding: 14px 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
  .role-title {{ font-weight: 700; font-size: 15px; }}
  .badge {{ font-size: 12px; padding: 3px 10px; border-radius: 999px; background: #1f2937; color: #cbd5e1; }}
  .bar-bg {{ height: 6px; background: #1f2937; border-radius: 999px; overflow: hidden; margin-bottom: 10px; }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .summary {{ font-size: 13.5px; color: #d1d5db; margin: 8px 0; }}
  .mini-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 10px; }}
  .sub-label {{ font-size: 12px; font-weight: 600; margin-bottom: 4px; }}
  .pos {{ color: var(--green); }}
  .neg {{ color: var(--red); }}
  .bullet {{ margin: 0; padding-left: 16px; font-size: 12.5px; color: #cbd5e1; }}
  .bullet li {{ margin-bottom: 4px; }}
  .metric-foot {{ margin-top: 10px; padding-top: 8px; border-top: 1px dashed #263143; font-size: 12px; color: var(--muted); }}
  .bull-card {{ border-color: #065f46; background: linear-gradient(180deg, rgba(16,185,129,0.08), var(--panel)); }}
  .bear-card {{ border-color: #7f1d1d; background: linear-gradient(180deg, rgba(239,68,68,0.08), var(--panel)); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; margin-top: 8px; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; background: #0f172a; }}
  .footer {{ margin-top: 32px; text-align: center; color: #64748b; font-size: 12px; padding-bottom: 24px; }}
</style>
</head>
<body>
<div class="container">
  <div class="hero">
    <div class="hero-top">
      <div>
        <h1 class="title">交易分析团队 · 深度投资决策看板 · {symbol}</h1>
        <div class="subtitle">首席策略官（主理人）何执舟签发 · 13位专家五阶段协作 · 决策日期：{date}</div>
      </div>
      <div class="badge" style="font-size:14px;padding:6px 14px;background:#38bdf822;color:#38bdf8;border:1px solid #38bdf855">
        终审评级：{rating} ｜ 风控状态：{esc(rk.get('approval_status'))}
      </div>
    </div>
    <div class="verdict-box"><strong>主理人一句话终审：</strong>{headline}</div>
    <div class="kpi-grid">
      <div class="kpi"><div class="kpi-label">核定最大仓位上限</div><div class="kpi-val">{pos}%</div></div>
      <div class="kpi"><div class="kpi-label">交易策略模式</div><div class="kpi-val" style="font-size:15px">{esc(tp.get('strategy_mode'))}</div></div>
      <div class="kpi"><div class="kpi-label">硬止损红线</div><div class="kpi-val" style="color:#f87171">{esc(tp.get('hard_stop_loss'))}</div></div>
      <div class="kpi"><div class="kpi-label">止盈目标区间</div><div class="kpi-val" style="color:#34d399;font-size:15px">{targets}</div></div>
      <div class="kpi"><div class="kpi-label">预期盈亏比 (R/R)</div><div class="kpi-val">{esc(tp.get('risk_reward_ratio'))}</div></div>
      <div class="kpi"><div class="kpi-label">风险等级 / 持有周期</div><div class="kpi-val" style="font-size:15px">{esc(rk.get('risk_level'))} · {esc(tp.get('holding_horizon'))}</div></div>
    </div>
  </div>

  <h2>Phase 1 · 四维情报并行研判</h2>
  <div class="grid-2">{''.join(analyst_cards)}</div>

  <h2>Phase 2 · 多空双雄两轮交锋 & 研究主管裁决</h2>
  <div class="grid-2">
    <div class="card bull-card">
      <div class="card-head"><span class="role-title pos">多头研究员 · 牛正阳</span><span class="badge">进攻立论 & 反驳</span></div>
      <p class="summary"><strong>一轮核心立论：</strong>{esc(r1_bull.get('core_thesis'))}</p>
      <p class="summary"><strong>二轮锋利反驳：</strong>{esc(r2_bull.get('rebuttal_to_opponent') or r2_bull.get('core_thesis'))}</p>
      <div class="metric-foot">多头情景推演：{esc(r2_bull.get('price_scenario') or r1_bull.get('price_scenario'))}</div>
    </div>
    <div class="card bear-card">
      <div class="card-head"><span class="role-title neg">空头研究员 · 熊正寒</span><span class="badge">冷酷排雷 & 反击</span></div>
      <p class="summary"><strong>一轮致命质疑：</strong>{esc(r1_bear.get('core_thesis'))}</p>
      <p class="summary"><strong>二轮反击拆穿：</strong>{esc(r2_bear.get('rebuttal_to_opponent') or r2_bear.get('core_thesis'))}</p>
      <div class="metric-foot">空头最坏情景：{esc(r2_bear.get('price_scenario') or r1_bear.get('price_scenario'))}</div>
    </div>
  </div>
  <div class="card" style="margin-top:14px">
    <div class="card-head"><span class="role-title">研究主管 · 蔡定锋裁决</span><span class="badge">胜出方：{esc(rv.get('winner_side'))} · 确信度 {esc(rv.get('conviction_1_to_10'))}/10</span></div>
    <p class="summary"><strong>核心裁决逻辑：</strong>{esc(rv.get('decisive_logic'))}</p>
    <p class="summary"><strong>未决分歧点：</strong>{esc(rv.get('key_unresolved_divergence'))}</p>
    <div class="sub-label" style="color:var(--accent);margin-top:8px">后续核心证伪/跟踪指标：</div>
    <ul class="bullet">{triggers}</ul>
  </div>

  <h2>Phase 3 · 交易员程交远分档执行方案</h2>
  <div class="card">
    <p class="summary"><strong>执行模式：</strong>{esc(tp.get('action_type'))} — {esc(tp.get('execution_notes'))}</p>
    <table>
      <thead><tr><th>档位</th><th>精确挂单价格区间</th><th>占目标仓位比例</th><th>触发执行条件</th></tr></thead>
      <tbody>{''.join(tranche_rows)}</tbody>
    </table>
  </div>

  <h2>Phase 4 · 三派风控博弈 & 风险主管严控风终审</h2>
  <div class="grid-3">{''.join(risk_cards)}</div>
  <div class="card" style="margin-top:14px;border-color:#92400e">
    <div class="card-head"><span class="role-title" style="color:var(--amber)">风险主管 · 严控风终审指令</span><span class="badge">单笔最大容忍净值回撤：{esc(rk.get('max_single_trade_loss_pct_of_nav'))}%</span></div>
    <p class="summary">{esc(rk.get('verdict_rationale'))}</p>
    <div class="sub-label neg">不可触碰的硬风控红线：</div>
    <ul class="bullet">{redlines}</ul>
  </div>

  <div class="footer">注：本看板由多智能体投研系统基于公开市场数据自动生成，仅供辅助投研与风控参考，不构成保本承诺或直接投资建议。</div>
</div>
</body>
</html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="渲染交易分析团队交互式 HTML 决策看板")
    parser.add_argument("json_path", help="deep_decision.py 生成的 JSON 文件路径")
    parser.add_argument("--out", help="输出 HTML 文件路径（默认同目录同名 .html）")
    args = parser.parse_args()

    src = Path(args.json_path)
    data = json.loads(src.read_text(encoding="utf-8"))
    out_path = Path(args.out) if args.out else src.with_suffix(".html")
    out_path.write_text(render_html(data), encoding="utf-8")
    print(f"HTML 决策看板已生成：{out_path}")


if __name__ == "__main__":
    main()
