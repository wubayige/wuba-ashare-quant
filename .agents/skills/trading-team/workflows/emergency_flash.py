"""
突发事件 / 盘前盘中应急决策极速工作流 (run_workflow)
适用场景：财报跳水/超预期暴涨、黑天鹅政策突袭、开盘前30分钟应急制定分3档左侧/右侧应对方案。

Args:
  symbol: 标的简称或代码，例如 "美团(03690)"
  event_desc: 突发事件描述（如财报业绩不及预期、盘前大跌8%等）
  data_file: 实时数据包路径，默认 "reports/.latest_data.md"
  holding_info: 可选，用户当前是否持仓及成本
"""

import datetime as dt
import json
import re
from pathlib import Path

root = Path(WORKSPACES[0]) if WORKSPACES else Path.cwd()
symbol = args.get("symbol", "未命名标的")
event_desc = args.get("event_desc", "盘前突发大幅异动")
holding_info = args.get("holding_info", "未提供持仓（请同时覆盖空仓抄底与持仓应对两套分支）")
data_file = root / args.get("data_file", "reports/.latest_data.md")
market_data = data_file.read_text(encoding="utf-8") if data_file.exists() else "未找到实时数据包。"
profile_path = root / "profile" / "investor_profile.md"
investor_profile = profile_path.read_text(encoding="utf-8") if profile_path.exists() else "风险偏好：积极进取型"

COMMON_RULES = (
    "【极速应急铁律】时间紧迫，严禁废话！全部使用简体中文，严禁编造数据，"
    "一切落到‘利空/利好是否伤及长期逻辑 + 精确挂单/止损价位 + 分档比例’。"
)

# Stage 1: 三线极速侦察（基本面定性 + 技术面极端支撑 + 情绪踩踏程度）
phase("Stage 1 · 突发事件三线极速侦察")
log(f"应急响应启动：{symbol} | 事件：{event_desc}")

FLASH_SCHEMA = {
    "type": "object",
    "properties": {
        "role": {"type": "string"},
        "severity_or_nature": {"type": "string"},
        "key_findings": {"type": "array", "items": {"type": "string"}},
        "actionable_anchor": {"type": "string"},
    },
    "required": ["role", "severity_or_nature", "key_findings", "actionable_anchor"],
}

scouts = [
    (
        "基本面与事件定性 · 季本实 & 闻一新",
        "快速定性本次突发事件：属于【一次性业绩扰动/短期情绪错杀】还是【核心护城河或盈利中枢永久性破坏】？给出基本面底线估值锚。",
    ),
    (
        "技术面极限位 · 涂一线",
        "基于实时数据包中的均线、布林下轨、20/60日支撑、52周低点与ATR(14)，给出盘中恐慌杀跌的三档关键技术支撑位（S1/S2/S3）及上方强阻力位。",
    ),
    (
        "情绪踩踏监测 · 莫慌言",
        "评估当前市场恐慌程度：属于【第一波多杀多刚开始（切忌急接飞刀）】还是【极端恐慌出清带血筹码区】？预判开盘首30分钟资金博弈节奏。",
    ),
]

stage1 = await parallel(
    scouts,
    lambda s: agent(
        f"{s[1]}\n{COMMON_RULES}\n\n【标的】{symbol}\n【突发事件】{event_desc}\n【实时数据】\n{market_data}",
        schema=FLASH_SCHEMA,
        role=s[0],
        model="flash",
    ),
)

# Stage 2: 多空闪电交锋（1轮极速互搏）
phase("Stage 2 · 多空闪电交锋")
QUICK_DEBATE_SCHEMA = {
    "type": "object",
    "properties": {
        "side": {"type": "string"},
        "core_call": {"type": "string"},
        "top_3_reasons": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["side", "core_call", "top_3_reasons"],
}

stage1_txt = json.dumps(stage1, ensure_ascii=False, indent=2)
bull_flash, bear_flash = await parallel(
    [
        ("多头 · 牛正阳", "论证本次大跌/异动为何是黄金坑或错杀机会，以及左侧敢出手的底气。"),
        ("空头 · 熊正寒", "论证为何这是下跌中继/飞刀陷阱，严厉警告过早抄底的风险。"),
    ],
    lambda item: agent(
        f"你是{item[0]}。{item[1]}\n{COMMON_RULES}\n\n【突发事件】{event_desc}\n【三线快评】\n{stage1_txt}",
        schema=QUICK_DEBATE_SCHEMA,
        role=item[0],
        model="flash",
    ),
)

# Stage 3: 交易员程交远 + 风险主管严控风 + 首席策略官何执舟 联合签发《应急操作卡》
phase("Stage 3 · 联席签发分3档应急决策卡")

EMERGENCY_CARD_SCHEMA = {
    "type": "object",
    "properties": {
        "event_verdict": {"type": "string"},
        "recommended_action": {"type": "string"},
        "max_position_pct": {"type": "number"},
        "markdown_report": {"type": "string"},
    },
    "required": ["event_verdict", "recommended_action", "max_position_pct", "markdown_report"],
}

final_card = await agent(
    f"你代表【首席策略官何执舟 × 交易员程交远 × 风险主管严控风】联席应急指挥部，为【{symbol}】签发盘前/盘中《突发应急决策卡》（Markdown）。\n{COMMON_RULES}\n\n"
    f"【个人投资画像】\n{investor_profile}\n\n"
    f"【突发事件】{event_desc}\n【持仓情况】{holding_info}\n\n"
    f"【实时数据】\n{market_data}\n\n"
    f"【三线侦察】\n{stage1_txt}\n\n"
    f"【多空交锋】\n多头：{json.dumps(bull_flash, ensure_ascii=False)}\n空头：{json.dumps(bear_flash, ensure_ascii=False)}\n\n"
    "markdown_report 必须包含：\n"
    "1. 一句话应急定性（错杀黄金坑 / 下跌中继观望 / 逻辑破坏止损）与核定总仓位上限\n"
    "2. 开盘首 30 分钟观察信号（什么量价信号代表可以动手，什么信号代表绝对别接飞刀）\n"
    "3. 分 3 档左侧/右侧精确挂单表（档位、价格区间、资金比例、触发条件）\n"
    "4. 已持仓者的应急处理分支（割肉止损位 / 逢反弹减仓位 / 躺平不动条件）\n"
    "5. 硬性风控熔断线 & 合规风险提示。",
    schema=EMERGENCY_CARD_SCHEMA,
    role="应急联席指挥部 · 何执舟/程交远/严控风",
    model="inherit",
)

reports_dir = root / "reports"
reports_dir.mkdir(parents=True, exist_ok=True)
today = dt.date.today().strftime("%Y-%m-%d")
safe_name = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", symbol).strip("_")
md_path = reports_dir / f"{today}_{safe_name}_突发应急决策.md"
md_path.write_text(final_card["markdown_report"], encoding="utf-8")

log(f"突发应急决策卡已签发：{md_path}")
print(
    json.dumps(
        {
            "event_verdict": final_card["event_verdict"],
            "recommended_action": final_card["recommended_action"],
            "max_position_pct": final_card["max_position_pct"],
            "md_path": str(md_path),
        },
        ensure_ascii=False,
        indent=2,
    )
)
