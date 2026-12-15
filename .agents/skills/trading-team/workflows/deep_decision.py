"""
单股 / ETF 完整 13 角色 5 阶段深度投资决策工作流 (run_workflow)

Args:
  symbol: 标的简称或代码，例如 "贵州茅台(600519)" 或 "NVDA"
  data_file: 相对于工作区的实时数据包路径，默认 "reports/.latest_data.md"
  extra_context: 可选，用户补充的持仓成本、关注问题或最新检索资讯
"""

import datetime as dt
import json
import re
from pathlib import Path

root = Path(WORKSPACES[0]) if WORKSPACES else Path.cwd()
symbol = args.get("symbol", "未命名标的")
data_file = root / args.get("data_file", "reports/.latest_data.md")
extra_context = args.get("extra_context", "")

market_data = data_file.read_text(encoding="utf-8") if data_file.exists() else "未找到实时数据包，请提示数据缺失。"
profile_path = root / "profile" / "investor_profile.md"
investor_profile = profile_path.read_text(encoding="utf-8") if profile_path.exists() else "风险偏好：积极进取型"

COMMON_RULES = (
    "【铁律】全程使用简体中文；严格以提供的数据包与已核实事实为依据，严禁编造任何股价、财务或公告数字；"
    "若某项数据缺失须如实标注；严禁使用‘逢低关注/择机布局’等空话，结论必须具体可量化。"
)

# ==============================================================================
# Phase 1: 四维情报并行调研 (季本实 / 涂一线 / 闻一新 / 莫慌言)
# ==============================================================================
phase("Phase 1 · 四维情报并行调研")
log(f"启动四维分析师并行调研：{symbol}")

ANALYST_SCHEMA = {
    "type": "object",
    "properties": {
        "analyst": {"type": "string"},
        "score_1_to_10": {"type": "number"},
        "stance": {"type": "string"},
        "summary": {"type": "string"},
        "key_bullish_points": {"type": "array", "items": {"type": "string"}},
        "key_risk_points": {"type": "array", "items": {"type": "string"}},
        "key_metrics_or_levels": {"type": "string"},
    },
    "required": [
        "analyst",
        "score_1_to_10",
        "stance",
        "summary",
        "key_bullish_points",
        "key_risk_points",
        "key_metrics_or_levels",
    ],
}

analysts_spec = [
    (
        "基本面分析师 · 季本实",
        "你是基本面分析师季本实。重点拆解标的的商业壁垒、盈利增速、毛利率/ROE/现金流质量、估值水平（PE/PB/PS/PEG/股息率或ETF估值折溢价）及安全边际。给出1-10分基本面评分与合理估值区间。",
    ),
    (
        "技术分析师 · 涂一线",
        "你是技术分析师涂一线。纯粹基于量价结构、MA5/10/20/60/120均线排列、MACD、RSI、KDJ、布林带、52周分位、量比及ATR(14)波动率，判断趋势阶段，并精确给出支撑位S1/S2、压力位R1/R2及结构破位失效价。",
    ),
    (
        "新闻分析师 · 闻一新",
        "你是新闻分析师闻一新。重点分析最新公告/新闻标题、行业景气度、宏观政策及未来1-3个月的核心催化剂或潜在地雷（财报窗口、政策、解禁、竞品冲击）。如数据包新闻不足且有必要，可做1次精准联网核实。",
    ),
    (
        "情绪分析师 · 莫慌言",
        "你是情绪分析师莫慌言。分析市场拥挤度、换手率、主力资金流向、空头比例、分析师预期差与群体情绪温度（极度恐慌/偏冷/中性/偏热/极度拥挤），识别买预期卖事实或恐慌错杀信号。",
    ),
]

