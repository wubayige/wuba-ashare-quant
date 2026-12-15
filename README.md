# 雾吧组合 · A股四维量化交易系统（Wuba A-Share Quant）

[![Live Dashboard](https://img.shields.io/badge/Live_Demo-GitHub_Pages-C96442?style=flat-square)](https://wubayige.github.io/wuba-daily/)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)

一套面向 **中国 A 股市场** 的开源四维量化选股、回测验证、策略自进化与可视化交易辅助系统，同时集成 **13 人多智能体投研分析团队（`trading-team`）** 工作流。

> 🌐 **每日在线看盘 Demo（脱敏公开版）**：https://wubayige.github.io/wuba-daily/

---

## 一、 核心能力与系统架构

### 1. 四大核心量化策略（44 项量价/资金/筹码/风口因子）
| 策略模块 | 持仓周期 | 底层逻辑与核心量化因子 |
| :--- | :--- | :--- |
| **超短策略 (`ultrashort`)** | 1~5 交易日 | 超级资金、大户资金、散户资金流出承接、融资资金、筹码结构、资金造势、资金金叉、日周周期共振、量王叠现、基本面星级 |
| **底部潜伏 (`bottom`)** | 10~30 交易日 | 深跌VIP、趋势顶底、极区堆量阿尔法、资金潜龙、海底寻龙、冰谷火焰、锅底右侧、冲量变速、筹码集中度、基本面星级 |
| **顺势中继 (`relay`)** | 5~20 交易日 | 资金博弈、伏击活跃、小步上扬、长波中继、龙腾四海、大单比率、筹码结构、基本面星级、按步就班、黄金回踩、周线上摆 |
| **强势突破 (`breakout`)** | 3~15 交易日 | 超级资金、资金金叉、资金造势、同花顺强风口、三步擒龙、阶段新高、形态走强、强势再起、大阳起势、大单推升、强龙起势、量王叠现、蹦极新生 |

### 2. 三层实战闭环升级
1. **大盘牛熊温度开关（沪深300 + 中证1000 双指数择时）**
   - 自动将市场温度（0~100 分）划分为四档：`积极进攻 (BULLISH)`、`结构震荡 (NEUTRAL)`、`偏弱防守 (WEAK)`、`冰点抄底 (ICE_BOTTOM)`。
   - 当大盘偏弱时自动关闭超短与突破新仓信号、压低建议总仓位上限；在 28 只跨行业代表股近 420 天真实规则回测（T+1 制度、扣佣金/印花税/滑点）下：
     - **超短策略**：胜率由 `47.4%` → **`52.2%`**，累计收益由 `-0.73%` → **`+3.24%`**，最大回撤由 `6.29%` 降至 **`2.25%`**
     - **强势突破**：胜率由 `52.9%` → **`70.0%`**，最大回撤由 `3.97%` 降至 **`1.21%`**
     - **顺势中继 / 底部潜伏**：最大回撤均大幅收窄（中继 `7.06% → 3.67%`，潜伏 `14.01% → 9.27%`）
2. **因子自进化引擎（`scripts/wuba_evolve.py`）**
   - 自动刷新实战台账（入场/止损/止盈/收益率）并结合历史多样本滚动胜率归因（Walk-Forward），通过贝叶斯收缩平滑更新 [wuba_weights.json](profile/wuba_weights.json)（权重区间 `[0.45, 1.75]`），自动强化高胜率因子、降权假信号因子。
3. **双版离线交互看板 + 终端信号导出**
   - **自用主页**：`雾吧每日看盘主页.html`（含大盘温度条、四策略精选、全扫描池搜索、回测净值曲线、实战台账及一键导出 **QMT/PTrade 指令 CSV** 与 **同花顺自选股 TXT**）。
   - **公开分享版**：`雾吧每日策略分享版.html`（已脱敏，适配手机端，支持通过 `scripts/publish_wuba_share.py` 仅推送单页静态 HTML 至 GitHub Pages，绝不泄露源码与私人台账）。

---

## 二、 目录结构

```text
├── scripts/
│   ├── wuba_system.py            # 统一控制台入口 (daily / analyze / backtest / evolve / track / publish)
│   ├── wuba_indicators.py        # A股高可用数据源 + 44项量化指标 + 大盘温度开关
│   ├── wuba_screener.py          # 每日选股漏斗 + 涨停/乖离过滤 + QMT/同花顺信号导出
│   ├── wuba_backtest.py          # 无未来函数 A 股历史回测引擎（含 T+1 与印花税/佣金）
│   ├── wuba_evolve.py            # 自动台账复盘与因子权重贝叶斯自进化引擎
│   ├── render_wuba_dashboard.py  # 离线交互式 HTML 看板生成器（私人版 / 公开分享版）
│   ├── publish_wuba_share.py     # 脱敏分享页 GitHub Pages 纯静态发布脚本
│   ├── market_data.py            # 跨市场行情数据底座
│   └── screener.py               # 跨市场量化初筛器
├── .agents/skills/trading-team/  # 13 人多智能体投研专家团队工作流定义与人设
├── profile/
│   ├── wuba_weights.json         # 动态进化权重表
│   ├── investor_profile.example.md
│   └── wuba_watchlist.example.txt
├── portfolio/
│   └── decision_tracker.example.csv
├── pyproject.toml
└── uv.lock
```

---

## 三、 快速开始

### 1. 安装依赖（推荐使用 `uv`）
```bash
uv sync
```
或使用常规 `pip`（Python >= 3.12）：
```bash
python -m venv .venv && source .venv/bin/activate
pip install akshare numpy pandas requests tabulate yfinance pyarrow
```

### 2. 初始化个人配置（可选）
```bash
cp profile/investor_profile.example.md profile/investor_profile.md
cp profile/wuba_watchlist.example.txt profile/wuba_watchlist.txt
cp portfolio/decision_tracker.example.csv portfolio/decision_tracker.csv
```

### 3. 常用运行命令
```bash
# 1) 每日一键选股 + 回测 + 生成看盘主页与信号 CSV/TXT
.venv/bin/python scripts/wuba_system.py daily --record-top

# 2) 单只 A 股四策略全指标体检与历史回测
.venv/bin/python scripts/wuba_system.py analyze 600519

# 3) 运行四策略历史回测对比（对比开启/关闭大盘温度开关）
.venv/bin/python scripts/wuba_system.py backtest
.venv/bin/python scripts/wuba_system.py backtest --no-regime

# 4) 运行自动台账复盘与因子权重自进化
.venv/bin/python scripts/wuba_system.py evolve
```

---

## 四、 免责声明

本项目所有策略指标、选股脚本、回测数据及可视化看板均基于公开市场行情数据自动生成，仅用于量化交易技术研究与编程学习交流，**不构成任何具体证券买卖建议或实盘收益承诺**。股市有风险，决策须谨慎。
