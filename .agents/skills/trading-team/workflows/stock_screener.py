"""
全市场量化初筛 + 专家团队会诊排位工作流 (run_workflow)
适用场景：从量化初筛候选池（A股/港股/美股/股债金ETF）中剔除伪强势与价值陷阱，
由专家团横向 PK 排出 Top 3 优先买入/配置队列及仓位配比。

Args:
  theme: 筛选主题，如 "A股强势动量选股"、"股债金ETF动量轮动配置"
  screener_file: 量化初筛结果文件路径，默认 "reports/.latest_screener.md"
  macro_file: 宏观大类资产快照路径，默认 "reports/.latest_macro.md"
  extra_goal: 用户额外筛选要求（如行业偏好、持有周期）
"""

import datetime as dt
import json
import re
from pathlib import Path

root = Path(WORKSPACES[0]) if WORKSPACES else Path.cwd()
theme = args.get("theme", "量化选股会诊")
screener_path = root / args.get("screener_file", "reports/.latest_screener.md")
macro_path = root / args.get("macro_file", "reports/.latest_macro.md")
extra_goal = args.get("extra_goal", "在积极进取风格下精选赔率与趋势最优的前3名标的")

screener_data = screener_path.read_text(encoding="utf-8") if screener_path.exists() else "未提供量化候选池。"
macro_data = macro_path.read_text(encoding="utf-8") if macro_path.exists() else "未提供宏观大类快照。"
profile_path = root / "profile" / "investor_profile.md"
investor_profile = profile_path.read_text(encoding="utf-8") if profile_path.exists() else "风险偏好：积极进取型"

COMMON_RULES = "全程简体中文；严禁编造候选池以外的虚假行情数字；必须给出明确淘汰理由与Top 3优先排序。"

# Phase 1: 四位核心评审官并行筛查候选池
phase("Phase 1 · 四维专家并行排雷与初评")
log(f"开始对候选池进行专家会诊：{theme}")

REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "reviewer": {"type": "string"},
        "top_picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "symbol": {"type": "string"},
                    "reason": {"type": "string"},
                    "score": {"type": "number"},
                },
                "required": ["symbol", "reason", "score"],
            },
        },
        "eliminated_traps": {"type": "array", "items": {"type": "string"}},
        "market_regime_note": {"type": "string"},
    },
    "required": ["reviewer", "top_picks", "eliminated_traps", "market_regime_note"],
}

reviewers = [
    (
        "基本面排雷官 · 季本实",
        "从商业质量、估值性价比与景气持续性角度，挑出候选池中基本面最硬的 3-5 只，并明确点名淘汰业绩伪增长或高估陷阱。",
    ),
    (
        "技术趋势官 · 涂一线",
        "从动量结构、均线健康度、RSI过热程度与波动率性价比角度，挑出买点结构最漂亮、盈亏比最高的 3-5 只，淘汰已极度超买或破位标的。",
    ),
    (
        "空头排雷官 · 熊正寒",
        "专门负责泼冷水与排雷！指出候选池中最容易让追高者站岗、或受当前宏观环境（结合全球大类快照）压制的标的。",
    ),
    (
        "风控配置官 · 严控风",
        "对照投资者画像与全球股债金波动率，给出组合层面的最大仓位预算、进攻/防守资产配比建议与相关性分散原则。",
    ),
]

reviews = await parallel(
    reviewers,
    lambda item: agent(
        f"{item[1]}\n{COMMON_RULES}\n\n"
        f"【筛选主题】{theme}\n【用户目标】{extra_goal}\n"
        f"【个人投资画像】\n{investor_profile}\n\n"
        f"【宏观大类资产快照】\n{macro_data}\n\n"
        f"【量化初筛候选池】\n{screener_data}",
        schema=REVIEW_SCHEMA,
        role=item[0],
        model="flash",
    ),
)

# Phase 2: 首席策略官何执舟 + 研究主管蔡定锋 拍板最终 Top 3 与组合配置方案
phase("Phase 2 · 投委会终审排位与组合配比")

FINAL_RANK_SCHEMA = {
    "type": "object",
    "properties": {
        "top_3_symbols": {"type": "array", "items": {"type": "string"}},
        "market_regime_summary": {"type": "string"},
        "markdown_report": {"type": "string"},
    },
    "required": ["top_3_symbols", "market_regime_summary", "markdown_report"],
}

final_rank = await agent(
    f"你是首席策略官何执舟（联合研究主管蔡定锋）。请综合四位评审官的排雷与打分，输出最终《量化精选与组合配置决议》（Markdown）。\n{COMMON_RULES}\n\n"
    f"【筛选主题】{theme}\n【用户目标】{extra_goal}\n"
    f"【个人投资画像】\n{investor_profile}\n\n"
    f"【宏观大类快照】\n{macro_data}\n\n"
    f"【量化候选池】\n{screener_data}\n\n"
    f"【四位评审官意见】\n{json.dumps(reviews, ensure_ascii=False, indent=2)}\n\n"
    "markdown_report 必须包含：\n"
    "1. 当前市场宏观温度与风格判断（适合积极进攻 / 结构轮动 / 防守为主）\n"
    "2. 最终入选 Top 3 优先队列对比表（代码名称、入选核心逻辑、建议配置权重%、关键观察/止损位、适合角色：进攻矛/核心底座/对冲盾）\n"
    "3. 被淘汰的典型陷阱标的及避坑理由\n"
    "4. 下一步操作建议（提示可对 Top 1-3 中任意标的启动「13角色单股深度决策」精确到分档挂单）\n"
    "5. 合规风险提示。",
    schema=FINAL_RANK_SCHEMA,
    role="投委会终审 · 何执舟 & 蔡定锋",
    model="inherit",
)

reports_dir = root / "reports"
reports_dir.mkdir(parents=True, exist_ok=True)
today = dt.date.today().strftime("%Y-%m-%d")
safe_theme = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", theme).strip("_")
md_path = reports_dir / f"{today}_{safe_theme}_精选排位.md"
md_path.write_text(final_rank["markdown_report"], encoding="utf-8")

log(f"专家会诊排位完成！Top 3：{', '.join(final_rank['top_3_symbols'])} | 报告：{md_path}")
print(
    json.dumps(
        {
            "top_3_symbols": final_rank["top_3_symbols"],
            "market_regime_summary": final_rank["market_regime_summary"],
            "md_path": str(md_path),
        },
        ensure_ascii=False,
        indent=2,
    )
)