phase1_results = await parallel(
    analysts_spec,
    lambda item: agent(
        f"{item[1]}\n\n{COMMON_RULES}\n\n"
        f"【分析标的】{symbol}\n"
        f"【补充背景】{extra_context or '无'}\n\n"
        f"【客观实时数据包】\n{market_data}\n\n"
        "请输出精炼、专业、言之有物的结构化研判，通过 finish 返回。",
        schema=ANALYST_SCHEMA,
        role=item[0],
        model="flash",
    ),
)

phase1_text = json.dumps(phase1_results, ensure_ascii=False, indent=2)
log("四维情报调研完成：" + " | ".join(f"{r['analyst']}({r['score_1_to_10']}分:{r['stance']})" for r in phase1_results))

# ==============================================================================
# Phase 2: 多空双雄 2 轮真辩论 + 研究主管蔡定锋裁决
# ==============================================================================
phase("Phase 2 · 多空双雄2轮真辩论与研究裁决")

bull = agent(
    f"你是多头研究员牛正阳。你的唯一任务是挖掘【{symbol}】最具爆发力的上涨逻辑、预期差、高赔率催化与戴维斯双击路径，并在辩论中针锋相对反驳空头质疑。{COMMON_RULES}",
    role="多头研究员 · 牛正阳",
    model="inherit",
)
bear = agent(
    f"你是空头研究员熊正寒。你的唯一任务是充当冷酷的尽调杀手，揭露【{symbol}】的财务隐患、估值泡沫、竞争恶化、技术破位或黑天鹅陷阱，并在辩论中冷酷拆穿多头的乐观假设。{COMMON_RULES}",
    role="空头研究员 · 熊正寒",
    model="inherit",
)

DEBATE_SCHEMA = {
    "type": "object",
    "properties": {
        "core_thesis": {"type": "string"},
        "arguments": {"type": "array", "items": {"type": "string"}},
        "rebuttal_to_opponent": {"type": "string"},
        "price_scenario": {"type": "string"},
    },
    "required": ["core_thesis", "arguments", "price_scenario"],
}

log("启动第 1 轮多空立论...")
r1_bull, r1_bear = await parallel(
    [
        (bull, f"基于以下四维情报与实时数据，发表你的【第1轮多头立论】（给出3-4条最强买入逻辑及乐观目标情景）：\n\n{phase1_text}"),
        (bear, f"基于以下四维情报与实时数据，发表你的【第1轮空头立论】（给出3-4条最致命看空理由及悲观下跌情景）：\n\n{phase1_text}"),
    ],
    lambda pair: pair[0](pair[1], DEBATE_SCHEMA),
)

log("启动第 2 轮多空交叉锋利反驳...")
r2_bull, r2_bear = await parallel(
    [
        (
            bull,
            f"空头熊正寒提出了如下质疑：\n{json.dumps(r1_bear, ensure_ascii=False, indent=2)}\n\n"
            "请进行【第2轮多头反驳】：逐条回应他的核心攻击点，区分哪些风险已被股价提前计价、哪些属于短期噪音，并重申为什么当下赔率依然偏向多头。",
        ),
        (
            bear,
            f"多头牛正阳提出了如下乐观逻辑：\n{json.dumps(r1_bull, ensure_ascii=False, indent=2)}\n\n"
            "请进行【第2轮空头反击】：逐条戳穿他的假设漏洞，测算如果他的核心前提证伪会导致多大的戴维斯双杀空间。",
        ),
    ],
    lambda pair: pair[0](pair[1], DEBATE_SCHEMA),
)

del bull
del bear

debate_bundle = json.dumps(
    {"round1_bull": r1_bull, "round1_bear": r1_bear, "round2_bull": r2_bull, "round2_bear": r2_bear},
    ensure_ascii=False,
    indent=2,
)

