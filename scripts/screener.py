#!/usr/bin/env python3
"""
跨市场多策略量化初筛器（A股 / 港股 / 美股 / 股债金ETF轮动）
用于从全市场快速筛选候选池 Top N，再交由 13 人专家团队进行深度辩论与排位决策。

用法示例:
  .venv/bin/python scripts/screener.py --market A --strategy momentum --top 10
  .venv/bin/python scripts/screener.py --market A --strategy value_dividend --top 10
  .venv/bin/python scripts/screener.py --market A --strategy oversold --top 10
  .venv/bin/python scripts/screener.py --market HK --strategy momentum --top 10
  .venv/bin/python scripts/screener.py --market US --strategy momentum --top 10
  .venv/bin/python scripts/screener.py --market ETF --strategy asset_rotation --top 12
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import warnings
from typing import Any

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")


# 常用美股核心高流动性观察池（科技AI / 半导体 / 医疗 / 消费 / 金融 / 中概）
US_CORE_UNIVERSE = [
    "NVDA", "MSFT", "AAPL", "GOOGL", "AMZN", "META", "TSLA", "AVGO", "TSM", "AMD",
    "PLTR", "NFLX", "ORCL", "CRM", "ASML", "MU", "LLY", "UNH", "JPM", "BRK-B",
    "V", "COST", "WMT", "XOM", "CAT", "GE", "PDD", "BABA", "FUTU", "COIN",
]

# 常用港股通核心高流动性观察池
HK_CORE_UNIVERSE = [
    ("00700", "腾讯控股"), ("03690", "美团-W"), ("09988", "阿里巴巴-W"), ("01810", "小米集团-W"),
    ("09618", "京东集团-SW"), ("01024", "快手-W"), ("09999", "网易-S"), ("09888", "百度集团-SW"),
    ("00981", "中芯国际"), ("01211", "比亚迪股份"), ("02015", "理想汽车-W"), ("09868", "小鹏汽车-W"),
    ("00883", "中国海洋石油"), ("00941", "中国移动"), ("01088", "中国神华"), ("00939", "建设银行"),
    ("03968", "招商银行"), ("02318", "中国平安"), ("09992", "泡泡玛特"), ("02020", "安踏体育"),
    ("06160", "百济神州"), ("02269", "药明生物"), ("02899", "紫金矿业"), ("00388", "香港交易所"),
]

# 股债金跨市场 ETF 资产轮动池（支持人民币场内 ETF + 全球美元 ETF 双视角）
ETF_ROTATION_CN = [
    ("510300", "沪深300ETF", "A股核心"),
    ("510500", "中证500ETF", "A股中盘"),
    ("588000", "科创50ETF", "A股硬科技"),
    ("159915", "创业板ETF", "A股成长"),
    ("510880", "红利ETF", "A股高股息"),
    ("513180", "恒生科技ETF", "港股科技"),
    ("513100", "纳指ETF", "美股科技"),
    ("513500", "标普500ETF", "美股大盘"),
    ("518880", "黄金ETF", "避险贵金属"),
    ("511010", "国债ETF", "利率债防守"),
    ("512480", "半导体ETF", "科技进攻"),
    ("515030", "新能源车ETF", "周期成长"),
]

ETF_ROTATION_GLOBAL = [
    ("SPY", "标普500", "美股核心"),
    ("QQQ", "纳指100", "美股科技"),
    ("IWM", "罗素2000", "美股小盘"),
    ("KWEB", "中概互联", "中国科技"),
    ("ASHR", "沪深300(US)", "A股核心"),
    ("EWH", "香港ETF", "港股"),
    ("EWJ", "日本ETF", "亚太"),
    ("TLT", "20年美债", "长久期国债"),
    ("SHY", "1-3年美债", "短债现金"),
    ("GLD", "黄金ETF", "贵金属"),
    ("USO", "原油ETF", "能源商品"),
    ("IBIT", "比特币ETF", "高弹性另类"),
]


# A股核心高流动性各赛道代表观察池（当全市场东财快照限流时自动无缝回退）
A_CORE_UNIVERSE = [
    ("600519", "贵州茅台"), ("300750", "宁德时代"), ("002594", "比亚迪"), ("601318", "中国平安"),
    ("600036", "招商银行"), ("600900", "长江电力"), ("601088", "中国神华"), ("600941", "中国移动"),
    ("601899", "紫金矿业"), ("688981", "中芯国际"), ("688256", "寒武纪"), ("300308", "中际旭创"),
    ("002371", "北方华创"), ("300760", "迈瑞医疗"), ("600276", "恒瑞医药"), ("000333", "美的集团"),
    ("002475", "立讯精密"), ("601138", "工业富联"), ("000858", "五粮液"), ("600309", "万华化学"),
    ("300059", "东方财富"), ("600030", "中信证券"), ("601919", "中远海控"), ("600887", "伊利股份"),
]


def screen_a_share(strategy: str, top: int, min_cap_yi: float = 100.0) -> list[dict[str, Any]]:
    import akshare as ak

    try:
        df = ak.stock_zh_a_spot_em()
    except Exception:
        # 东财全市场快照限流时，无缝切换至腾讯/yfinance A股核心高流动性观察池
        universe = [
            (f"{c}.SS" if c.startswith("6") else f"{c}.SZ", c, n)
            for c, n in A_CORE_UNIVERSE
        ]
        return screen_yf_universe(universe, strategy, top)
    # 清洗数值列
    num_cols = ["最新价", "涨跌幅", "换手率", "市盈率-动态", "市净率", "总市值", "成交额", "60日涨跌幅", "年初至今涨跌幅", "量比"]
    for c in num_cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")

    # 基础过滤：剔除 ST、退市、停牌、极小市值
    df = df[~df["名称"].astype(str).str.contains("ST|退", na=False)]
    df = df[df["最新价"].notna() & (df["最新价"] > 2)]
    df = df[df["总市值"] >= min_cap_yi * 1e8]
    df = df[df["成交额"] >= 1e8]  # 日成交额 >= 1亿，保证流动性

    if strategy == "momentum":
        # 积极进取：中期强势动量 + 活跃量能 + 拒绝极端泡沫 PE
        cand = df[
            (df["60日涨跌幅"] > 10)
            & (df["60日涨跌幅"] < 120)
            & (df["涨跌幅"] > -3)
            & (df["涨跌幅"] < 9.5)
            & (df["换手率"] >= 1.5)
            & (df["换手率"] <= 18)
            & (df["市盈率-动态"] > 0)
            & (df["市盈率-动态"] < 80)
        ].copy()
        cand["综合得分"] = (
            cand["60日涨跌幅"].rank(pct=True) * 45
            + cand["量比"].fillna(1).rank(pct=True) * 25
            + cand["成交额"].rank(pct=True) * 20
            + (1 - cand["市盈率-动态"].rank(pct=True)) * 10
        )
        cand = cand.sort_values("综合得分", ascending=False).head(top)
    elif strategy == "value_dividend":
        # 低估值大中盘压舱石
        cand = df[
            (df["总市值"] >= max(min_cap_yi, 200) * 1e8)
            & (df["市盈率-动态"] > 4)
            & (df["市盈率-动态"] < 18)
            & (df["市净率"] > 0.4)
            & (df["市净率"] < 2.5)
            & (df["60日涨跌幅"] > -15)
        ].copy()
        cand["综合得分"] = (
            (1 - cand["市盈率-动态"].rank(pct=True)) * 45
            + (1 - cand["市净率"].rank(pct=True)) * 35
            + cand["总市值"].rank(pct=True) * 20
        )
        cand = cand.sort_values("综合得分", ascending=False).head(top)
    elif strategy == "oversold":
        # 优质中大盘阶段超跌（左侧博弈候选）
        cand = df[
            (df["总市值"] >= max(min_cap_yi, 150) * 1e8)
            & (df["60日涨跌幅"] < -12)
            & (df["60日涨跌幅"] > -45)
            & (df["市盈率-动态"] > 0)
            & (df["市盈率-动态"] < 35)
            & (df["涨跌幅"] > -5)
        ].copy()
        cand["综合得分"] = (
            (-cand["60日涨跌幅"]).rank(pct=True) * 40
            + (1 - cand["市盈率-动态"].rank(pct=True)) * 35
            + cand["成交额"].rank(pct=True) * 25
        )
        cand = cand.sort_values("综合得分", ascending=False).head(top)
    else:
        raise ValueError(f"A股不支持的策略: {strategy}")

    rows = []
    for _, r in cand.iterrows():
        rows.append(
            {
                "代码": str(r["代码"]).zfill(6),
                "名称": str(r["名称"]),
                "最新价": round(float(r["最新价"]), 2),
                "当日(%)": round(float(r["涨跌幅"]), 2) if pd.notna(r["涨跌幅"]) else None,
                "60日(%)": round(float(r["60日涨跌幅"]), 2) if pd.notna(r["60日涨跌幅"]) else None,
                "总市值(亿)": round(float(r["总市值"]) / 1e8, 1),
                "成交额(亿)": round(float(r["成交额"]) / 1e8, 2),
                "换手(%)": round(float(r["换手率"]), 2) if pd.notna(r["换手率"]) else None,
                "PE动态": round(float(r["市盈率-动态"]), 1) if pd.notna(r["市盈率-动态"]) else None,
                "PB": round(float(r["市净率"]), 2) if pd.notna(r["市净率"]) else None,
                "量化分": round(float(r["综合得分"]), 1),
            }
        )
    return rows


def screen_yf_universe(tickers: list[tuple[str, str, str]], strategy: str, top: int) -> list[dict[str, Any]]:
    """对港股/美股/全球ETF核心池计算动量、回撤、RSI、波动率及风险调整收益（夏普近似）。"""
    import yfinance as yf

    rows = []
    for yf_code, display_code, label in tickers:
        try:
            hist = yf.Ticker(yf_code).history(period="9mo", interval="1d", auto_adjust=True)
            if hist is None or len(hist) < 65:
                continue
            c = hist["Close"].dropna()
            last = float(c.iloc[-1])
            p5 = (last / float(c.iloc[-6]) - 1) * 100
            p20 = (last / float(c.iloc[-21]) - 1) * 100
            p60 = (last / float(c.iloc[-61]) - 1) * 100
            ma20 = float(c.tail(20).mean())
            ma60 = float(c.tail(60).mean())
            vol20 = float(c.pct_change().tail(20).std() * math.sqrt(252) * 100)
            # RSI14
            delta = c.diff()
            gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
            loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
            rsi14 = float(100 - 100 / (1 + (gain.iloc[-1] / (loss.iloc[-1] or 1e-9))))
            # 动量-波动率风险平价得分
            mom_score = (p20 * 0.45 + p60 * 0.55) / max(vol20, 8.0) * 10

            rows.append(
                {
                    "代码": display_code,
                    "名称": label,
                    "最新价": round(last, 2),
                    "5日(%)": round(p5, 2),
                    "20日(%)": round(p20, 2),
                    "60日(%)": round(p60, 2),
                    "RSI14": round(rsi14, 1),
                    "20日波动(%)": round(vol20, 1),
                    "均线状态": "多头(价>MA20>MA60)" if (last > ma20 > ma60) else ("站上MA20" if last > ma20 else "偏弱(<MA20)"),
                    "风控动量分": round(mom_score, 2),
                }
            )
        except Exception:
            continue

    if not rows:
        return []

    df = pd.DataFrame(rows)
    if strategy == "oversold":
        df = df.sort_values("RSI14", ascending=True)
    elif strategy == "value_dividend":
        df = df.sort_values(["20日波动(%)", "风控动量分"], ascending=[True, False])
    else:
        # momentum / asset_rotation 均按风险调整后动量排序
        df = df.sort_values("风控动量分", ascending=False)

    return df.head(top).to_dict(orient="records")


def screen_cn_etf_rotation(top: int) -> list[dict[str, Any]]:
    import akshare as ak

    rows = []
    for code, name, cat in ETF_ROTATION_CN:
        try:
            prefix = "sh" if code.startswith(("5", "6")) else "sz"
            raw = ak.fund_etf_hist_sina(symbol=f"{prefix}{code}")
            if raw is None or len(raw) < 65:
                continue
            c = pd.to_numeric(raw["close"], errors="coerce").dropna().tail(120).reset_index(drop=True)
            if len(c) < 65:
                continue
            last = float(c.iloc[-1])
            p5 = (last / float(c.iloc[-6]) - 1) * 100
            p20 = (last / float(c.iloc[-21]) - 1) * 100
            p60 = (last / float(c.iloc[-61]) - 1) * 100
            ma20 = float(c.tail(20).mean())
            vol20 = float(c.pct_change().tail(20).std() * math.sqrt(252) * 100)
            score = (p20 * 0.5 + p60 * 0.5) / max(vol20, 5.0) * 10
            rows.append(
                {
                    "代码": code,
                    "名称": name,
                    "资产大类": cat,
                    "最新价": round(last, 3),
                    "5日(%)": round(p5, 2),
                    "20日(%)": round(p20, 2),
                    "60日(%)": round(p60, 2),
                    "20日波动(%)": round(vol20, 1),
                    "20日线": "线上强势" if last > ma20 else "线下防守",
                    "轮动得分": round(score, 2),
                }
            )
        except Exception:
            continue
    if not rows:
        return []
    df = pd.DataFrame(rows).sort_values("轮动得分", ascending=False)
    # 计算波动率倒数建议参考权重（仅对 20 日线上标的分配进攻仓位）
    active = df[df["20日线"] == "线上强势"].head(5)
    if not active.empty:
        inv_vol = 1.0 / active["20日波动(%)"].clip(lower=4.0)
        weights = (inv_vol / inv_vol.sum() * 100).round(1)
        weight_map = dict(zip(active["代码"], weights))
    else:
        weight_map = {}
    df["风险平价参考权重(%)"] = df["代码"].map(lambda x: weight_map.get(x, 0.0))
    return df.head(top).to_dict(orient="records")


def main() -> None:
    parser = argparse.ArgumentParser(description="跨市场多策略量化初筛引擎")
    parser.add_argument("--market", choices=["A", "HK", "US", "ETF", "ETF_GLOBAL"], default="A")
    parser.add_argument(
        "--strategy",
        choices=["momentum", "value_dividend", "oversold", "asset_rotation"],
        default="momentum",
    )
    parser.add_argument("--top", type=int, default=10)
    parser.add_argument("--min-cap", type=float, default=100.0, help="A股最小总市值（亿元）")
    parser.add_argument("--format", choices=["md", "json"], default="md")
    args = parser.parse_args()

    if args.market == "A":
        rows = screen_a_share(args.strategy, args.top, args.min_cap)
    elif args.market == "HK":
        universe = [(f"{int(c):04d}.HK", c, n) for c, n in HK_CORE_UNIVERSE]
        rows = screen_yf_universe(universe, args.strategy, args.top)
    elif args.market == "US":
        universe = [(t, t, t) for t in US_CORE_UNIVERSE]
        rows = screen_yf_universe(universe, args.strategy, args.top)
    elif args.market == "ETF":
        rows = screen_cn_etf_rotation(args.top)
    else:
        universe = [(t, t, f"{n}({c})") for t, n, c in ETF_ROTATION_GLOBAL]
        rows = screen_yf_universe(universe, args.strategy, args.top)

    payload = {
        "market": args.market,
        "strategy": args.strategy,
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(rows),
        "candidates": rows,
    }

    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"# 量化初筛候选池 | 市场: {args.market} | 策略: {args.strategy}")
        print(f"- 生成时间：{payload['generated_at']} | 入选数量：{len(rows)}\n")
        if rows:
            print(pd.DataFrame(rows).to_markdown(index=False))
        else:
            print("未筛选出符合条件的标的，请放宽过滤参数或检查网络。")


if __name__ == "__main__":
    main()
