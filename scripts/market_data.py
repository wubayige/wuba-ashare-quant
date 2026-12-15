#!/usr/bin/env python3
"""
跨市场金融数据采集与技术指标引擎 (A股 / 港股 / 美股 / ETF / 大类资产)
为 13 人交易分析团队提供统一、客观、实时的数据底座。

用法示例:
  .venv/bin/python scripts/market_data.py 600519
  .venv/bin/python scripts/market_data.py 贵州茅台
  .venv/bin/python scripts/market_data.py 03690 --market HK
  .venv/bin/python scripts/market_data.py NVDA --market US
  .venv/bin/python scripts/market_data.py 510300 --market ETF
  .venv/bin/python scripts/market_data.py --macro
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import warnings
from typing import Any

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")


def safe_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    s = str(val).strip().replace(",", "").replace("%", "")
    if s in ("", "-", "--", "None", "nan", "NaN", "N/A"):
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def fmt_num(val: float | None, digits: int = 2, suffix: str = "") -> str:
    if val is None:
        return "N/A"
    return f"{val:.{digits}f}{suffix}"


def fmt_big_num(val: float | None) -> str:
    if val is None:
        return "N/A"
    abs_v = abs(val)
    if abs_v >= 1e12:
        return f"{val / 1e12:.2f}万亿"
    if abs_v >= 1e8:
        return f"{val / 1e8:.2f}亿"
    if abs_v >= 1e4:
        return f"{val / 1e4:.2f}万"
    return f"{val:.2f}"


def detect_market(symbol: str, market_hint: str | None = None) -> tuple[str, str]:
    """识别标的市场并标准化代码。返回 (market, normalized_symbol)。"""
    raw = symbol.strip()
    if market_hint:
        m = market_hint.upper()
        if m == "HK":
            code = raw.upper().replace(".HK", "").zfill(5)
            return "HK", code
        if m in ("A", "CN", "ASHARE"):
            return "A", raw
        if m == "ETF":
            return "ETF", raw
        if m == "US":
            return "US", raw.upper()

    upper = raw.upper()
    if upper.endswith(".HK"):
        return "HK", upper.replace(".HK", "").zfill(5)
    if upper.endswith((".SH", ".SZ", ".BJ")):
        code = upper.split(".")[0]
        if code.startswith(("51", "56", "58", "15", "16")):
            return "ETF", code
        return "A", code
    if re.fullmatch(r"\d{6}", raw):
        if raw.startswith(("51", "56", "58", "15", "16")):
            return "ETF", raw
        return "A", raw
    if re.fullmatch(r"\d{4,5}", raw):
        return "HK", raw.zfill(5)
    if re.fullmatch(r"[\^A-Za-z][A-Za-z0-9\.\-\=]{0,11}", raw):
        return "US", upper
    # 默认当中文名称去 A股/港股 搜索
    return "CN_NAME", raw


def resolve_chinese_name(name: str) -> tuple[str, str, str]:
    """将中文股票/ETF 名称解析为 (market, code, matched_name)。"""
    import akshare as ak

    # 1. 先尝试 A 股代码名称表
    try:
        df = ak.stock_info_a_code_name()
        exact = df[df["name"] == name]
        if not exact.empty:
            row = exact.iloc[0]
            return "A", str(row["code"]).zfill(6), str(row["name"])
        partial = df[df["name"].str.contains(name, na=False)]
        if not partial.empty:
            row = partial.iloc[0]
            return "A", str(row["code"]).zfill(6), str(row["name"])
    except Exception:
        pass

    # 2. 尝试场内 ETF 列表
    try:
        df_etf = ak.fund_etf_spot_em()
        exact = df_etf[df_etf["名称"] == name]
        if not exact.empty:
            row = exact.iloc[0]
            return "ETF", str(row["代码"]).zfill(6), str(row["名称"])
        partial = df_etf[df_etf["名称"].str.contains(name, na=False)]
        if not partial.empty:
            row = partial.iloc[0]
            return "ETF", str(row["代码"]).zfill(6), str(row["名称"])
    except Exception:
        pass

    # 3. 尝试常见港股名映射 + 港股列表
    hk_common = {
        "腾讯": ("00700", "腾讯控股"),
        "腾讯控股": ("00700", "腾讯控股"),
        "美团": ("03690", "美团-W"),
        "阿里巴巴": ("09988", "阿里巴巴-W"),
        "阿里": ("09988", "阿里巴巴-W"),
        "小米": ("01810", "小米集团-W"),
        "小米集团": ("01810", "小米集团-W"),
        "京东": ("09618", "京东集团-SW"),
        "快手": ("01024", "快手-W"),
        "网易": ("09999", "网易-S"),
        "百度": ("09888", "百度集团-SW"),
        "中芯国际": ("00981", "中芯国际"),
        "比亚迪股份": ("01211", "比亚迪股份"),
        "泡泡玛特": ("09992", "泡泡玛特"),
        "理想汽车": ("02015", "理想汽车-W"),
        "小鹏汽车": ("09868", "小鹏汽车-W"),
        "蔚来": ("09866", "蔚来-SW"),
        "中国海洋石油": ("00883", "中国海洋石油"),
        "中海油": ("00883", "中国海洋石油"),
        "中国移动": ("00941", "中国移动"),
    }
    if name in hk_common:
        code, matched = hk_common[name]
        return "HK", code, matched

    try:
        df_hk = ak.stock_hk_spot_em()
        partial = df_hk[df_hk["名称"].str.contains(name, na=False)]
        if not partial.empty:
            row = partial.iloc[0]
            return "HK", str(row["代码"]).zfill(5), str(row["名称"])
    except Exception:
        pass

    raise ValueError(f"无法将名称 '{name}' 解析为 A股/港股/ETF 代码，请直接传入标准代码（如 600519 / 03690 / NVDA）。")


def compute_technicals(df: pd.DataFrame) -> dict[str, Any]:
    """根据标准 OHLCV DataFrame (列: date, open, high, low, close, volume) 计算全套技术指标。"""
    if df is None or df.empty or len(df) < 10:
        return {"error": "历史K线数据不足，无法计算完整技术指标"}

    d = df.copy().sort_values("date").reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.dropna(subset=["close"]).reset_index(drop=True)

    close = d["close"]
    high = d["high"]
    low = d["low"]
    vol = d["volume"]

    # 均线
    for w in (5, 10, 20, 60, 120):
        d[f"ma{w}"] = close.rolling(w).mean()

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    d["dif"] = ema12 - ema26
    d["dea"] = d["dif"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = (d["dif"] - d["dea"]) * 2

    # RSI (6, 14)
    delta = close.diff()
    for w in (6, 14):
        gain = delta.clip(lower=0).ewm(alpha=1 / w, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / w, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        d[f"rsi{w}"] = 100 - (100 / (1 + rs))

    # KDJ (9, 3, 3)
    low9 = low.rolling(9).min()
    high9 = high.rolling(9).max()
    rsv = (close - low9) / (high9 - low9).replace(0, np.nan) * 100
    k = rsv.ewm(com=2, adjust=False).mean()
    dj = k.ewm(com=2, adjust=False).mean()
    j = 3 * k - 2 * dj
    d["k"], d["d_kdj"], d["j"] = k, dj, j

    # BOLL (20, 2)
    mb = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    d["boll_upper"] = mb + 2 * std20
    d["boll_mid"] = mb
    d["boll_lower"] = mb - 2 * std20

    # ATR (14) - 极其关键，用于科学制定止损与分档步长
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    d["atr14"] = tr.rolling(14).mean()

    # 年化波动率 (20日)
    ret = close.pct_change()
    vol_20d_ann = float(ret.tail(20).std() * math.sqrt(252) * 100) if len(ret) >= 20 else None

    last = d.iloc[-1]
    prev = d.iloc[-2] if len(d) >= 2 else last
    last_close = safe_float(last["close"])

    # 涨跌幅统计
    def pct_since(n: int) -> float | None:
        if len(d) <= n:
            return None
        base = safe_float(d.iloc[-1 - n]["close"])
        if base and last_close:
            return (last_close / base - 1) * 100
        return None

    # 52 周 / 250 日区间分位
    win_250 = d.tail(min(len(d), 250))
    high_52w = safe_float(win_250["high"].max())
    low_52w = safe_float(win_250["low"].min())
    pos_52w = None
    if high_52w and low_52w and high_52w > low_52w and last_close is not None:
        pos_52w = (last_close - low_52w) / (high_52w - low_52w) * 100

    # 支撑与压力估算
    win_20 = d.tail(min(len(d), 20))
    win_60 = d.tail(min(len(d), 60))
    support_20 = safe_float(win_20["low"].min())
    resist_20 = safe_float(win_20["high"].max())
    support_60 = safe_float(win_60["low"].min())
    resist_60 = safe_float(win_60["high"].max())

    # 均线排列判断
    ma5, ma10, ma20, ma60 = (
        safe_float(last["ma5"]),
        safe_float(last["ma10"]),
        safe_float(last["ma20"]),
        safe_float(last["ma60"]),
    )
    ma_trend = "震荡交织"
    if ma5 and ma10 and ma20:
        if ma5 > ma10 > ma20 and (ma60 is None or ma20 > ma60):
            ma_trend = "强势多头排列"
        elif ma5 < ma10 < ma20 and (ma60 is None or ma20 < ma60):
            ma_trend = "明显空头排列"
        elif last_close and last_close > ma20:
            ma_trend = "中期偏多震荡（站上20日线）"
        else:
            ma_trend = "中期偏弱震荡（位于20日线下）"

    # MACD 信号
    macd_sig = "中性"
    if safe_float(last["dif"]) is not None and safe_float(last["dea"]) is not None:
        cur_diff = last["dif"] - last["dea"]
        pre_diff = prev["dif"] - prev["dea"]
        if cur_diff > 0 and pre_diff <= 0:
            macd_sig = "刚刚金叉（看多信号）"
        elif cur_diff < 0 and pre_diff >= 0:
            macd_sig = "刚刚死叉（转弱警示）"
        elif cur_diff > 0 and last["macd_hist"] > prev["macd_hist"]:
            macd_sig = "水上/红柱扩张（多头动能增强）" if last["dif"] > 0 else "水下红柱扩张（超跌反弹动能）"
        elif cur_diff > 0:
            macd_sig = "红柱收敛（多头动能衰减）"
        elif last["macd_hist"] < prev["macd_hist"]:
            macd_sig = "绿柱扩张（空头动能增强）"
        else:
            macd_sig = "绿柱缩短（下跌动能趋缓）"

    # 量比 (当日成交量 / 过去5日均量)
    vol_ma5 = safe_float(vol.tail(6).iloc[:-1].mean()) if len(vol) >= 6 else safe_float(vol.mean())
    vol_ratio = (safe_float(last["volume"]) / vol_ma5) if (vol_ma5 and vol_ma5 > 0 and safe_float(last["volume"])) else None

    atr14 = safe_float(last["atr14"])
    atr_pct = (atr14 / last_close * 100) if (atr14 and last_close) else None

    # 最近 5 个交易日简表
    recent_5d = []
    for _, r in d.tail(5).iterrows():
        recent_5d.append(
            {
                "date": str(r["date"])[:10],
                "open": round(float(r["open"]), 3) if pd.notna(r["open"]) else None,
                "high": round(float(r["high"]), 3) if pd.notna(r["high"]) else None,
                "low": round(float(r["low"]), 3) if pd.notna(r["low"]) else None,
                "close": round(float(r["close"]), 3) if pd.notna(r["close"]) else None,
                "volume": safe_float(r["volume"]),
            }
        )

    return {
        "latest_trade_date": str(last["date"])[:10],
        "close": round(last_close, 4) if last_close is not None else None,
        "pct_1d": round(pct_since(1), 2) if pct_since(1) is not None else None,
        "pct_5d": round(pct_since(5), 2) if pct_since(5) is not None else None,
        "pct_20d": round(pct_since(20), 2) if pct_since(20) is not None else None,
        "pct_60d": round(pct_since(60), 2) if pct_since(60) is not None else None,
        "ma": {
            "MA5": round(ma5, 3) if ma5 else None,
            "MA10": round(ma10, 3) if ma10 else None,
            "MA20": round(ma20, 3) if ma20 else None,
            "MA60": round(ma60, 3) if ma60 else None,
            "MA120": round(safe_float(last["ma120"]), 3) if safe_float(last["ma120"]) else None,
            "trend_label": ma_trend,
        },
        "macd": {
            "DIF": round(safe_float(last["dif"]), 4) if safe_float(last["dif"]) is not None else None,
            "DEA": round(safe_float(last["dea"]), 4) if safe_float(last["dea"]) is not None else None,
            "HIST": round(safe_float(last["macd_hist"]), 4) if safe_float(last["macd_hist"]) is not None else None,
            "signal": macd_sig,
        },
        "rsi": {
            "RSI6": round(safe_float(last["rsi6"]), 2) if safe_float(last["rsi6"]) is not None else None,
            "RSI14": round(safe_float(last["rsi14"]), 2) if safe_float(last["rsi14"]) is not None else None,
        },
        "kdj": {
            "K": round(safe_float(last["k"]), 2) if safe_float(last["k"]) is not None else None,
            "D": round(safe_float(last["d_kdj"]), 2) if safe_float(last["d_kdj"]) is not None else None,
            "J": round(safe_float(last["j"]), 2) if safe_float(last["j"]) is not None else None,
        },
        "boll": {
            "upper": round(safe_float(last["boll_upper"]), 3) if safe_float(last["boll_upper"]) else None,
            "mid": round(safe_float(last["boll_mid"]), 3) if safe_float(last["boll_mid"]) else None,
            "lower": round(safe_float(last["boll_lower"]), 3) if safe_float(last["boll_lower"]) else None,
        },
        "volatility": {
            "ATR14": round(atr14, 3) if atr14 else None,
            "ATR14_pct": round(atr_pct, 2) if atr_pct else None,
            "annualized_vol_20d_pct": round(vol_20d_ann, 2) if vol_20d_ann else None,
            "suggested_stop_loss_2atr": round(last_close - 2 * atr14, 3) if (last_close and atr14) else None,
            "suggested_tranche_step_1atr": round(atr14, 3) if atr14 else None,
        },
        "levels": {
            "high_52w": round(high_52w, 3) if high_52w else None,
            "low_52w": round(low_52w, 3) if low_52w else None,
            "position_in_52w_pct": round(pos_52w, 1) if pos_52w is not None else None,
            "support_20d": round(support_20, 3) if support_20 else None,
            "resist_20d": round(resist_20, 3) if resist_20 else None,
            "support_60d": round(support_60, 3) if support_60 else None,
            "resist_60d": round(resist_60, 3) if resist_60 else None,
        },
        "volume_ratio_5d": round(vol_ratio, 2) if vol_ratio else None,
        "recent_5d": recent_5d,
    }


def fetch_ashare(code: str, matched_name: str | None = None) -> dict[str, Any]:
    import akshare as ak

    end_date = dt.date.today().strftime("%Y%m%d")
    start_date = (dt.date.today() - dt.timedelta(days=400)).strftime("%Y%m%d")

    result: dict[str, Any] = {
        "market": "A股",
        "symbol": code,
        "name": matched_name or code,
        "currency": "CNY",
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile": {},
        "valuation": {},
        "fundamentals": {},
        "fund_flow": {},
        "technicals": {},
        "news": [],
        "warnings": [],
    }

    prefix = "sh" if code.startswith(("6", "9")) else ("bj" if code.startswith(("8", "4")) else "sz")

    # 1. 个股名称与基础资料（先查代码表，避免强依赖易限流的东财 push2）
    if not matched_name:
        try:
            code_df = ak.stock_info_a_code_name()
            m = code_df[code_df["code"] == code]
            if not m.empty:
                result["name"] = str(m.iloc[0]["name"])
        except Exception:
            pass

    try:
        info_df = ak.stock_individual_info_em(symbol=code)
        info_map = dict(zip(info_df["item"], info_df["value"]))
        result["name"] = str(info_map.get("股票简称", result["name"]))
        result["profile"] = {
            "行业": info_map.get("行业"),
            "上市时间": str(info_map.get("上市时间", "")),
            "总股本": fmt_big_num(safe_float(info_map.get("总股本"))),
            "流通股": fmt_big_num(safe_float(info_map.get("流通股"))),
        }
        result["valuation"]["总市值"] = fmt_big_num(safe_float(info_map.get("总市值")))
        result["valuation"]["流通市值"] = fmt_big_num(safe_float(info_map.get("流通市值")))
    except Exception:
        pass

    # 2. 历史日 K 线（三层高可用：腾讯源 -> 新浪源 -> yfinance -> 东财源）
    hist_df = None
    try:
        raw = ak.stock_zh_a_hist_tx(
            symbol=f"{prefix}{code}", start_date=start_date, end_date=end_date, adjust="qfq"
        )
        if raw is not None and not raw.empty:
            hist_df = raw
            if "turnover" in hist_df.columns and safe_float(hist_df.iloc[-1]["turnover"]) is not None:
                tv = safe_float(hist_df.iloc[-1]["turnover"])
                result["valuation"]["最新换手率(%)"] = round(tv * 100, 2) if tv < 1 else round(tv, 2)
    except Exception as e:
        result["warnings"].append(f"腾讯日K回退: {e}")

    if hist_df is None or hist_df.empty:
        try:
            raw = ak.stock_zh_a_hist_sina(symbol=f"{prefix}{code}", adjust="qfq")
            if raw is not None and not raw.empty:
                hist_df = raw.tail(260)
        except Exception as e:
            result["warnings"].append(f"新浪日K回退: {e}")

    if hist_df is None or hist_df.empty:
        try:
            import yfinance as yf

            yf_suffix = ".SS" if code.startswith("6") else ".SZ"
            raw = yf.Ticker(f"{code}{yf_suffix}").history(period="18mo", interval="1d", auto_adjust=True)
            if raw is not None and not raw.empty:
                raw = raw.reset_index()
                date_col = "Date" if "Date" in raw.columns else raw.columns[0]
                hist_df = raw.rename(
                    columns={date_col: "date", "Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}
                )
        except Exception as e:
            result["warnings"].append(f"yfinance 日K亦失败: {e}")

    if hist_df is not None and not hist_df.empty:
        result["technicals"] = compute_technicals(hist_df)

    # 3. 估值与基本面指标（yfinance 稳定源补全）
    try:
        yf_suffix = ".SS" if code.startswith("6") else ".SZ"
        import yfinance as yf

        t = yf.Ticker(f"{code}{yf_suffix}")
        info = t.info or {}
        if info:
            if not result["profile"].get("行业") and info.get("industry"):
                result["profile"]["行业"] = info.get("industry")
                result["profile"]["板块"] = info.get("sector")
            if not result["valuation"].get("总市值") and safe_float(info.get("marketCap")):
                result["valuation"]["总市值"] = fmt_big_num(safe_float(info.get("marketCap")))
            result["valuation"].update(
                {
                    "PE_TTM": round(info["trailingPE"], 2) if safe_float(info.get("trailingPE")) else None,
                    "Forward_PE": round(info["forwardPE"], 2) if safe_float(info.get("forwardPE")) else None,
                    "PB": round(info["priceToBook"], 2) if safe_float(info.get("priceToBook")) else None,
                    "股息率(%)": round(info["dividendYield"], 2) if safe_float(info.get("dividendYield")) else None,
                    "PS_TTM": round(info["priceToSalesTrailing12Months"], 2)
                    if safe_float(info.get("priceToSalesTrailing12Months"))
                    else None,
                }
            )
            result["fundamentals"].update(
                {
                    "ROE(%)": round(info["returnOnEquity"] * 100, 2) if safe_float(info.get("returnOnEquity")) else None,
                    "毛利率(%)": round(info["grossMargins"] * 100, 2) if safe_float(info.get("grossMargins")) else None,
                    "净利率(%)": round(info["profitMargins"] * 100, 2) if safe_float(info.get("profitMargins")) else None,
                    "营收同比增速(%)": round(info["revenueGrowth"] * 100, 2) if safe_float(info.get("revenueGrowth")) else None,
                    "净利同比增速(%)": round(info["earningsGrowth"] * 100, 2) if safe_float(info.get("earningsGrowth")) else None,
                    "资产负债率(D/E)": safe_float(info.get("debtToEquity")),
                    "自由现金流": fmt_big_num(safe_float(info.get("freeCashflow"))),
                    "总营收(TTM)": fmt_big_num(safe_float(info.get("totalRevenue"))),
                    "机构一致目标价": safe_float(info.get("targetMeanPrice")),
                    "机构一致评级": info.get("recommendationKey"),
                }
            )
    except Exception as e:
        result["warnings"].append(f"yfinance 财务估值补全跳过: {e}")

    # 4. A 股最新财务摘要（akshare 同花顺）
    try:
        fin = ak.stock_financial_abstract_ths(symbol=code, indicator="按报告期")
        if fin is not None and not fin.empty:
            recent = fin.tail(4).to_dict(orient="records")
            result["fundamentals"]["近期财报摘要(同花顺)"] = recent
    except Exception:
        pass

    # 5. 近 5 日主力资金流向（akshare 1.20 新接口名，限流时静默跳过）
    try:
        market_tag = "sh" if code.startswith("6") else "sz"
        flow_fn = getattr(ak, "stock_fund_flow_individual_hist_em", None)
        if flow_fn:
            flow = flow_fn(stock=code, market=market_tag)
            if flow is not None and not flow.empty:
                tail5 = flow.tail(5)
                main_col = [c for c in tail5.columns if "主力净流入-净额" in c]
                pct_col = [c for c in tail5.columns if "主力净流入-净占比" in c]
                if main_col:
                    net_5d = tail5[main_col[0]].apply(safe_float).dropna().sum()
                    result["fund_flow"] = {
                        "近5日主力净流入合计": fmt_big_num(float(net_5d)),
                        "最新一日主力净流入": fmt_big_num(safe_float(tail5.iloc[-1][main_col[0]])),
                        "最新一日主力净占比(%)": safe_float(tail5.iloc[-1][pct_col[0]]) if pct_col else None,
                    }
    except Exception:
        pass

    # 6. 个股最新新闻（东财）
    try:
        news_df = ak.stock_news_em(symbol=code)
        if news_df is not None and not news_df.empty:
            for _, row in news_df.head(8).iterrows():
                result["news"].append(
                    {
                        "time": str(row.get("发布时间", "")),
                        "title": str(row.get("新闻标题", "")),
                        "source": str(row.get("文章来源", "")),
                    }
                )
    except Exception as e:
        result["warnings"].append(f"个股新闻获取失败: {e}")

    return result


def fetch_etf(code: str, matched_name: str | None = None) -> dict[str, Any]:
    import akshare as ak

    end_date = dt.date.today().strftime("%Y%m%d")
    start_date = (dt.date.today() - dt.timedelta(days=400)).strftime("%Y%m%d")

    result: dict[str, Any] = {
        "market": "A股ETF/场内基金",
        "symbol": code,
        "name": matched_name or code,
        "currency": "CNY",
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile": {},
        "valuation": {},
        "fundamentals": {},
        "technicals": {},
        "news": [],
        "warnings": [],
    }

    prefix = "sh" if code.startswith(("5", "6")) else "sz"
    hist_df = None
    try:
        raw = ak.fund_etf_hist_sina(symbol=f"{prefix}{code}")
        if raw is not None and not raw.empty:
            hist_df = raw.tail(260)
    except Exception as e:
        result["warnings"].append(f"新浪 ETF 日K回退: {e}")

    if hist_df is None or hist_df.empty:
        try:
            raw = ak.fund_etf_hist_em(
                symbol=code, period="daily", start_date=start_date, end_date=end_date, adjust="qfq"
            )
            if raw is not None and not raw.empty:
                hist_df = raw.rename(
                    columns={
                        "日期": "date",
                        "开盘": "open",
                        "最高": "high",
                        "最低": "low",
                        "收盘": "close",
                        "成交量": "volume",
                        "换手率": "turnover",
                    }
                )
        except Exception as e:
            result["warnings"].append(f"东财 ETF 历史行情获取失败: {e}")

    if hist_df is not None and not hist_df.empty:
        result["technicals"] = compute_technicals(hist_df)

    try:
        spot = ak.fund_etf_spot_em()
        row = spot[spot["代码"] == code]
        if not row.empty:
            r = row.iloc[0]
            result["name"] = str(r.get("名称", result["name"]))
            result["valuation"].update(
                {
                    "最新价": safe_float(r.get("最新价")),
                    "今日涨跌幅(%)": safe_float(r.get("涨跌幅")),
                    "成交额": fmt_big_num(safe_float(r.get("成交额"))),
                    "总市值/规模": fmt_big_num(safe_float(r.get("总市值"))),
                    "IOPV参考净值": safe_float(r.get("IOPV实时估值")),
                    "溢价率(%)": safe_float(r.get("折价率")),
                }
            )
    except Exception:
        pass

    return result


def fetch_yfinance_asset(symbol: str, market: str, matched_name: str | None = None) -> dict[str, Any]:
    import yfinance as yf

    yf_ticker = f"{int(symbol):04d}.HK" if market == "HK" else symbol
    t = yf.Ticker(yf_ticker)

    result: dict[str, Any] = {
        "market": "港股" if market == "HK" else "美股/全球资产",
        "symbol": symbol,
        "yf_ticker": yf_ticker,
        "name": matched_name or symbol,
        "currency": "HKD" if market == "HK" else "USD",
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "profile": {},
        "valuation": {},
        "fundamentals": {},
        "technicals": {},
        "news": [],
        "warnings": [],
    }

    # 1. 历史行情 (18 个月确保 MA120 & 52周高低完整)
    try:
        hist = t.history(period="18mo", interval="1d", auto_adjust=True)
        if hist is not None and not hist.empty:
            hist = hist.reset_index()
            date_col = "Date" if "Date" in hist.columns else hist.columns[0]
            hist_df = hist.rename(
                columns={
                    date_col: "date",
                    "Open": "open",
                    "High": "high",
                    "Low": "low",
                    "Close": "close",
                    "Volume": "volume",
                }
            )
            result["technicals"] = compute_technicals(hist_df)
    except Exception as e:
        result["warnings"].append(f"yfinance K线拉取失败: {e}")

    # 2. 基本面与估值
    try:
        info = t.info or {}
        if info:
            result["name"] = matched_name or info.get("shortName") or info.get("longName") or symbol
            result["currency"] = info.get("currency", result["currency"])
            result["profile"] = {
                "板块(Sector)": info.get("sector"),
                "细分行业(Industry)": info.get("industry"),
                "资产类型": info.get("quoteType"),
                "交易所": info.get("exchange"),
                "Beta(系统风险系数)": safe_float(info.get("beta")),
            }
            result["valuation"] = {
                "总市值": fmt_big_num(safe_float(info.get("marketCap"))),
                "PE_TTM": round(info["trailingPE"], 2) if safe_float(info.get("trailingPE")) else None,
                "Forward_PE": round(info["forwardPE"], 2) if safe_float(info.get("forwardPE")) else None,
                "PEG": safe_float(info.get("pegRatio")),
                "PB": round(info["priceToBook"], 2) if safe_float(info.get("priceToBook")) else None,
                "PS_TTM": round(info["priceToSalesTrailing12Months"], 2)
                if safe_float(info.get("priceToSalesTrailing12Months"))
                else None,
                "EV/EBITDA": safe_float(info.get("enterpriseToEbitda")),
                "股息率(%)": round(info["dividendYield"], 2) if safe_float(info.get("dividendYield")) else None,
            }
            result["fundamentals"] = {
                "总营收(TTM)": fmt_big_num(safe_float(info.get("totalRevenue"))),
                "营收同比增速(%)": round(info["revenueGrowth"] * 100, 2) if safe_float(info.get("revenueGrowth")) else None,
                "净利同比增速(%)": round(info["earningsGrowth"] * 100, 2) if safe_float(info.get("earningsGrowth")) else None,
                "毛利率(%)": round(info["grossMargins"] * 100, 2) if safe_float(info.get("grossMargins")) else None,
                "营业利润率(%)": round(info["operatingMargins"] * 100, 2) if safe_float(info.get("operatingMargins")) else None,
                "净利率(%)": round(info["profitMargins"] * 100, 2) if safe_float(info.get("profitMargins")) else None,
                "ROE(%)": round(info["returnOnEquity"] * 100, 2) if safe_float(info.get("returnOnEquity")) else None,
                "自由现金流": fmt_big_num(safe_float(info.get("freeCashflow"))),
                "现金及等价物": fmt_big_num(safe_float(info.get("totalCash"))),
                "总负债": fmt_big_num(safe_float(info.get("totalDebt"))),
                "空头比例(Short%Float)": round(info["shortPercentOfFloat"] * 100, 2)
                if safe_float(info.get("shortPercentOfFloat"))
                else None,
                "华尔街一致目标价": safe_float(info.get("targetMeanPrice")),
                "最高/最低目标价": f"{safe_float(info.get('targetHighPrice'))} / {safe_float(info.get('targetLowPrice'))}",
                "分析师评级": info.get("recommendationKey"),
                "覆盖分析师数": info.get("numberOfAnalystOpinions"),
            }
    except Exception as e:
        result["warnings"].append(f"yfinance 基本面拉取失败: {e}")

    # 3. 近期新闻
    try:
        news_items = t.news or []
        for item in news_items[:8]:
            content = item.get("content", item)
            title = content.get("title") or item.get("title") or ""
            pub = content.get("pubDate") or item.get("providerPublishTime") or ""
            provider = (content.get("provider") or {}).get("displayName") or item.get("publisher") or ""
            if title:
                result["news"].append({"time": str(pub)[:19], "title": title, "source": provider})
    except Exception:
        pass

    return result


def fetch_macro_dashboard() -> dict[str, Any]:
    """跨市场大类资产全景监控（A股/港股/美股/债市/黄金/原油/VIX/汇率）。"""
    import yfinance as yf

    assets = [
        ("标普500 ETF", "SPY", "美股权益"),
        ("纳指100 ETF", "QQQ", "美股科技"),
        ("中概互联 ETF", "KWEB", "港美中概"),
        ("沪深300 ETF(美)", "ASHR", "A股核心"),
        ("恒生指数", "^HSI", "港股大盘"),
        ("20年美债 ETF", "TLT", "长久期美债"),
        ("黄金 ETF", "GLD", "贵金属避险"),
        ("原油 ETF", "USO", "大宗能源"),
        ("恐慌指数 VIX", "^VIX", "市场情绪"),
        ("美元指数", "DX-Y.NYB", "全球流动性"),
    ]
    rows = []
    for label, ticker, cat in assets:
        try:
            hist = yf.Ticker(ticker).history(period="1y", interval="1d", auto_adjust=True)
            if hist is None or len(hist) < 25:
                continue
            c = hist["Close"].dropna()
            last = float(c.iloc[-1])
            p5 = (last / float(c.iloc[-6]) - 1) * 100 if len(c) > 6 else None
            p20 = (last / float(c.iloc[-21]) - 1) * 100 if len(c) > 21 else None
            p60 = (last / float(c.iloc[-61]) - 1) * 100 if len(c) > 61 else None
            p250 = (last / float(c.iloc[0]) - 1) * 100 if len(c) > 60 else None
            vol20 = float(c.pct_change().tail(20).std() * math.sqrt(252) * 100)
            ma20 = float(c.tail(20).mean())
            rows.append(
                {
                    "资产": label,
                    "代码": ticker,
                    "类别": cat,
                    "最新点位/价": round(last, 2),
                    "5日(%)": round(p5, 2) if p5 is not None else None,
                    "20日(%)": round(p20, 2) if p20 is not None else None,
                    "60日(%)": round(p60, 2) if p60 is not None else None,
                    "近1年(%)": round(p250, 2) if p250 is not None else None,
                    "20日年化波动(%)": round(vol20, 1),
                    "20日线状态": "线上强势" if last > ma20 else "线下偏弱",
                }
            )
        except Exception:
            continue

    return {
        "mode": "macro_dashboard",
        "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "assets": rows,
    }


def render_markdown(data: dict[str, Any]) -> str:
    if data.get("mode") == "macro_dashboard":
        lines = [
            f"# 全球大类资产与风险情绪全景快照",
            f"- 采集时间：{data['fetched_at']}\n",
        ]
        if data["assets"]:
            df = pd.DataFrame(data["assets"])
            lines.append(df.to_markdown(index=False))
        return "\n".join(lines)

    t = data.get("technicals", {})
    lines = [
        f"# 标的数据包：{data.get('name')} ({data.get('symbol')}) [{data.get('market')}]",
        f"- 采集时间：{data.get('fetched_at')} | 计价币种：{data.get('currency')}",
        "",
        "## 1. 价格与阶段表现",
        f"- 最新交易日：{t.get('latest_trade_date', 'N/A')} | 最新收盘价：**{t.get('close', 'N/A')}**",
        f"- 涨跌幅：1日 `{fmt_num(t.get('pct_1d'), 2, '%')}` | 5日 `{fmt_num(t.get('pct_5d'), 2, '%')}` | 20日 `{fmt_num(t.get('pct_20d'), 2, '%')}` | 60日 `{fmt_num(t.get('pct_60d'), 2, '%')}`",
        f"- 52周区间：`{t.get('levels', {}).get('low_52w')}` ~ `{t.get('levels', {}).get('high_52w')}`（当前所处分位：**{t.get('levels', {}).get('position_in_52w_pct')}%**）",
        "",
        "## 2. 技术指标与关键价位（涂一线 / 程交远 / 严控风 必读）",
        f"- 均线系统：{t.get('ma', {})}",
        f"- MACD：{t.get('macd', {})}",
        f"- RSI：{t.get('rsi', {})} | KDJ：{t.get('kdj', {})}",
        f"- 布林带 BOLL(20,2)：{t.get('boll', {})}",
        f"- 波动率与止损参考：{t.get('volatility', {})}",
        f"- 20日/60日支撑压力：{t.get('levels', {})} | 5日量比：`{t.get('volume_ratio_5d')}`",
        "",
        "## 3. 估值与基本面核心指标（季本实 必读）",
        f"- 基础档案：{json.dumps(data.get('profile', {}), ensure_ascii=False)}",
        f"- 估值指标：{json.dumps(data.get('valuation', {}), ensure_ascii=False)}",
        f"- 财务质量：{json.dumps({k: v for k, v in data.get('fundamentals', {}).items() if k != '近期财报摘要(同花顺)'}, ensure_ascii=False)}",
    ]
    if data.get("fund_flow"):
        lines.append(f"- 资金流向：{json.dumps(data['fund_flow'], ensure_ascii=False)}")

    if data.get("news"):
        lines.append("\n## 4. 最新新闻与事件标题（闻一新 / 莫慌言 必读）")
        for n in data["news"]:
            lines.append(f"- [{n.get('time', '')}] ({n.get('source', '')}) {n.get('title', '')}")

    if data.get("warnings"):
        lines.append("\n## 数据源提示")
        for w in data["warnings"]:
            lines.append(f"- ⚠️ {w}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="跨市场实时行情与技术指标采集器")
    parser.add_argument("symbol", nargs="?", help="股票/ETF代码或中文名，如 600519 / 贵州茅台 / 03690 / NVDA / 510300")
    parser.add_argument("--market", choices=["A", "HK", "US", "ETF"], help="显式指定市场")
    parser.add_argument("--macro", action="store_true", help="输出全球大类资产全景快照")
    parser.add_argument("--format", choices=["md", "json"], default="md", help="输出格式")
    parser.add_argument("--out", help="将结果同时写入指定文件")
    args = parser.parse_args()

    if args.macro:
        data = fetch_macro_dashboard()
    else:
        if not args.symbol:
            parser.error("请提供股票代码/名称，或使用 --macro 查看大类资产全景。")
        market, norm_symbol = detect_market(args.symbol, args.market)
        matched_name = None
        if market == "CN_NAME":
            market, norm_symbol, matched_name = resolve_chinese_name(norm_symbol)

        if market == "A":
            data = fetch_ashare(norm_symbol, matched_name)
        elif market == "ETF":
            data = fetch_etf(norm_symbol, matched_name)
        else:
            data = fetch_yfinance_asset(norm_symbol, market, matched_name)

    output = json.dumps(data, ensure_ascii=False, indent=2) if args.format == "json" else render_markdown(data)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(output)
    print(output)


if __name__ == "__main__":
    main()