DIRECTOR_SCHEMA = {
    "type": "object",
    "properties": {
        "research_rating": {
            "type": "string",
            "enum": ["强烈看多", "逢低偏多", "中性观望", "逢高减仓", "明确回避"],
        },
        "conviction_1_to_10": {"type": "number"},
        "winner_side": {"type": "string"},
        "decisive_logic": {"type": "string"},
        "key_unresolved_divergence": {"type": "string"},
        "tracking_triggers": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "research_rating",
        "conviction_1_to_10",
        "winner_side",
        "decisive_logic",
        "key_unresolved_divergence",
        "tracking_triggers",
    ],
}

research_verdict = await agent(
    f"你是研究主管蔡定锋，必须保持绝对客观中立。请审阅【{symbol}】的四维情报与两轮多空交锋记录，做出研究层面终极裁决。\n{COMMON_RULES}\n\n"
    f"【四维情报】\n{phase1_text}\n\n【多空两轮辩论记录】\n{debate_bundle}\n\n"
    "请判断谁的论据更硬、哪方在回避核心矛盾，给出明确评级、赔率胜率权衡及2-3个决定后续成败的跟踪证伪指标。",
    schema=DIRECTOR_SCHEMA,
    role="研究主管 · 蔡定锋",
    model="inherit",
)
log(f"研究主管裁决：{research_verdict['research_rating']}（确信度 {research_verdict['conviction_1_to_10']}/10）")

# ==============================================================================
# Phase 3: 交易员程交远制定可执行交易计划
# ==============================================================================
phase("Phase 3 · 实战交易方案设计")

TRADER_SCHEMA = {
    "type": "object",
    "properties": {
        "action_type": {"type": "string"},
        "strategy_mode": {"type": "string"},
        "entry_tranches": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tranche": {"type": "string"},
                    "price_zone": {"type": "string"},
                    "weight_pct_of_target": {"type": "string"},
                    "trigger_condition": {"type": "string"},
                },
                "required": ["tranche", "price_zone", "weight_pct_of_target", "trigger_condition"],
            },
        },
        "hard_stop_loss": {"type": "string"},
        "take_profit_targets": {"type": "array", "items": {"type": "string"}},
        "risk_reward_ratio": {"type": "string"},
        "holding_horizon": {"type": "string"},
        "proposed_position_pct": {"type": "number"},
        "execution_notes": {"type": "string"},
    },
    "required": [
        "action_type",
        "strategy_mode",
        "entry_tranches",
        "hard_stop_loss",
        "take_profit_targets",
        "risk_reward_ratio",
        "holding_horizon",
        "proposed_position_pct",
        "execution_notes",
    ],
}

trade_plan = await agent(
    f"你是资深交易员程交远。请把研究主管的裁决与技术面真实价位/ATR(14)波动率，转化为明天开盘即可对照执行的精准交易方案。\n{COMMON_RULES}\n\n"
    f"【个人投资画像与纪律】\n{investor_profile}\n\n"
    f"【实时数据包】\n{market_data}\n\n"
    f"【研究主管裁决】\n{json.dumps(research_verdict, ensure_ascii=False, indent=2)}\n\n"
    "要求：明确给出操作模式（右侧突破/回调低吸/左侧分3档建仓/减仓/观望）、精确分档价位与比例、基于ATR或关键结构位的硬止损价、2档止盈目标及盈亏比计算（若盈亏比不足1.8须主动建议降仓或观望）。",
    schema=TRADER_SCHEMA,
    role="交易员 · 程交远",
    model="inherit",
)
log(f"交易员方案：{trade_plan['action_type']} | 拟定仓位 {trade_plan['proposed_position_pct']}% | 止损 {trade_plan['hard_stop_loss']} | 盈亏比 {trade_plan['risk_reward_ratio']}")

# ==============================================================================
# Phase 4: 三派风控并行审校 + 风险主管严控风拍板
# ==============================================================================
phase("Phase 4 · 三派风控压力测试与主管终审")

