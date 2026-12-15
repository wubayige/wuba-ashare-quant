#!/usr/bin/env python3
"""
雾吧组合 · 离线交互式 HTML 交易系统看板生成器 (Claude Editorial Minimalism 暖纸极简风格)
支持渲染两种模式：
  1. 每日看盘主页看板（大盘温度计 + 四策略精选池 + 一键导出 + 因子进化 + 回测净值 + 台账追踪）
  2. 单股四策略深度体检看板（44项指标亮灯矩阵 + 60日K线走势 + 分档交易计划）
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from wuba_indicators import STRATEGY_META


def esc(val: object) -> str:
    return html.escape(str(val if val is not None else "N/A"))


def _svg_equity_chart(strategies_bt: dict[str, Any]) -> str:
    """生成四大策略组合回测净值对比 SVG 折线图（暖白纸张适配配色）。"""
    palette = {
        "ultrashort": "#C96442",  # Claude 赤陶橙
        "bottom": "#15803D",      # 森林绿
        "relay": "#2563EB",       # 钴蓝
        "breakout": "#7C3AED",    # 紫罗兰
    }
    w, h, pad_l, pad_r, pad_t, pad_b = 880, 260, 56, 24, 24, 38
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    all_navs: list[float] = [1.0]
    series_list: list[tuple[str, str, str, list[dict[str, Any]]]] = []
    for skey, info in strategies_bt.items():
        curve = info.get("summary", {}).get("equity_curve", [])
        if len(curve) >= 2:
            series_list.append((skey, info["strategy_name"], palette.get(skey, "#52525B"), curve))
            all_navs.extend(float(pt["nav"]) for pt in curve)

    if not series_list:
        return '<div class="empty-note">暂无足够回测样本绘制净值曲线</div>'

    min_v = min(all_navs) * 0.985
    max_v = max(all_navs) * 1.015
    span_v = max(max_v - min_v, 0.05)

    def y_pos(v: float) -> float:
        return pad_t + plot_h - ((v - min_v) / span_v) * plot_h

    grid_lines = []
    for step in range(5):
        val = min_v + span_v * (step / 4.0)
        y = y_pos(val)
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" stroke="#EAE8E1" stroke-dasharray="3 3"/>'
            f'<text x="{pad_l - 10}" y="{y + 4:.1f}" fill="#78716C" font-size="11" font-family="ui-monospace,monospace" text-anchor="end">{val:.2f}</text>'
        )

    base_y = y_pos(1.0)
    grid_lines.append(
        f'<line x1="{pad_l}" y1="{base_y:.1f}" x2="{w - pad_r}" y2="{base_y:.1f}" stroke="#D6D3CD" stroke-width="1.2"/>'
    )

    paths = []
    legends = []
    for idx, (skey, sname, color, curve) in enumerate(series_list):
        m = len(curve)
        pts = []
        for i, pt in enumerate(curve):
            x = pad_l + (i / max(1, m - 1)) * plot_w
            y = y_pos(float(pt["nav"]))
            pts.append(f"{x:.1f},{y:.1f}")
        paths.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="2.2" points="{" ".join(pts)}" stroke-linejoin="round" stroke-linecap="round"/>'
        )
        end_nav = float(curve[-1]["nav"])
        lx = pad_l + idx * 195
        legends.append(
            f'<rect x="{lx}" y="{h - 17}" width="12" height="3.5" fill="{color}" rx="2"/>'
            f'<text x="{lx + 18}" y="{h - 11}" fill="#3F3F46" font-size="12" font-weight="500">{esc(sname)} ({end_nav:.3f})</text>'
        )

    return f"""
    <svg viewBox="0 0 {w} {h}" class="chart-svg">
      {''.join(grid_lines)}
      {''.join(paths)}
      {''.join(legends)}
    </svg>
    """


def _svg_kline_chart(kline: list[dict[str, Any]], stop_loss: float | None = None, tp1: float | None = None) -> str:
    """绘制近60日收盘走势与止损/第一目标位参考线（暖白纸张风格）。"""
    if len(kline) < 5:
        return ""
    w, h, pad_l, pad_r, pad_t, pad_b = 880, 235, 56, 24, 22, 30
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    closes = [float(x["close"]) for x in kline]
    vals = list(closes)
    if stop_loss:
        vals.append(stop_loss)
    if tp1:
        vals.append(tp1)
    min_v = min(vals) * 0.98
    max_v = max(vals) * 1.02
    span = max(max_v - min_v, 0.01)

    def y_pos(v: float) -> float:
        return pad_t + plot_h - ((v - min_v) / span) * plot_h

    pts = []
    for i, c in enumerate(closes):
        x = pad_l + (i / max(1, len(closes) - 1)) * plot_w
        pts.append(f"{x:.1f},{y_pos(c):.1f}")

    area_pts = f"{pad_l},{pad_t + plot_h} " + " ".join(pts) + f" {pad_l + plot_w},{pad_t + plot_h}"
    overlays = []
    if stop_loss:
        sy = y_pos(stop_loss)
        overlays.append(
            f'<line x1="{pad_l}" y1="{sy:.1f}" x2="{w - pad_r}" y2="{sy:.1f}" stroke="#15803D" stroke-dasharray="5 4" stroke-width="1.4"/>'
            f'<text x="{w - pad_r - 4}" y="{sy - 5:.1f}" fill="#15803D" font-size="11" font-weight="600" text-anchor="end">硬止损 {stop_loss}</text>'
        )
    if tp1:
        ty = y_pos(tp1)
        overlays.append(
            f'<line x1="{pad_l}" y1="{ty:.1f}" x2="{w - pad_r}" y2="{ty:.1f}" stroke="#C53030" stroke-dasharray="5 4" stroke-width="1.4"/>'
            f'<text x="{w - pad_r - 4}" y="{ty - 5:.1f}" fill="#C53030" font-size="11" font-weight="600" text-anchor="end">第一目标 {tp1}</text>'
        )

    return f"""
    <svg viewBox="0 0 {w} {h}" class="chart-svg">
      <defs>
        <linearGradient id="priceGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#C96442" stop-opacity="0.22"/>
          <stop offset="100%" stop-color="#C96442" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      <polygon points="{area_pts}" fill="url(#priceGrad)"/>
      <polyline fill="none" stroke="#C96442" stroke-width="2.3" points="{' '.join(pts)}" stroke-linejoin="round"/>
      {''.join(overlays)}
      <text x="{pad_l}" y="{h - 8}" fill="#78716C" font-size="11" font-family="ui-monospace,monospace">{esc(kline[0]['date'])}</text>
      <text x="{w - pad_r}" y="{h - 8}" fill="#78716C" font-size="11" font-family="ui-monospace,monospace" text-anchor="end">{esc(kline[-1]['date'])}</text>
    </svg>
    """


BASE_CSS = """
:root {
  --bg: #FAF9F6;
  --surface: #FFFFFF;
  --surface-subtle: #F4F2EC;
  --border: #E6E3DC;
  --border-strong: #D6D2C9;
  --text: #1A1917;
  --text-secondary: #57534E;
  --text-muted: #78716C;
  --accent: #C96442;
  --accent-soft: #FDF3EF;
  --accent-border: #F2CFC2;
  --up: #C53030;
  --up-bg: #FEF2F2;
  --down: #15803D;
  --down-bg: #F0FDF4;
  --shadow: 0 1px 2px rgba(26, 25, 23, 0.04), 0 4px 12px rgba(26, 25, 23, 0.02);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 36px 24px 56px;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Inter", sans-serif;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 1180px; margin: 0 auto; }
.serif { font-family: "Noto Serif SC", "Songti SC", "STSong", Georgia, serif; }
.mono { font-family: ui-monospace, "SF Mono", "JetBrains Mono", Menlo, monospace; font-variant-numeric: tabular-nums; }

.topbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-end;
  gap: 18px;
  padding-bottom: 22px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 24px;
}
.brand-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  padding: 3px 10px;
  border-radius: 999px;
  margin-bottom: 10px;
}
.topbar h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--text);
}
.sub-meta {
  margin-top: 8px;
  font-size: 13px;
  color: var(--text-muted);
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
}
.action-bar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
.btn {
  background: var(--text);
  color: #FAF9F6;
  border: 1px solid var(--text);
  padding: 9px 16px;
  border-radius: 10px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  transition: all 0.15s ease;
}
.btn:hover { background: #33312E; border-color: #33312E; }
.btn-accent { background: var(--accent); border-color: var(--accent); color: #fff; }
.btn-accent:hover { background: #B55434; border-color: #B55434; }
.btn-ghost {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border-strong);
}
.btn-ghost:hover { background: var(--surface-subtle); }

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 14px;
  margin-bottom: 22px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 18px 20px;
  box-shadow: var(--shadow);
}
.kpi-label { font-size: 12px; color: var(--text-muted); font-weight: 500; margin-bottom: 6px; }
.kpi-val { font-size: 22px; font-weight: 700; color: var(--text); letter-spacing: -0.02em; }
.kpi-foot { font-size: 12px; color: var(--text-secondary); margin-top: 6px; }

.meter-bar-bg { height: 7px; background: var(--surface-subtle); border-radius: 999px; overflow: hidden; margin: 10px 0 6px; }
.meter-bar-fill { height: 100%; border-radius: 999px; }

.advice-banner {
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  border-left: 3px solid var(--accent);
  border-radius: 10px;
  padding: 12px 16px;
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 24px;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 10px;
  align-items: center;
}
.hot-pills { display: flex; flex-wrap: wrap; gap: 6px; }
.pill {
  font-size: 12px;
  color: var(--text-secondary);
  background: var(--surface);
  border: 1px solid var(--border);
  padding: 2px 9px;
  border-radius: 999px;
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin: 28px 0 12px;
}
.section-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--text);
  margin: 0;
}
.section-sub { font-size: 12px; color: var(--text-muted); }

.grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 14px; margin-bottom: 18px; }
.grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; }

.strat-card h3 { margin: 0 0 6px; font-size: 15px; display: flex; justify-content: space-between; align-items: center; }
.strat-badge { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 999px; }
.badge-open { background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-border); }
.badge-stop { background: var(--surface-subtle); color: var(--text-muted); border: 1px solid var(--border); }

.tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 14px;
  flex-wrap: wrap;
}
.tab-btn {
  background: transparent;
  color: var(--text-muted);
  border: none;
  border-bottom: 2px solid transparent;
  padding: 9px 14px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  margin-bottom: -1px;
  transition: all 0.15s ease;
}
.tab-btn:hover { color: var(--text); }
.tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); font-weight: 600; }
.tab-panel { display: none; }
.tab-panel.active { display: block; }

table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 10px 10px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }
th {
  color: var(--text-muted);
  font-weight: 600;
  font-size: 12px;
  background: var(--bg);
}
tr:last-child td { border-bottom: none; }
tr:hover td { background: #FAF8F3; }

.tag-on {
  display: inline-block;
  margin: 2px 4px 2px 0;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 11.5px;
  background: var(--accent-soft);
  color: #9A4123;
  border: 1px solid var(--accent-border);
}
.tag-off {
  display: inline-block;
  margin: 2px 4px 2px 0;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 11.5px;
  background: var(--surface-subtle);
  color: var(--text-muted);
  border: 1px solid var(--border);
}
.pos { color: var(--up); font-weight: 600; }
.neg { color: var(--down); font-weight: 600; }
.chart-svg { width: 100%; height: auto; display: block; background: #FCFCFA; border-radius: 10px; border: 1px solid var(--border); }
.search-input {
  background: var(--bg);
  color: var(--text);
  border: 1px solid var(--border-strong);
  border-radius: 9px;
  padding: 8px 13px;
  font-size: 13px;
  width: 280px;
  margin-bottom: 12px;
  outline: none;
}
.search-input:focus { border-color: var(--accent); background: #fff; }
.empty-note { padding: 24px; text-align: center; color: var(--text-muted); font-size: 13px; }
.table-scroll { width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; }
.foot {
  margin-top: 34px;
  padding-top: 18px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-muted);
  text-align: center;
}
@media (max-width: 768px) {
  body { padding: 18px 14px 36px; }
  .topbar h1 { font-size: 22px; }
  .grid-2, .grid-4, .kpi-grid { grid-template-columns: 1fr; }
  .search-input { width: 100%; }
  th, td { white-space: nowrap; font-size: 12px; padding: 8px; }
}
"""


def _build_csv_export_text(rows: list[dict[str, Any]]) -> str:
    headers = [
        "信号日期", "证券代码", "股票名称", "策略名称", "策略得分",
        "方向", "建议下单限价", "参考买入区间", "建议仓位(%)",
        "硬止损价", "止损幅度(%)", "第一止盈位", "第二止盈位", "盈亏比",
        "建议持有期", "基本面星级", "核心触发指标",
    ]
    lines = [",".join(headers)]
    for r in rows:
        vals = [
            r.get("trade_date", ""), r.get("terminal_code", ""), r.get("name", ""),
            r.get("strategy_name", ""), r.get("score", ""), "BUY",
            r.get("limit_price", ""), r.get("entry_zone", ""), r.get("rec_pos_pct", ""),
            r.get("stop_loss", ""), r.get("stop_loss_pct", ""), r.get("target_1", ""),
            r.get("target_2", ""), r.get("rr_ratio", ""), r.get("hold_days", ""),
            r.get("star_rating", ""), "|".join(r.get("triggered_names", [])),
        ]
        safe_vals = ['"' + str(v).replace('"', '""') + '"' for v in vals]
        lines.append(",".join(safe_vals))
    return "\n".join(lines)


def render_daily_html(
    scan_data: dict[str, Any],
    bt_data: dict[str, Any] | None = None,
    out_path: Path | None = None,
    evolution_data: dict[str, Any] | None = None,
    tracker_rows: list[dict[str, Any]] | None = None,
    public_mode: bool = False,
) -> Path:
    """渲染雾吧每日看盘一站式交互 HTML 主页（public_mode=True 时输出脱敏公开分享版）。"""
    hot_list = scan_data.get("hot_industries", [])[:8]
    hot_pills = "".join(f'<span class="pill">{esc(s)}</span>' for s in hot_list)
    reg = scan_data.get("market_regime", {})
    scales = reg.get("strategy_scales", {})
    evolved_badge = "自进化加权模型" if scan_data.get("weights_evolved") else "默认等权模型"
    temp_val = float(reg.get("temp_score", 50.0) or 50.0)
    temp_color = "#C96442" if temp_val >= 70 else ("#D97706" if temp_val >= 45 else "#78716C")

    active_rows: list[dict[str, Any]] = []
    active_codes: list[str] = []
    seen_codes: set[str] = set()
    for skey, picks in scan_data.get("picks_by_strategy", {}).items():
        if float(scales.get(skey, 1.0)) > 0:
            for p in picks:
                active_rows.append(p)
                if p["code"] not in seen_codes:
                    seen_codes.add(p["code"])
                    active_codes.append(p["code"])
    watchlist_text = "\\n".join(active_codes)
    csv_export_js = '""' if public_mode else json.dumps(_build_csv_export_text(active_rows), ensure_ascii=False)

    strat_cards = []
    tab_btns = []
    tab_panels = []
    # 默认激活第一个开启开仓的策略标签
    default_active_idx = 0
    for idx, (skey, _) in enumerate(scan_data.get("picks_by_strategy", {}).items()):
        if float(scales.get(skey, 1.0)) > 0:
            default_active_idx = idx
            break

    for idx, (skey, picks) in enumerate(scan_data.get("picks_by_strategy", {}).items()):
        meta = STRATEGY_META[skey]
        active = "active" if idx == default_active_idx else ""
        sc_scale = float(scales.get(skey, 1.0))
        badge_cls = "badge-stop" if sc_scale <= 0 else "badge-open"
        gate_badge = "暂停新仓" if sc_scale <= 0 else f"仓位 {sc_scale:.2f}x"
        top_hint = f"{picks[0]['name']} · {picks[0]['score']}分" if picks else "暂无入选标的"
        strat_cards.append(
            f"""
            <div class="card strat-card">
              <h3><span>{esc(meta['name'])}</span><span class="strat-badge {badge_cls}">{esc(gate_badge)}</span></h3>
              <div style="font-size:12px;color:var(--text-muted);margin-bottom:10px;min-height:36px;">{esc(meta['desc'])}</div>
              <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:13px;border-top:1px solid var(--border);padding-top:8px;">
                <span style="color:var(--text-secondary);">领衔：<strong style="color:var(--text);">{esc(top_hint)}</strong></span>
                <span class="mono" style="color:var(--accent);font-weight:700;">{len(picks)} 只</span>
              </div>
            </div>
            """
        )
        tab_btns.append(
            f'<button class="tab-btn {active}" onclick="switchTab(\'{skey}\', this)">{esc(meta["name"])} ({len(picks)})</button>'
        )

        rows_html = []
        for p in picks:
            pct_cls = "pos" if p["pct_1d"] >= 0 else "neg"
            trigs = "".join(f'<span class="tag-on">{esc(t)}</span>' for t in p["triggered_names"][:5])
            pos_display = f"{p['hold_days']}" if public_mode else (f"{p['rec_pos_pct']}%" if sc_scale > 0 else "0.0% (观望)")
            pos_sub = f"系数 {sc_scale:.2f}x" if public_mode else p["hold_days"]
            rows_html.append(
                f"""
                <tr>
                  <td><strong class="mono">{esc(p['code'])}</strong><br><span style="color:var(--text-secondary)">{esc(p['name'])}</span></td>
                  <td class="mono">{esc(p['close'])}<br><span class="{pct_cls}">{p['pct_1d']:+.2f}%</span></td>
                  <td class="mono"><strong style="color:var(--accent)">{esc(p['score'])}</strong><br><span style="font-size:11px;color:var(--text-muted)">{esc(p['star_rating'])}★</span></td>
                  <td>{trigs}</td>
                  <td class="mono">{esc(p['entry_zone'])}</td>
                  <td class="mono neg">{esc(p['stop_loss'])}<br>(-{esc(p['stop_loss_pct'])}%)</td>
                  <td class="mono pos">{esc(p['target_1'])} / {esc(p['target_2'])}<br><span style="color:var(--text-muted);font-weight:400">R/R {esc(p['rr_ratio'])}</span></td>
                  <td class="mono"><strong>{esc(pos_display)}</strong><br><span style="font-size:11px;color:var(--text-muted)">{esc(pos_sub)}</span></td>
                </tr>
                """
            )
        table_body = (
            f"""
            <div class="table-scroll">
            <table>
              <thead><tr>
                <th>代码 / 名称</th><th>现价 / 涨跌</th><th>雾吧分 / 星级</th><th>核心触发指标</th>
                <th>{'技术观察区' if public_mode else '参考买点'}</th><th>{'参考止损位' if public_mode else '硬止损'}</th><th>参考目标 (1 / 2)</th><th>{'持有周期' if public_mode else '建议仓位'}</th>
              </tr></thead>
              <tbody>{''.join(rows_html) if rows_html else '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:24px;">今日无符合门槛标的</td></tr>'}</tbody>
            </table>
            </div>
            """
        )
        tab_panels.append(f'<div id="panel-{skey}" class="tab-panel {active}">{table_body}</div>')

    pool_rows = []
    for item in scan_data.get("all_evaluated_summary", []):
        pcls = "pos" if (item.get("pct_1d") or 0) >= 0 else "neg"
        pool_rows.append(
            f"""
            <tr class="pool-row" data-key="{esc(item['code'])} {esc(item['name'])}">
              <td><strong class="mono">{esc(item['code'])}</strong> {esc(item['name'])}</td>
              <td class="mono">{esc(item['close'])} <span class="{pcls}">({item.get('pct_1d', 0):+.2f}%)</span></td>
              <td><strong style="color:var(--accent)">{esc(item['best_strategy'])}</strong> <span class="mono">({esc(item['best_score'])})</span></td>
              <td class="mono">{esc(item.get('ultrashort'))}</td>
              <td class="mono">{esc(item.get('bottom'))}</td>
              <td class="mono">{esc(item.get('relay'))}</td>
              <td class="mono">{esc(item.get('breakout'))}</td>
              <td class="mono">{esc(item.get('star'))}★</td>
            </tr>
            """
        )
    pool_html = f"""
    <div class="section-head">
      <h2 class="section-title serif">全扫描池四维评分查询</h2>
      <span class="section-sub">共扫描 {len(pool_rows)} 只标的</span>
    </div>
    <div class="card">
      <input class="search-input" type="text" placeholder="输入股票代码或简称即时过滤..." oninput="filterPool(this.value)"/>
      <div style="max-height:360px;overflow-y:auto;">
        <table>
          <thead><tr><th>标的</th><th>现价 (涨跌)</th><th>最佳匹配策略</th><th>超短</th><th>潜伏</th><th>中继</th><th>突破</th><th>星级</th></tr></thead>
          <tbody>{''.join(pool_rows)}</tbody>
        </table>
      </div>
    </div>
    """

    evo_html = ""
    if evolution_data and evolution_data.get("attribution"):
        evo_rows = []
        for a in evolution_data["attribution"]:
            w = float(a.get("进化权重", 1.0))
            w_style = "color:#C96442;font-weight:700;" if w > 1.0 else ("color:var(--text-muted);" if w < 0.85 else "")
            lift = float(a.get("胜率提升(%)", 0.0))
            evo_rows.append(
                f"""
                <tr>
                  <td>{esc(a.get('策略'))}</td>
                  <td><strong>{esc(a.get('指标'))}</strong></td>
                  <td class="mono">{esc(a.get('样本数'))}</td>
                  <td class="mono">{esc(a.get('触发胜率(%)'))}% <span style="color:var(--text-muted)">(基准 {esc(a.get('基准胜率(%)'))}%)</span></td>
                  <td class="mono {'pos' if lift >= 0 else 'neg'}">{lift:+.1f}%</td>
                  <td class="mono" style="{w_style}">{w:.2f}x</td>
                </tr>
                """
            )
        evo_html = f"""
        <div class="section-head">
          <h2 class="section-title serif">因子自进化权重归因</h2>
          <span class="section-sub">上次进化：{esc(evolution_data.get('updated_at'))}</span>
        </div>
        <div class="card" style="max-height:360px;overflow-y:auto;">
          <table>
            <thead><tr><th>所属策略</th><th>量化因子</th><th>样本量</th><th>触发胜率</th><th>胜率提升</th><th>进化权重</th></tr></thead>
            <tbody>{''.join(evo_rows)}</tbody>
          </table>
        </div>
        """

    trk_html = ""
    if (not public_mode) and (tracker_rows is not None):
        t_rows = []
        for r in reversed(tracker_rows[-20:]):
            rv = r.get("收益率%", "")
            rcls = "pos" if (str(rv).replace(".", "", 1).replace("-", "", 1).isdigit() and float(rv) > 0) else ("neg" if str(rv).startswith("-") else "")
            t_rows.append(
                f"""
                <tr>
                  <td class="mono">{esc(r.get('决策日期'))}</td>
                  <td><strong class="mono">{esc(r.get('代码'))}</strong> {esc(r.get('名称'))}</td>
                  <td>{esc(r.get('模式'))}</td>
                  <td class="mono">{esc(r.get('参考入场区间'))}</td>
                  <td class="mono neg">{esc(r.get('硬止损位'))}</td>
                  <td class="mono pos">{esc(r.get('第一目标位'))}</td>
                  <td>{esc(r.get('当前状态'))}</td>
                  <td class="mono {rcls}">{esc(rv) if rv != '' else '-'}%</td>
                </tr>
                """
            )
        trk_html = f"""
        <div class="section-head">
          <h2 class="section-title serif">实战跟踪台账</h2>
          <span class="section-sub">数据来源：portfolio/decision_tracker.csv</span>
        </div>
        <div class="card">
          <table>
            <thead><tr><th>日期</th><th>标的</th><th>策略模式</th><th>参考买点</th><th>硬止损</th><th>第一目标</th><th>状态</th><th>收益率</th></tr></thead>
            <tbody>{''.join(t_rows) if t_rows else '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:20px;">暂无跟单记录，运行 daily --record-top 或 track 命令登记后显示</td></tr>'}</tbody>
          </table>
        </div>
        """

    bt_html = ""
    if bt_data:
        bt_rows = []
        for skey, info in bt_data.get("strategies", {}).items():
            s = info["summary"]
            bt_rows.append(
                f"""
                <tr>
                  <td><strong>{esc(info['strategy_name'])}</strong></td>
                  <td class="mono">{esc(s['trade_count'])}</td>
                  <td class="mono">{esc(s['win_rate_pct'])}%</td>
                  <td class="mono {'pos' if s['avg_ret_pct'] >= 0 else 'neg'}">{s['avg_ret_pct']:+.2f}%</td>
                  <td class="mono">{esc(s['payoff_ratio'])}</td>
                  <td class="mono {'pos' if s['total_compounded_pct'] >= 0 else 'neg'}">{s['total_compounded_pct']:+.2f}%</td>
                  <td class="mono neg">-{esc(s['max_drawdown_pct'])}%</td>
                  <td class="mono">{esc(s['avg_hold_days'])}天</td>
                </tr>
                """
            )
        bt_html = f"""
        <div class="section-head">
          <h2 class="section-title serif">四策略历史回测验证</h2>
          <span class="section-sub">样本 {esc(bt_data.get('stock_count'))} 只 · 近 {esc(bt_data.get('days'))} 天 · {'已启用大盘择时' if bt_data.get('use_regime', True) else '未启用择时'}</span>
        </div>
        <div class="card" style="margin-bottom:14px;">{_svg_equity_chart(bt_data.get('strategies', {}))}</div>
        <div class="card">
          <table>
            <thead><tr><th>策略</th><th>交易笔数</th><th>胜率</th><th>单笔均收益</th><th>盈亏比</th><th>组合累计收益</th><th>最大回撤</th><th>平均持股</th></tr></thead>
            <tbody>{''.join(bt_rows)}</tbody>
          </table>
        </div>
        """

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>{'雾吧组合 · 每日量化观察看板（分享版）' if public_mode else '雾吧每日看盘主页'} · {esc(scan_data.get('trade_date'))}</title>
<style>{BASE_CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div>
      <div class="brand-eyebrow">{'WUBA QUANT RESEARCH · PUBLIC EDITION' if public_mode else 'WUBA QUANTITATIVE DESK · A-SHARE'}</div>
      <h1 class="serif">{'雾吧组合 · 每日A股四维量化看板' if public_mode else '雾吧组合 · 每日看盘与量化决策主页'}</h1>
      <div class="sub-meta">
        <span>最新交易日 <strong class="mono" style="color:var(--text)">{esc(scan_data.get('trade_date'))}</strong></span>
        <span>打分模式 <strong style="color:var(--text)">{esc(evolved_badge)}</strong></span>
        <span>股票池 <strong style="color:var(--text)">{esc(scan_data.get('universe_desc'))}</strong></span>
        <span>更新于 <span class="mono">{esc(scan_data.get('generated_at'))}</span></span>
      </div>
    </div>
    <div class="action-bar">
      <button class="btn" id="copyBtn" onclick="copyWatchlist()">复制{'观察' if public_mode else '可买'}自选 ({len(active_codes)})</button>
      {'' if public_mode else f'<button class="btn btn-ghost" onclick="downloadCsv()">导出 QMT/PTrade CSV ({len(active_rows)})</button>'}
    </div>
  </header>

  <section class="kpi-grid">
    <div class="card">
      <div class="kpi-label">大盘牛熊温度开关</div>
      <div class="kpi-val" style="color:{temp_color}">{temp_val:.1f}<span style="font-size:14px;font-weight:500;"> / 100</span></div>
      <div class="meter-bar-bg"><div class="meter-bar-fill" style="width:{min(100.0, max(5.0, temp_val))}%;background:{temp_color};"></div></div>
      <div class="kpi-foot">{esc(reg.get('regime_label', ''))}</div>
    </div>
    <div class="card">
      <div class="kpi-label">建议总仓位上限</div>
      <div class="kpi-val mono">{esc(reg.get('max_total_exposure_pct', 60))}%</div>
      <div class="kpi-foot">单笔最大净值回撤红线 ≤ 2.5%</div>
    </div>
    <div class="card">
      <div class="kpi-label">核心指数均线水位</div>
      <div class="kpi-val mono" style="font-size:16px;line-height:1.4;">
        沪深300：{esc(reg.get('hs300_close'))} <span style="font-size:12px;color:var(--text-muted);font-weight:400;">(MA20 {esc(reg.get('hs300_ma20'))})</span><br>
        中证1000：{esc(reg.get('zz1000_close'))} <span style="font-size:12px;color:var(--text-muted);font-weight:400;">(MA20 {esc(reg.get('zz1000_ma20'))})</span>
      </div>
    </div>
    <div class="card">
      <div class="kpi-label">今日可执行买入信号</div>
      <div class="kpi-val mono">{len(active_codes)} <span style="font-size:14px;font-weight:500;color:var(--text-muted)">只去重标的</span></div>
      <div class="kpi-foot">有效扫描 {esc(scan_data.get('scanned_count'))} 只活跃 A 股</div>
    </div>
  </section>

  <div class="advice-banner">
    <div><strong>择时指引：</strong>{esc(reg.get('advice', ''))}</div>
    <div class="hot-pills">{hot_pills}</div>
  </div>

  <div class="section-head">
    <h2 class="section-title serif">四大策略开关与精选工作台</h2>
    <span class="section-sub">点击标签切换不同交易周期策略</span>
  </div>
  <div class="grid-4">{''.join(strat_cards)}</div>

  <div class="card">
    <div class="tabs">{''.join(tab_btns)}</div>
    {''.join(tab_panels)}
  </div>

  {pool_html}
  {bt_html}
  {evo_html}
  {trk_html}

  <footer class="foot">
    {'雾吧四维量化研究系统自动生成 · 仅供量化指标研究与数据观察参考，不构成任何证券买卖建议或收益承诺，投资须谨慎。' if public_mode else '雾吧四维量化交易系统 · 建议将本页设为浏览器书签，每日运行选股后直接刷新查看 · 严格执行止损纪律'}
  </footer>
</div>
<script>
const WATCHLIST_STR = "{watchlist_text}";
const CSV_STR = {csv_export_js};
const TRADE_DATE = "{esc(scan_data.get('trade_date'))}";

function switchTab(key, btn) {{
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('panel-' + key).classList.add('active');
}}

function copyWatchlist() {{
  if (!WATCHLIST_STR) {{ alert('当前大盘环境下暂无可观察信号'); return; }}
  const done = () => {{
    const btn = document.getElementById('copyBtn');
    const old = btn.innerText;
    btn.innerText = '已复制 {len(active_codes)} 只代码 (可直接粘贴)';
    setTimeout(() => btn.innerText = old, 2500);
  }};
  if (navigator.clipboard && window.isSecureContext) {{
    navigator.clipboard.writeText(WATCHLIST_STR).then(done).catch(() => fallbackCopy(done));
  }} else {{
    fallbackCopy(done);
  }}
}}

function fallbackCopy(cb) {{
  const ta = document.createElement("textarea");
  ta.value = WATCHLIST_STR;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  try {{
    if (document.execCommand("copy")) {{ cb(); }}
    else {{ prompt("请手动复制以下自选股代码：", WATCHLIST_STR); }}
  }} catch (e) {{
    prompt("请手动复制以下自选股代码：", WATCHLIST_STR);
  }}
  document.body.removeChild(ta);
}}

function downloadCsv() {{
  const blob = new Blob(["\\uFEFF" + CSV_STR], {{ type: "text/csv;charset=utf-8;" }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "wuba_signals_" + TRADE_DATE + "_qmt_ptrade.csv";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}}

function filterPool(kw) {{
  const q = kw.trim().toLowerCase();
  document.querySelectorAll('.pool-row').forEach(tr => {{
    const txt = tr.getAttribute('data-key').toLowerCase();
    tr.style.display = (!q || txt.includes(q)) ? '' : 'none';
  }});
}}
</script>
</body>
</html>"""

    target = out_path or (Path(scan_data["exports"]["qmt_ptrade_csv"]).resolve().parent.parent / f"wuba_daily_{scan_data.get('trade_date')}.html")
    target.write_text(html_doc, encoding="utf-8")
    return target


def render_public_html(
    scan_data: dict[str, Any],
    bt_data: dict[str, Any] | None = None,
    out_path: Path | None = None,
    evolution_data: dict[str, Any] | None = None,
) -> Path:
    """渲染对外公开分享版 HTML（已脱敏去除私人台账与实盘下单导出，兼容手机端）。"""
    return render_daily_html(
        scan_data=scan_data,
        bt_data=bt_data,
        out_path=out_path,
        evolution_data=evolution_data,
        tracker_rows=None,
        public_mode=True,
    )


def render_stock_html(stock_data: dict[str, Any], bt_map: dict[str, Any] | None = None, out_path: Path | None = None) -> Path:
    """渲染单只 A 股的四策略全指标体检 HTML 看板（Claude 暖纸极简风格）。"""
    tp = stock_data["trade_plan"]
    chip = stock_data.get("chip", {})
    fund = stock_data.get("fundamentals", {})
    ff = stock_data.get("fund_flow", {})

    strat_cards = []
    for skey, sinfo in stock_data["strategies"].items():
        tags = []
        for it in sinfo["items"]:
            cls = "tag-on" if it["triggered"] else "tag-off"
            mark = "✓ " if it["triggered"] else ""
            tags.append(f'<span class="{cls}" title="{esc(it["detail"])}">{mark}{esc(it["name"])} ({esc(it["value"])})</span>')
        bt_line = ""
        if bt_map and skey in bt_map:
            bs = bt_map[skey].get("summary", {})
            bt_line = f'<div style="font-size:12px;color:var(--text-muted);margin-top:10px;border-top:1px solid var(--border);padding-top:8px;">单股回测：{bs.get("trade_count", 0)}笔 | 胜率 {bs.get("win_rate_pct", 0)}% | 均收益 {bs.get("avg_ret_pct", 0):+.2f}%</div>'
        strat_cards.append(
            f"""
            <div class="card">
              <h3><span>{esc(sinfo['strategy_name'])} <span style="font-size:12px;color:var(--text-muted);font-weight:400;">({sinfo['triggered_count']}/{sinfo['total_count']})</span></span>
              <span class="mono" style="font-size:20px;color:var(--accent);font-weight:700;">{esc(sinfo['score'])}</span></h3>
              <div style="margin-top:8px;">{''.join(tags)}</div>
              {bt_line}
            </div>
            """
        )

    pct_cls = "pos" if stock_data["pct_1d"] >= 0 else "neg"
    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<title>{esc(stock_data['name'])} ({esc(stock_data['code'])}) · 雾吧四策略体检</title>
<style>{BASE_CSS}</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div>
      <div class="brand-eyebrow">WUBA SINGLE STOCK DIAGNOSTIC</div>
      <h1 class="serif">{esc(stock_data['name'])} <span class="mono" style="font-weight:500;color:var(--text-secondary)">({esc(stock_data['code'])})</span></h1>
      <div class="sub-meta">
        <span>最新价 <strong class="mono {pct_cls}">{esc(stock_data['close'])} ({stock_data['pct_1d']:+.2f}%)</strong></span>
        <span>最佳契合 <strong style="color:var(--accent)">{esc(stock_data['best_strategy_name'])} ({esc(stock_data['best_score'])}分)</strong></span>
        <span>基本面 <strong class="mono">{esc(fund.get('star_rating'))}★</strong></span>
        <span>{esc(stock_data['sector_desc'])}</span>
      </div>
    </div>
    <div class="sub-meta">
      <span>筹码获利盘 <strong class="mono">{esc(chip.get('profit_ratio'))}%</strong> (90%集中度 {esc(chip.get('conc_90'))}%)</span>
      <span>资金源 <span class="mono">{esc(stock_data['fund_flow_source'])}</span> (主力 {ff.get('main_pct', 0):+.2f}%)</span>
    </div>
  </header>

  <div class="grid-2" style="margin-bottom:20px;">
    <div class="card">
      <h3 style="margin-top:0;font-size:15px;" class="serif">近 60 日价格走势与风控锚点</h3>
      {_svg_kline_chart(stock_data.get('recent_kline', []), tp['stop_loss'], tp['target_1'])}
    </div>
    <div class="card">
      <h3 style="margin-top:0;font-size:15px;" class="serif">执行与风控计划 ({esc(stock_data['best_strategy_name'])})</h3>
      <table>
        <tbody>
          <tr><th>建议买入区间</th><td class="mono"><strong>{esc(tp['entry_zone'])}</strong></td></tr>
          <tr><th>硬止损价 / 幅度</th><td class="mono neg">{esc(tp['stop_loss'])} (-{esc(tp['stop_loss_pct'])}%)</td></tr>
          <tr><th>第一 / 第二止盈位</th><td class="mono pos">{esc(tp['target_1'])} / {esc(tp['target_2'])} (R/R {esc(tp['rr_ratio'])})</td></tr>
          <tr><th>风控仓位建议</th><td class="mono"><strong>{esc(tp['rec_pos_pct'])}%</strong>（红线上限 {esc(tp['max_pos_pct'])}%）</td></tr>
          <tr><th>策略持有期</th><td>{esc(tp['hold_days'])}</td></tr>
          <tr><th>周线趋势 / 量比</th><td>{'周线上摆多头' if stock_data['weekly_up'] else '周线震荡承压'} · 量比 <span class="mono">{esc(stock_data['vol_ratio'])}</span></td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <div class="section-head">
    <h2 class="section-title serif">四大策略全指标亮灯矩阵</h2>
    <span class="section-sub">鼠标悬停任意指标标签可查看详细判定条件</span>
  </div>
  <div class="grid-2">{''.join(strat_cards)}</div>

  <footer class="foot">雾吧组合量化交易系统 · 客观数据辅助决策，严守止损红线</footer>
</div>
</body>
</html>"""

    target = out_path or Path(f"reports/wuba_{stock_data['code']}_{stock_data['trade_date']}.html")
    target.write_text(html_doc, encoding="utf-8")
    return target