RISK_OPINION_SCHEMA = {
    "type": "object",
    "properties": {
        "analyst": {"type": "string"},
        "stance": {"type": "string"},
        "suggested_max_position_pct": {"type": "number"},
        "stress_test_or_opportunity": {"type": "string"},
        "modification_advice": {"type": "string"},
    },
    "required": [
        "analyst",
        "stance",
        "suggested_max_position_pct",
        "stress_test_or_opportunity",
        "modification_advice",
    ],
}

risk_specs = [
    (
        "激进风险分析师 · 甘为先",
        "你是激进风险分析师甘为先，代表积极进取进攻视角。重点评估踏空成本、高弹性波段收益最大化与右侧加仓放大复利的可行性。",
    ),
    (
        "保守风险分析师 · 沈行远",
        "你是保守风险分析师沈行远，极端厌恶本金永久性亏损。请做极端压力测试：测算跳空跌穿止损位、行业黑天鹅或大盘暴跌时的账户最大回撤，严查是否触碰风控红线。",
    ),
    (
        "中性风险分析师 · 钟允平",
        "你是中性风险分析师钟允平，以凯利公式与风险预算思维寻找风险收益最优平衡点，提出分批建仓、阶梯止盈或对冲底仓搭配优化建议。",
    ),
]

risk_opinions = await parallel(
    risk_specs,
    lambda item: agent(
        f"{item[1]}\n\n{COMMON_RULES}\n\n"
        f"【个人投资画像】\n{investor_profile}\n\n"
        f"【研究主管裁决】\n{json.dumps(research_verdict, ensure_ascii=False, indent=2)}\n\n"
        f"【交易员方案】\n{json.dumps(trade_plan, ensure_ascii=False, indent=2)}\n\n"
        "请给出旗帜鲜明的风控审校意见与建议仓位上限。",
        schema=RISK_OPINION_SCHEMA,
        role=item[0],
        model="flash",
    ),
)

RISK_CHIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "approval_status": {"type": "string", "enum": ["批准执行", "降仓有条件批准", "否决交易（强制观望）"]},
        "risk_level": {"type": "string", "enum": ["低风险", "中低风险", "中等风险", "中高风险", "高风险"]},
        "approved_max_position_pct": {"type": "number"},
        "max_single_trade_loss_pct_of_nav": {"type": "number"},
        "hard_risk_redlines": {"type": "array", "items": {"type": "string"}},
        "verdict_rationale": {"type": "string"},
    },
    "required": [
        "approval_status",
        "risk_level",
        "approved_max_position_pct",
        "max_single_trade_loss_pct_of_nav",
        "hard_risk_redlines",
        "verdict_rationale",
    ],
}

risk_verdict = await agent(
    f"你是风险主管严控风，手握一票否决权与最终仓位核定权。请对照【个人投资画像】，综合激进/保守/中性三派风险分析师的博弈，做出最终风控审批。\n{COMMON_RULES}\n\n"
    f"【个人投资画像】\n{investor_profile}\n\n"
    f"【交易员方案】\n{json.dumps(trade_plan, ensure_ascii=False, indent=2)}\n\n"
    f"【三派风控意见】\n{json.dumps(risk_opinions, ensure_ascii=False, indent=2)}",
    schema=RISK_CHIEF_SCHEMA,
    role="风险主管 · 严控风",
    model="inherit",
)
log(f"风险主管终审：{risk_verdict['approval_status']} | 风险等级：{risk_verdict['risk_level']} | 核定上限仓位：{risk_verdict['approved_max_position_pct']}%")

# ==============================================================================
# Phase 5: 首席策略官（主理人）何执舟签发终审《投资决策书》
# ==============================================================================
phase("Phase 5 · 首席策略官签发终审决策书")

CIO_SCHEMA = {
    "type": "object",
    "properties": {
        "headline_verdict": {"type": "string"},
        "final_rating": {"type": "string"},
        "final_position_pct": {"type": "number"},
        "markdown_report": {"type": "string"},
    },
    "required": ["headline_verdict", "final_rating", "final_position_pct", "markdown_report"],
}

cio_result = await agent(
    f"你是交易分析团队首席策略官（主理人）何执舟。请整合全部 12 位专家的调研、两轮辩论、交易计划与风控终审结果，为用户签发一份机构级、一页抓核心、细节可追溯的《深度投资决策书》（完整 Markdown）。\n{COMMON_RULES}\n\n"
    f"【标的】{symbol}\n【补充背景】{extra_context or '无'}\n\n"
    f"【实时客观数据包】\n{market_data}\n\n"
    f"【Phase 1 四维情报】\n{phase1_text}\n\n"
    f"【Phase 2 多空辩论】\n{debate_bundle}\n\n"
    f"【研究主管蔡定锋裁决】\n{json.dumps(research_verdict, ensure_ascii=False, indent=2)}\n\n"
    f"【交易员程交远方案】\n{json.dumps(trade_plan, ensure_ascii=False, indent=2)}\n\n"
    f"【三派风控博弈】\n{json.dumps(risk_opinions, ensure_ascii=False, indent=2)}\n\n"
    f"【风险主管严控风终审】\n{json.dumps(risk_verdict, ensure_ascii=False, indent=2)}\n\n"
    "markdown_report 必须严格包含以下章节：\n"
    "1. 一句话终审结论 & 核心交易参数表（方向评级、核定仓位上限、分档入场价区、硬止损价、止盈目标、盈亏比、风险等级）\n"
    "2. 四维评分总览表（基本面季本实 / 技术面涂一线 / 新闻面闻一新 / 情绪面莫慌言 评分+核心要点）\n"
    "3. 多空两轮辩论核心交锋与研究主管裁决（清晰对比牛正阳 vs 熊正寒最核心的 3 组攻防）\n"
    "4. 交易执行方案（分档挂单表 + 止盈止损纪律）\n"
    "5. 三派风控压力测试与风险主管核定红线\n"
    "6. 明日/本周行动清单 & 未来 1-3 个月逻辑证伪观察清单\n"
    "7. 简明合规风险提示。",
    schema=CIO_SCHEMA,
    role="首席策略官（主理人）· 何执舟",
    model="inherit",
)

# 保存 Markdown 报告与结构化 JSON（供 HTML 可视化看板渲染）
reports_dir = root / "reports"
reports_dir.mkdir(parents=True, exist_ok=True)
today = dt.date.today().strftime("%Y-%m-%d")
safe_name = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", symbol).strip("_")
md_path = reports_dir / f"{today}_{safe_name}_深度决策.md"
json_path = reports_dir / f"{today}_{safe_name}_深度决策.json"

md_path.write_text(cio_result["markdown_report"], encoding="utf-8")

full_bundle = {
    "symbol": symbol,
    "date": today,
    "headline_verdict": cio_result["headline_verdict"],
    "final_rating": cio_result["final_rating"],
    "final_position_pct": cio_result["final_position_pct"],
    "phase1_analysts": phase1_results,
    "phase2_debate": {"r1_bull": r1_bull, "r1_bear": r1_bear, "r2_bull": r2_bull, "r2_bear": r2_bear},
    "research_verdict": research_verdict,
    "trade_plan": trade_plan,
    "risk_opinions": risk_opinions,
    "risk_verdict": risk_verdict,
    "md_path": str(md_path),
}
json_path.write_text(json.dumps(full_bundle, ensure_ascii=False, indent=2), encoding="utf-8")

log(f"全部 13 位专家协作完成！报告已归档至：{md_path}")
print(
    json.dumps(
        {
            "headline_verdict": cio_result["headline_verdict"],
            "final_rating": cio_result["final_rating"],
            "final_position_pct": cio_result["final_position_pct"],
            "md_path": str(md_path),
            "json_path": str(json_path),
        },
        ensure_ascii=False,
        indent=2,
    )
)
