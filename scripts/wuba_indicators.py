#!/usr/bin/env python3
"""
雾吧组合 · A股四策略量化指标与信号引擎
对应《雾吧组合：交易体系框架》四大策略：
  1. 超短策略 (ultrashort)
  2. 底部潜伏策略 (bottom)
  3. 顺势中继策略 (relay)
  4. 强势突破策略 (breakout)

设计原则：
  - 高可用多源采集：腾讯日K(主) -> 新浪(备) -> yfinance(兜底)；
    真实东财分档资金流(主) -> 量价主力代理模型(备)；
    沪深两融官方明细 + 同花顺行业/概念强风口 + 移动成本筹码分布模型。
  - 实盘信号与历史回测同源：提供全量向量化历史特征序列 (no look-ahead bias)，
    确保回测结果与每日实盘选股逻辑严格一致。
"""

from __future__ import annotations

import datetime as dt
import json
import math
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import akshare as ak
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / "reports" / ".wuba_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
WEIGHTS_PATH = ROOT_DIR / "profile" / "wuba_weights.json"


def load_strategy_weights() -> dict[str, dict[str, float]]:
    """读取自动进化产生的四策略指标权重；无文件时返回空映射（等价等权 1.0）。"""
    if not WEIGHTS_PATH.exists():
        return {}
    try:
        raw = json.loads(WEIGHTS_PATH.read_text(encoding="utf-8"))
        return raw.get("weights", {}) if isinstance(raw, dict) else {}
    except Exception:
        return {}

STRATEGY_META: dict[str, dict[str, Any]] = {
    "ultrashort": {
        "name": "超短策略",
        "en_name": "Ultrashort",
        "hold_days": (1, 5),
        "stop_atr_mult": 1.3,
        "target_rr": (1.8, 3.0),
        "desc": "超级/大户资金主导+散户撤退+两融加仓+周期共振+量王叠现的短线强博弈模型",
    },
    "bottom": {
        "name": "底部潜伏策略",
        "en_name": "Bottom Ambush",
        "hold_days": (10, 30),
        "stop_atr_mult": 2.0,
        "target_rr": (2.2, 4.0),
        "desc": "深跌VIP+趋势底背离+极区堆量+资金潜龙+筹码高集中的左侧转右侧拐点模型",
    },
    "relay": {
        "name": "顺势中继策略",
        "en_name": "Trend Relay",
        "hold_days": (5, 20),
        "stop_atr_mult": 1.6,
        "target_rr": (2.0, 3.5),
        "desc": "周线上摆+长波中继+黄金回踩+小步上扬+大单比率的上升通道低吸模型",
    },
    "breakout": {
        "name": "强势突破策略",
        "en_name": "Strong Breakout",
        "hold_days": (3, 15),
        "stop_atr_mult": 1.5,
        "target_rr": (2.0, 3.8),
        "desc": "超级资金+强风口+阶段新高+大阳起势+三步擒龙+蹦极新生的右侧主升模型",
    },
}


@dataclass
class IndicatorItem:
    name: str
    triggered: bool
    score: float
    value: str
    detail: str


def safe_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float, np.floating, np.integer)):
        v = float(val)
        return None if (math.isnan(v) or math.isinf(v)) else v
    s = str(val).strip().replace(",", "").replace("%", "").replace("亿", "").replace("万", "")
    if s in ("", "-", "--", "None", "nan", "NaN", "N/A"):
        return None
    try:
        v = float(s)
        return None if (math.isnan(v) or math.isinf(v)) else v
    except ValueError:
        return None


def is_20pct_board(code: str) -> bool:
    """判断是否为创业板(30)/科创板(68) 20% 涨跌幅限制板块。"""
    return str(code).startswith(("30", "68"))


def normalize_a_code(symbol: str) -> str:
    s = symbol.strip().upper().split(".")[0]
    if s.startswith(("SH", "SZ", "BJ")) and len(s) == 8:
        s = s[2:]
    return s.zfill(6) if s.isdigit() else s


def market_prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith(("4", "8")):
        return "bj"
    return "sz"


def _read_json_cache(path: Path, max_age_hours: float) -> Any | None:
    if not path.exists():
        return None
    age_h = (dt.datetime.now().timestamp() - path.stat().st_mtime) / 3600.0
    if age_h > max_age_hours:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json_cache(path: Path, payload: Any) -> None:
    try:
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def get_a_code_name_map() -> dict[str, str]:
    """获取 A 股代码->名称映射，缓存 7 天。"""
    cache_file = CACHE_DIR / "a_code_name_map.json"
    cached = _read_json_cache(cache_file, max_age_hours=24 * 7)
    if isinstance(cached, dict) and len(cached) > 1000:
        return cached
    try:
        df = ak.stock_info_a_code_name()
        mapping = {
            str(r["code"]).zfill(6): str(r["name"])
            for _, r in df.iterrows()
            if pd.notna(r.get("code")) and pd.notna(r.get("name"))
        }
        if mapping:
            _write_json_cache(cache_file, mapping)
        return mapping
    except Exception:
        return cached if isinstance(cached, dict) else {}


def resolve_a_symbol(symbol_or_name: str) -> tuple[str, str]:
    """将代码或中文简称解析为 (6位代码, 股票名称)。"""
    raw = symbol_or_name.strip()
    mapping = get_a_code_name_map()
    digits = normalize_a_code(raw)
    if digits.isdigit() and len(digits) == 6:
        return digits, mapping.get(digits, digits)
    for c, n in mapping.items():
        if n == raw:
            return c, n
    for c, n in mapping.items():
        if raw in n:
            return c, n
    raise ValueError(f"无法将 '{symbol_or_name}' 解析为有效的 A 股代码或名称")


def get_hot_sectors_context() -> dict[str, Any]:
    """获取同花顺当日行业风口与净流入数据，支持按日缓存。"""
    today = dt.date.today().strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"hot_sectors_{today}.json"
    cached = _read_json_cache(cache_file, max_age_hours=4.0)
    if cached:
        return cached

    hot_industries: list[str] = []
    industry_stats: dict[str, dict[str, Any]] = {}
    hot_leaders: set[str] = set()

    try:
        df = ak.stock_board_industry_summary_ths()
        if df is not None and not df.empty:
            df["涨跌幅_num"] = df["涨跌幅"].apply(safe_float).fillna(0.0)
            df["净流入_num"] = df["净流入"].apply(safe_float).fillna(0.0)
            # 综合热度：涨幅排名 + 净流入排名
            df["rank_score"] = df["涨跌幅_num"].rank(pct=True) * 0.6 + df["净流入_num"].rank(pct=True) * 0.4
            df = df.sort_values("rank_score", ascending=False)
            top_n = max(10, int(len(df) * 0.25))
            top_df = df.head(top_n)
            hot_industries = [str(x).strip() for x in top_df["板块"].tolist()]
            for _, r in df.iterrows():
                sec = str(r["板块"]).strip()
                leader = str(r.get("领涨股", "")).strip()
                if sec in hot_industries and leader:
                    hot_leaders.add(leader)
                industry_stats[sec] = {
                    "pct": float(r["涨跌幅_num"]),
                    "net_inflow": float(r["净流入_num"]),
                    "is_hot": sec in hot_industries,
                    "leader": leader,
                }
    except Exception:
        pass

    payload = {
        "date": today,
        "hot_industries": hot_industries,
        "hot_leaders": sorted(hot_leaders),
        "industry_stats": industry_stats,
    }
    if hot_industries:
        _write_json_cache(cache_file, payload)
    return payload


def get_margin_snapshot() -> dict[str, dict[str, float]]:
    """获取最近一个交易日沪深两融明细，按日缓存。"""
    today = dt.date.today().strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"margin_snapshot_{today}.json"
    cached = _read_json_cache(cache_file, max_age_hours=12.0)
    if isinstance(cached, dict) and cached:
        return cached

    margin_map: dict[str, dict[str, float]] = {}
    for offset in range(0, 7):
        d_str = (dt.date.today() - dt.timedelta(days=offset)).strftime("%Y%m%d")
        got_any = False
        try:
            sse = ak.stock_margin_detail_sse(date=d_str)
            if sse is not None and not sse.empty:
                got_any = True
                for _, r in sse.iterrows():
                    code = str(r.get("标的证券代码", "")).zfill(6)
                    buy = safe_float(r.get("融资买入额")) or 0.0
                    repay = safe_float(r.get("融资偿还额")) or 0.0
                    bal = safe_float(r.get("融资余额")) or 0.0
                    margin_map[code] = {
                        "date": d_str,
                        "rz_balance": bal,
                        "rz_buy": buy,
                        "rz_net_buy": buy - repay,
                    }
        except Exception:
            pass
        try:
            szse = ak.stock_margin_detail_szse(date=d_str)
            if szse is not None and not szse.empty:
                got_any = True
                for _, r in szse.iterrows():
                    code = str(r.get("证券代码", "")).zfill(6)
                    buy = safe_float(r.get("融资买入额")) or 0.0
                    bal = safe_float(r.get("融资余额")) or 0.0
                    margin_map[code] = {
                        "date": d_str,
                        "rz_balance": bal,
                        "rz_buy": buy,
                        "rz_net_buy": buy * 0.15,  # 深交所明细无偿还额字段时估算净买活跃度
                    }
        except Exception:
            pass
        if got_any and len(margin_map) > 100:
            break

    if margin_map:
        _write_json_cache(cache_file, margin_map)
    return margin_map


def fetch_a_daily_kline(code: str, days: int = 420) -> pd.DataFrame:
    """高可用获取 A 股前复权日 K 线：腾讯 -> 新浪 -> yfinance。"""
    end_date = dt.date.today().strftime("%Y%m%d")
    start_date = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y%m%d")
    prefix = market_prefix(code)

    cache_file = CACHE_DIR / f"kline_{code}_{end_date}.parquet"
    if cache_file.exists():
        try:
            df_c = pd.read_parquet(cache_file)
            if len(df_c) >= 30:
                return df_c
        except Exception:
            pass

    df = None
    try:
        raw = ak.stock_zh_a_hist_tx(symbol=f"{prefix}{code}", start_date=start_date, end_date=end_date, adjust="qfq")
        if raw is not None and not raw.empty:
            df = raw.copy()
    except Exception:
        df = None

    if df is None or df.empty:
        try:
            raw = ak.stock_zh_a_hist_sina(symbol=f"{prefix}{code}", adjust="qfq")
            if raw is not None and not raw.empty:
                df = raw.tail(280).copy()
        except Exception:
            df = None

    if df is None or df.empty:
        try:
            import yfinance as yf

            yf_suf = ".SS" if code.startswith("6") else ".SZ"
            raw = yf.Ticker(f"{code}{yf_suf}").history(period="18mo", interval="1d", auto_adjust=True)
            if raw is not None and not raw.empty:
                raw = raw.reset_index()
                date_col = "Date" if "Date" in raw.columns else raw.columns[0]
                df = raw.rename(
                    columns={date_col: "date", "Open": "open", "High": "high", "Low": "low", "Close": "close", "Volume": "volume"}
                )
        except Exception:
            df = None

    if df is None or df.empty:
        return pd.DataFrame()

    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for col in ("open", "high", "low", "close", "volume", "turnover", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = np.nan

    # 统一换手率单位为百分比(%)
    if df["turnover"].notna().any():
        med_tv = df["turnover"].dropna().median()
        if med_tv < 0.5:
            df["turnover"] = df["turnover"] * 100.0
    # 腾讯/新浪部分缺少 amount 时用 close*volume*100(手->股) 兜底
    if df["amount"].isna().all():
        df["amount"] = df["close"] * df["volume"] * 100.0
    elif df["amount"].dropna().median() < 1e7:
        # 腾讯接口 amount 单位常为万元，统一转为元
        df["amount"] = df["amount"] * 1e4

    df = df.dropna(subset=["close", "high", "low", "open"]).sort_values("date").reset_index(drop=True)
    try:
        df.to_parquet(cache_file, index=False)
    except Exception:
        pass
    return df


def fetch_a_fund_flow(code: str, lookback: int = 30) -> tuple[pd.DataFrame, str]:
    """获取东财个股分档资金流历史；若限流失败返回空表与原因。"""
    today = dt.date.today().strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"flow_{code}_{today}.json"
    cached = _read_json_cache(cache_file, max_age_hours=6.0)
    if isinstance(cached, list) and cached:
        return pd.DataFrame(cached), "em_real"

    mkt = "sh" if code.startswith(("6", "9")) else "sz"
    try:
        df = ak.stock_fund_flow_individual_hist_em(symbol=code, market=mkt)
        if df is not None and not df.empty:
            sub = df.tail(lookback).copy()
            sub["日期"] = sub["日期"].astype(str)
            _write_json_cache(cache_file, sub.to_dict(orient="records"))
            return sub, "em_real"
    except Exception:
        pass
    return pd.DataFrame(), "proxy_ohlcv"


def fetch_a_fundamentals(code: str) -> dict[str, Any]:
    """获取个股行业、市值与基本面星级（同花顺财报+个股资料+yfinance兜底）。"""
    today = dt.date.today().strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"fund_{code}_{today}.json"
    cached = _read_json_cache(cache_file, max_age_hours=24.0)
    if isinstance(cached, dict) and cached:
        return cached

    info: dict[str, Any] = {
        "industry": "",
        "total_mv_yi": None,
        "roe": None,
        "rev_yoy": None,
        "profit_yoy": None,
        "gross_margin": None,
        "debt_ratio": None,
        "pe_ttm": None,
        "pb": None,
        "star_rating": 3.0,
        "star_reasons": ["基础中性3星（待财报细化）"],
    }

    try:
        ind_df = ak.stock_individual_info_em(symbol=code)
        imap = dict(zip(ind_df["item"], ind_df["value"]))
        info["industry"] = str(imap.get("行业", "") or "")
        mv = safe_float(imap.get("总市值"))
        if mv:
            info["total_mv_yi"] = round(mv / 1e8, 2)
    except Exception:
        pass

    try:
        fin = ak.stock_financial_abstract_ths(symbol=code, indicator="按报告期")
        if fin is not None and not fin.empty:
            row = fin.iloc[-1]
            info["roe"] = safe_float(row.get("净资产收益率"))
            info["rev_yoy"] = safe_float(row.get("营业总收入同比增长率"))
            info["profit_yoy"] = safe_float(row.get("净利润同比增长率"))
            info["gross_margin"] = safe_float(row.get("销售毛利率"))
            info["debt_ratio"] = safe_float(row.get("资产负债率"))
    except Exception:
        pass

    # 若核心财报缺失，轻量补齐 yfinance 估值与盈利
    if info["roe"] is None or info["pe_ttm"] is None:
        try:
            import yfinance as yf

            yf_suf = ".SS" if code.startswith("6") else ".SZ"
            yi = yf.Ticker(f"{code}{yf_suf}").info or {}
            if not info["industry"]:
                info["industry"] = str(yi.get("industry") or "")
            if info["total_mv_yi"] is None and safe_float(yi.get("marketCap")):
                info["total_mv_yi"] = round(float(yi["marketCap"]) / 1e8, 2)
            info["pe_ttm"] = round(float(yi["trailingPE"]), 2) if safe_float(yi.get("trailingPE")) else None
            info["pb"] = round(float(yi["priceToBook"]), 2) if safe_float(yi.get("priceToBook")) else None
            if info["roe"] is None and safe_float(yi.get("returnOnEquity")):
                info["roe"] = round(float(yi["returnOnEquity"]) * 100, 2)
            if info["rev_yoy"] is None and safe_float(yi.get("revenueGrowth")):
                info["rev_yoy"] = round(float(yi["revenueGrowth"]) * 100, 2)
            if info["profit_yoy"] is None and safe_float(yi.get("earningsGrowth")):
                info["profit_yoy"] = round(float(yi["earningsGrowth"]) * 100, 2)
            if info["gross_margin"] is None and safe_float(yi.get("grossMargins")):
                info["gross_margin"] = round(float(yi["grossMargins"]) * 100, 2)
        except Exception:
            pass

    # 计算基本面星级 (1.0 ~ 5.0 星)
    score = 3.0
    reasons: list[str] = []
    roe = info["roe"]
    if roe is not None:
        if roe >= 15:
            score += 0.7
            reasons.append(f"ROE {roe:.1f}% 优异")
        elif roe >= 8:
            score += 0.3
            reasons.append(f"ROE {roe:.1f}% 稳健")
        elif roe < 0:
            score -= 0.8
            reasons.append(f"ROE {roe:.1f}% 亏损警示")

    pyoy = info["profit_yoy"]
    if pyoy is not None:
        if pyoy >= 25:
            score += 0.7
            reasons.append(f"净利同比 +{pyoy:.1f}% 高增")
        elif pyoy >= 5:
            score += 0.3
            reasons.append(f"净利同比 +{pyoy:.1f}%")
        elif pyoy < -25:
            score -= 0.7
            reasons.append(f"净利同比 {pyoy:.1f}% 承压")

    ryoy = info["rev_yoy"]
    if ryoy is not None and ryoy >= 15:
        score += 0.3
        reasons.append(f"营收 +{ryoy:.1f}%")

    debt = info["debt_ratio"]
    if debt is not None and debt > 75:
        score -= 0.4
        reasons.append(f"负债率 {debt:.1f}% 偏高")

    pe = info["pe_ttm"]
    if pe is not None:
        if 0 < pe <= 30:
            score += 0.3
            reasons.append(f"PE {pe:.1f} 合理")
        elif pe > 100 or pe < 0:
            score -= 0.3
            reasons.append(f"PE {pe:.1f} 偏贵/亏损")

    info["star_rating"] = round(max(1.0, min(5.0, score)), 1)
    info["star_reasons"] = reasons if reasons else ["财务指标中性"]
    _write_json_cache(cache_file, info)
    return info


def estimate_chip_distribution(df: pd.DataFrame, idx: int | None = None, lookback: int = 90) -> dict[str, float]:
    """
    基于移动成本分布算法(换手率衰减三角分布)计算筹码结构：
    返回：profit_ratio(获利盘%), conc_90(90%筹码集中度%), conc_70(70%筹码集中度%),
          avg_cost(平均成本), upper_trapped_pct(上方套牢盘%), main_peak(主峰价格)
    """
    if df is None or df.empty:
        return {}
    end_pos = len(df) if idx is None else idx + 1
    sub = df.iloc[max(0, end_pos - lookback):end_pos]
    if len(sub) < 15:
        return {}

    lows = sub["low"].to_numpy(dtype=float)
    highs = sub["high"].to_numpy(dtype=float)
    closes = sub["close"].to_numpy(dtype=float)
    vols = sub["volume"].fillna(0).to_numpy(dtype=float)
    turns = sub["turnover"].to_numpy(dtype=float)

    p_min = float(np.nanmin(lows))
    p_max = float(np.nanmax(highs))
    if not np.isfinite(p_min) or not np.isfinite(p_max) or p_max <= p_min:
        return {}

    bins = 64
    grid = np.linspace(p_min, p_max, bins)
    chips = np.zeros(bins, dtype=float)
    avg_vol = float(np.nanmean(vols)) if np.nanmean(vols) > 0 else 1.0

    for i in range(len(sub)):
        lo, hi, cl = lows[i], highs[i], closes[i]
        tv = turns[i]
        if np.isnan(tv) or tv <= 0:
            # 缺省换手率时用成交量相对比例估算衰减率 (约 2.5% * 量比)
            decay = min(0.35, max(0.005, 0.025 * (vols[i] / avg_vol)))
        else:
            decay = min(0.45, max(0.003, tv / 100.0))

        # 三角分布近似日内筹码成交密度（重心偏向收盘与高低中位）
        mid = (lo + hi + 2 * cl) / 4.0
        span = max(hi - lo, (p_max - p_min) / bins)
        dist = np.maximum(0.0, 1.0 - np.abs(grid - mid) / span)
        s = dist.sum()
        if s > 0:
            dist /= s
        else:
            nearest = int(np.argmin(np.abs(grid - cl)))
            dist[nearest] = 1.0

        chips = chips * (1.0 - decay) + dist * decay

    total = chips.sum()
    if total <= 0:
        return {}
    chips /= total

    cur_close = float(closes[-1])
    cdf = np.cumsum(chips)
    profit_ratio = float(chips[grid <= cur_close].sum() * 100.0)
    upper_trapped_pct = float(chips[grid > cur_close * 1.02].sum() * 100.0)
    avg_cost = float(np.sum(grid * chips))
    main_peak = float(grid[int(np.argmax(chips))])

    def q_price(q: float) -> float:
        pos = int(np.searchsorted(cdf, q))
        return float(grid[min(pos, bins - 1)])

    p05, p95 = q_price(0.05), q_price(0.95)
    p15, p85 = q_price(0.15), q_price(0.85)
    conc_90 = (p95 - p05) / (p95 + p05) * 100.0 if (p95 + p05) > 0 else 50.0
    conc_70 = (p85 - p15) / (p85 + p15) * 100.0 if (p85 + p15) > 0 else 50.0

    return {
        "profit_ratio": round(profit_ratio, 1),
        "upper_trapped_pct": round(upper_trapped_pct, 1),
        "conc_90": round(conc_90, 2),
        "conc_70": round(conc_70, 2),
        "avg_cost": round(avg_cost, 3),
        "main_peak": round(main_peak, 3),
    }


def compute_weekly_features(df: pd.DataFrame) -> pd.DataFrame:
    """将日 K 线无未来函数对齐合成为周线趋势特征，再前向映射回每个交易日。"""
    d = df.copy()
    d["dt"] = pd.to_datetime(d["date"])
    d = d.set_index("dt")

    wk = pd.DataFrame()
    wk["w_open"] = d["open"].resample("W-FRI").first()
    wk["w_high"] = d["high"].resample("W-FRI").max()
    wk["w_low"] = d["low"].resample("W-FRI").min()
    wk["w_close"] = d["close"].resample("W-FRI").last()
    wk["w_vol"] = d["volume"].resample("W-FRI").sum()
    wk = wk.dropna(subset=["w_close"])

    wk["w_ma5"] = wk["w_close"].rolling(5).mean()
    wk["w_ma10"] = wk["w_close"].rolling(10).mean()
    wk["w_ma20"] = wk["w_close"].rolling(20).mean()

    ema12 = wk["w_close"].ewm(span=12, adjust=False).mean()
    ema26 = wk["w_close"].ewm(span=26, adjust=False).mean()
    wk["w_dif"] = ema12 - ema26
    wk["w_dea"] = wk["w_dif"].ewm(span=9, adjust=False).mean()
    wk["w_macd"] = (wk["w_dif"] - wk["w_dea"]) * 2
    wk["w_up"] = (
        (wk["w_close"] > wk["w_ma10"])
        & (wk["w_ma5"] >= wk["w_ma5"].shift(1))
        & (wk["w_dif"] >= wk["w_dea"] * 0.98)
    )

    # 关键：将周线信号按日历对齐（实盘当前未完结周使用当前已积累的周趋势状态，历史已完结周对齐到周五）
    aligned = wk[["w_ma5", "w_ma10", "w_ma20", "w_dif", "w_dea", "w_macd", "w_up"]].reindex(d.index, method="ffill")
    # 对最前沿未满周五的交易日，也用最近完整周与当下日收盘做即时状态
    aligned = aligned.reset_index(drop=True)
    return aligned


def build_feature_frame(df: pd.DataFrame, code: str = "") -> pd.DataFrame:
    """
    构建日+周+量价资金代理全量特征表（无未来函数，可直接用于实盘与历史回测）。
    """
    d = df.copy().sort_values("date").reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume", "turnover", "amount"):
        if col in d.columns:
            d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.dropna(subset=["close", "open", "high", "low"]).reset_index(drop=True)

    c = d["close"]
    o = d["open"]
    h = d["high"]
    l = d["low"]
    v = d["volume"].fillna(0)
    prev_c = c.shift(1)

    d["pct_1d"] = (c / prev_c - 1.0) * 100.0
    d["pct_3d"] = (c / c.shift(3) - 1.0) * 100.0
    d["pct_5d"] = (c / c.shift(5) - 1.0) * 100.0
    d["pct_20d"] = (c / c.shift(20) - 1.0) * 100.0
    d["pct_60d"] = (c / c.shift(60) - 1.0) * 100.0

    for w in (5, 10, 20, 60, 120):
        d[f"ma{w}"] = c.rolling(w).mean()

    d["vol_ma5"] = v.rolling(5).mean()
    d["vol_ma20"] = v.rolling(20).mean()
    # 量比：当日量 / 过去5日均量(不含当日，避免当日自身拉高分母)
    prev_v5 = v.shift(1).rolling(5).mean()
    d["vol_ratio"] = v / prev_v5.replace(0, np.nan)
    d["vol_max20"] = v.rolling(20).max()

    # MACD
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    d["dif"] = ema12 - ema26
    d["dea"] = d["dif"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = (d["dif"] - d["dea"]) * 2

    # RSI(6, 14)
    delta = c.diff()
    for w in (6, 14):
        gain = delta.clip(lower=0).ewm(alpha=1 / w, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / w, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        d[f"rsi{w}"] = 100.0 - (100.0 / (1.0 + rs))

    # KDJ(9,3,3)
    low9 = l.rolling(9).min()
    high9 = h.rolling(9).max()
    rsv = (c - low9) / (high9 - low9).replace(0, np.nan) * 100.0
    d["kdj_k"] = rsv.ewm(com=2, adjust=False).mean()
    d["kdj_d"] = d["kdj_k"].ewm(com=2, adjust=False).mean()
    d["kdj_j"] = 3.0 * d["kdj_k"] - 2.0 * d["kdj_d"]

    # BOLL(20,2)
    d["boll_mid"] = d["ma20"]
    std20 = c.rolling(20).std()
    d["boll_upper"] = d["boll_mid"] + 2.0 * std20
    d["boll_lower"] = d["boll_mid"] - 2.0 * std20

    # ATR14
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    d["atr14"] = tr.rolling(14).mean()

    # 阶段高低点（不含当日，避免突破自身）
    d["high_20_prev"] = h.shift(1).rolling(20).max()
    d["high_60_prev"] = h.shift(1).rolling(60).max()
    d["high_120"] = h.rolling(120).max()
    d["low_20"] = l.rolling(20).min()
    d["low_60"] = l.rolling(60).min()
    d["drawdown_120"] = (c / d["high_120"] - 1.0) * 100.0

    # 量价资金流代理模型 (CLV * 成交量强度)：用于资金金叉/资金潜龙/大单推升在无分档明细或历史回测时的一致估算
    hl_range = (h - l).replace(0, np.nan)
    clv = ((c - l) - (h - c)) / hl_range  # [-1, 1] 收盘越接近最高越偏向主力净买
    clv = clv.fillna(np.sign(c - o)).fillna(0.0)
    d["proxy_flow"] = clv * v * np.where(d["pct_1d"].fillna(0) >= 0, 1.15, 0.85)
    d["proxy_flow_pct"] = clv * np.minimum(d["vol_ratio"].fillna(1.0), 3.0) * 4.0  # 等效净占比估算(%)
    d["flow_ma5"] = d["proxy_flow"].rolling(5).mean()
    d["flow_ma20"] = d["proxy_flow"].rolling(20).mean()
    d["obv"] = (np.sign(c.diff().fillna(0)) * v).cumsum()

    # K线形态特征
    body_pct = (c - o) / o.replace(0, np.nan) * 100.0
    upper_shadow = (h - np.maximum(c, o)) / hl_range
    lower_shadow = (np.minimum(c, o) - l) / hl_range
    d["body_pct"] = body_pct
    d["upper_shadow"] = upper_shadow.fillna(0)
    d["lower_shadow"] = lower_shadow.fillna(0)

    # 涨停识别（买不进/一字板警示）
    limit_pct = 19.5 if is_20pct_board(code) else 9.7
    d["is_limit_up_locked"] = (d["pct_1d"] >= limit_pct) & (h == l)
    d["big_yang_thresh"] = 6.0 if is_20pct_board(code) else 4.5

    # 周线对齐特征
    wk = compute_weekly_features(d)
    for col in wk.columns:
        d[col] = wk[col]

    # 预计算四大策略历史信号布尔位（供回测与每日信号同源调用）
    # 1) 超短策略信号：量王叠现 + 资金金叉/造势 + 周期共振 + 未透支乖离
    d["sig_ultrashort"] = (
        (~d["is_limit_up_locked"])
        & (d["vol_ratio"] >= 1.65)
        & (d["pct_1d"].between(2.0, 7.5))
        & (d["pct_5d"] <= 15.0)
        & (d["upper_shadow"] <= 0.30)
        & (d["flow_ma5"] > d["flow_ma20"])
        & (d["close"] > d["ma10"])
        & (d["close"] > d["ma20"])
        & (d["ma20"] >= d["ma20"].shift(3) * 0.995)
        & (d["dif"] > d["dea"])
    )

    # 2) 底部潜伏信号：深跌VIP + 极区超卖企稳(近3日不创新低) + 站稳MA10与MA5拐头
    d["sig_bottom"] = (
        (~d["is_limit_up_locked"])
        & (d["drawdown_120"] <= -20.0)
        & (d["rsi14"].rolling(10).min() <= 36.0)
        & (d["low"].rolling(3).min() >= d["low"].rolling(15).min())
        & (d["vol_ma5"] >= d["vol_ma20"] * 1.1)
        & (d["close"] > d["ma10"])
        & (d["ma5"] > d["ma5"].shift(1))
        & (d["pct_1d"].between(0.5, 6.5))
        & (d["kdj_k"] > d["kdj_d"])
        & (d["flow_ma5"] > 0)
    )

    # 3) 顺势中继信号：周线上摆 + 多头趋势(MA20上行且MA20>MA60)中缩量黄金回踩 MA10/MA20 后企稳小阳
    d["sig_relay"] = (
        (~d["is_limit_up_locked"])
        & (d["ma20"] > d["ma60"])
        & (d["ma20"] > d["ma20"].shift(5))
        & (d["w_up"].fillna(False))
        & (d["close"] > d["ma10"])
        & (d["close"] <= d["ma20"] * 1.07)
        & (d["low"].shift(1).rolling(4).min() <= d["ma10"] * 1.015)
        & (d["pct_1d"].between(0.5, 5.0))
        & (d["pct_5d"] <= 10.0)
        & (d["vol_ratio"].between(0.8, 1.8))
        & (d["flow_ma5"] > d["flow_ma20"] * 0.9)
    )

    # 4) 强势突破信号：60日趋势支撑 + 阶段新高 + 实体大阳起势 + 放量 + 未连续暴涨透支
    d["sig_breakout"] = (
        (~d["is_limit_up_locked"])
        & (d["close"] > d["high_20_prev"])
        & (d["pct_1d"].between(3.5, 9.0))
        & (d["pct_5d"] <= 18.0)
        & (d["vol_ratio"] >= 1.55)
        & (d["upper_shadow"] <= 0.28)
        & (d["close"] > d["ma20"])
        & (d["ma60"] >= d["ma60"].shift(5) * 0.99)
        & (d["flow_ma5"] > d["flow_ma20"])
    )

    return d


def fetch_index_daily_kline(index_symbol: str = "sh000300", days: int = 500) -> pd.DataFrame:
    """获取 A 股核心指数（如 sh000300 沪深300、sh000852 中证1000）日 K 线，按日缓存。"""
    end_date = dt.date.today().strftime("%Y%m%d")
    start_date = (dt.date.today() - dt.timedelta(days=days)).strftime("%Y%m%d")
    cache_file = CACHE_DIR / f"idx_{index_symbol}_{end_date}.parquet"
    if cache_file.exists():
        try:
            df_c = pd.read_parquet(cache_file)
            if len(df_c) >= 60:
                return df_c
        except Exception:
            pass
    try:
        raw = ak.index_zh_daily_tx(symbol=index_symbol, start_date=start_date, end_date=end_date)
        if raw is not None and not raw.empty:
            df = raw.copy()
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            for col in ("open", "high", "low", "close", "volume", "amount"):
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
            try:
                df.to_parquet(cache_file, index=False)
            except Exception:
                pass
            return df
    except Exception:
        pass
    return pd.DataFrame()


def compute_market_regime_series(days: int = 500) -> pd.DataFrame:
    """
    基于沪深300 + 中证1000 构建逐日大盘牛熊温度序列（严格无未来函数）：
      - temp_score (0~100)
      - regime: BULLISH(积极进攻) / NEUTRAL(结构震荡) / WEAK(偏弱防守) / ICE_BOTTOM(冰点抄底)
      - 各策略对应的动态仓位系数 pos_scale_<strategy>
    """
    hs = fetch_index_daily_kline("sh000300", days=days)
    zz = fetch_index_daily_kline("sh000852", days=days)
    if hs.empty or len(hs) < 65:
        return pd.DataFrame()

    df = hs[["date", "close"]].rename(columns={"close": "hs300_close"}).copy()
    c = df["hs300_close"]
    df["hs300_ma20"] = c.rolling(20).mean()
    df["hs300_ma60"] = c.rolling(60).mean()
    df["hs300_bias20"] = (c / df["hs300_ma20"] - 1.0) * 100.0

    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df["hs300_rsi14"] = 100.0 - (100.0 / (1.0 + rs))

    if not zz.empty and len(zz) >= 30:
        zz_sub = zz[["date", "close"]].rename(columns={"close": "zz1000_close"}).copy()
        zz_sub["zz1000_ma20"] = zz_sub["zz1000_close"].rolling(20).mean()
        df = df.merge(zz_sub, on="date", how="left")
        df["zz1000_close"] = df["zz1000_close"].ffill()
        df["zz1000_ma20"] = df["zz1000_ma20"].ffill()
    else:
        df["zz1000_close"] = df["hs300_close"]
        df["zz1000_ma20"] = df["hs300_ma20"]

    score = np.zeros(len(df), dtype=float)
    score += np.where(df["hs300_close"] > df["hs300_ma20"], 30.0, 0.0)
    score += np.where(df["hs300_ma20"] > df["hs300_ma20"].shift(5), 15.0, 0.0)
    score += np.where(df["hs300_close"] > df["hs300_ma60"], 20.0, 0.0)
    score += np.where(df["hs300_ma20"] > df["hs300_ma60"], 10.0, 0.0)
    score += np.where(df["zz1000_close"] > df["zz1000_ma20"], 15.0, 0.0)
    score += np.where(df["hs300_rsi14"] >= 55.0, 10.0, np.where(df["hs300_rsi14"] >= 45.0, 5.0, 0.0))
    df["temp_score"] = np.round(np.clip(score, 0.0, 100.0), 1)

    is_ice = (df["temp_score"] < 45.0) & ((df["hs300_rsi14"] <= 35.0) | (df["hs300_bias20"] <= -4.5))
    df["regime"] = np.where(
        df["temp_score"] >= 70.0,
        "BULLISH",
        np.where(
            df["temp_score"] >= 45.0,
            "NEUTRAL",
            np.where(is_ice, "ICE_BOTTOM", "WEAK"),
        ),
    )
    label_map = {
        "BULLISH": "积极进攻（顺势全攻）",
        "NEUTRAL": "结构震荡（精选轮动）",
        "WEAK": "偏弱防守（收缩避险）",
        "ICE_BOTTOM": "冰点极值（抄底潜伏）",
    }
    df["regime_label"] = df["regime"].map(label_map)

    # 各策略在四档温度下的建议仓位系数 (0.0 表示建议暂停开新仓)
    df["pos_scale_ultrashort"] = df["regime"].map({"BULLISH": 1.0, "NEUTRAL": 0.75, "WEAK": 0.0, "ICE_BOTTOM": 0.25})
    df["pos_scale_breakout"] = df["regime"].map({"BULLISH": 1.0, "NEUTRAL": 0.75, "WEAK": 0.0, "ICE_BOTTOM": 0.0})
    df["pos_scale_relay"] = df["regime"].map({"BULLISH": 1.0, "NEUTRAL": 0.9, "WEAK": 0.4, "ICE_BOTTOM": 0.4})
    df["pos_scale_bottom"] = df["regime"].map({"BULLISH": 0.5, "NEUTRAL": 0.75, "WEAK": 0.4, "ICE_BOTTOM": 0.85})
    return df


def get_market_regime(days: int = 180) -> dict[str, Any]:
    """返回最新交易日的大盘牛熊温度计详情。"""
    df = compute_market_regime_series(days=days)
    if df.empty:
        return {
            "date": dt.date.today().strftime("%Y-%m-%d"),
            "temp_score": 55.0,
            "regime": "NEUTRAL",
            "regime_label": "结构震荡（指数拉取失败默认中性）",
            "hs300_close": None,
            "zz1000_close": None,
            "max_total_exposure_pct": 60,
            "strategy_scales": {"ultrashort": 0.75, "bottom": 0.75, "relay": 0.9, "breakout": 0.75},
            "advice": "大盘数据暂缺，默认保持 60% 以内稳健仓位。",
        }
    last = df.iloc[-1]
    reg = str(last["regime"])
    exp_map = {"BULLISH": 85, "NEUTRAL": 65, "WEAK": 35, "ICE_BOTTOM": 50}
    advice_map = {
        "BULLISH": "沪深300与中证1000处于多头共振区，建议主攻【强势突破 + 顺势中继 + 超短】。",
        "NEUTRAL": "市场呈结构性震荡轮动，建议主攻【顺势中继】与强风口【突破】，严控追高仓位。",
        "WEAK": "大盘位于中期均线下方偏弱运行，已自动收紧【超短】与【突破】开关，以控仓防守或高星级中继为主。",
        "ICE_BOTTOM": "大盘进入超跌冰点极值区，关闭追涨突破，优先开启【底部潜伏】分批低吸窗口。",
    }
    return {
        "date": str(last["date"]),
        "temp_score": float(last["temp_score"]),
        "regime": reg,
        "regime_label": str(last["regime_label"]),
        "hs300_close": round(float(last["hs300_close"]), 2),
        "hs300_ma20": round(float(last["hs300_ma20"]), 2) if pd.notna(last["hs300_ma20"]) else None,
        "hs300_ma60": round(float(last["hs300_ma60"]), 2) if pd.notna(last["hs300_ma60"]) else None,
        "hs300_rsi14": round(float(last["hs300_rsi14"]), 1) if pd.notna(last["hs300_rsi14"]) else None,
        "zz1000_close": round(float(last["zz1000_close"]), 2) if pd.notna(last["zz1000_close"]) else None,
        "zz1000_ma20": round(float(last["zz1000_ma20"]), 2) if pd.notna(last["zz1000_ma20"]) else None,
        "max_total_exposure_pct": exp_map.get(reg, 60),
        "strategy_scales": {
            "ultrashort": float(last["pos_scale_ultrashort"]),
            "bottom": float(last["pos_scale_bottom"]),
            "relay": float(last["pos_scale_relay"]),
            "breakout": float(last["pos_scale_breakout"]),
        },
        "advice": advice_map.get(reg, ""),
    }


def _score_items(items: list[IndicatorItem], weights: dict[str, float] | None = None) -> float:
    if not items:
        return 0.0
    wmap = weights or {}
    weighted_sum = 0.0
    w_total = 0.0
    for x in items:
        w = max(0.2, float(wmap.get(x.name, 1.0)))
        weighted_sum += x.score * w
        w_total += w
    if w_total <= 0:
        return 0.0
    return round(min(100.0, max(0.0, (weighted_sum / w_total) * 10.0)), 1)


def evaluate_wuba_stock(
    symbol_or_name: str,
    hot_ctx: dict[str, Any] | None = None,
    margin_map: dict[str, dict[str, float]] | None = None,
    include_fundamentals: bool = True,
) -> dict[str, Any]:
    """
    对单只 A 股执行完整的《雾吧组合》四大策略量化诊断，返回结构化评分与全部指标亮灯明细。
    """
    code, name = resolve_a_symbol(symbol_or_name)
    df_raw = fetch_a_daily_kline(code)
    if df_raw.empty or len(df_raw) < 65:
        raise ValueError(f"{code}({name}) 历史交易日不足 65 天，无法完成雾吧全指标评估")

    d = build_feature_frame(df_raw, code=code)
    last = d.iloc[-1]
    prev = d.iloc[-2]
    idx = len(d) - 1

    chip = estimate_chip_distribution(d, idx=idx, lookback=90)
    flow_df, flow_source = fetch_a_fund_flow(code, lookback=30)
    fund = fetch_a_fundamentals(code) if include_fundamentals else {
        "industry": "", "star_rating": 3.0, "star_reasons": ["快速扫描默认中性3星"], "total_mv_yi": None
    }

    if hot_ctx is None:
        hot_ctx = get_hot_sectors_context()
    if margin_map is None:
        margin_map = get_margin_snapshot()

    # 提取资金流指标（真实验证流优先，限流时无缝降级代理）
    super_pct = big_pct = small_pct = main_pct = 0.0
    flow_5d_sum = 0.0
    flow_in_days = 0
    if not flow_df.empty:
        tail5 = flow_df.tail(5)
        super_pct = safe_float(tail5.iloc[-1].get("超大单净流入-净占比")) or 0.0
        big_pct = safe_float(tail5.iloc[-1].get("大单净流入-净占比")) or 0.0
        small_pct = safe_float(tail5.iloc[-1].get("小单净流入-净占比")) or 0.0
        main_pct = safe_float(tail5.iloc[-1].get("主力净流入-净占比")) or 0.0
        main_series = flow_df["主力净流入-净额"].apply(safe_float).fillna(0.0)
        flow_5d_sum = float(main_series.tail(5).sum())
        for val in reversed(main_series.tolist()):
            if val > 0:
                flow_in_days += 1
            else:
                break
        flow_ma5_real = float(main_series.tail(5).mean())
        flow_ma20_real = float(main_series.tail(20).mean())
        flow_golden_cross = flow_ma5_real > flow_ma20_real and flow_ma5_real > 0
    else:
        proxy_now = safe_float(last["proxy_flow_pct"]) or 0.0
        super_pct = round(proxy_now * 0.55, 2)
        big_pct = round(proxy_now * 0.45, 2)
        main_pct = round(proxy_now, 2)
        small_pct = round(-proxy_now * 0.65, 2)
        flow_5d_sum = float(d["proxy_flow"].tail(5).sum())
        for val in reversed(d["proxy_flow"].tail(10).tolist()):
            if val > 0:
                flow_in_days += 1
            else:
                break
        flow_golden_cross = bool(last["flow_ma5"] > last["flow_ma20"] and last["flow_ma5"] > 0)

    # 两融数据
    rz_info = margin_map.get(code)
    amt_today = safe_float(last["amount"]) or 1.0
    rz_buy_ratio = (rz_info["rz_buy"] / amt_today * 100.0) if (rz_info and amt_today > 0) else None
    rz_net = rz_info["rz_net_buy"] if rz_info else None

    # 行业风口匹配
    ind_name = fund.get("industry", "")
    hot_list = hot_ctx.get("hot_industries", [])
    ind_stats = hot_ctx.get("industry_stats", {})
    is_hot_sector = False
    hot_desc = f"行业:{ind_name or '未知'}"
    for h_sec in hot_list:
        if ind_name and (ind_name in h_sec or h_sec in ind_name):
            is_hot_sector = True
            st = ind_stats.get(h_sec, {})
            hot_desc = f"强风口[{h_sec}] +{st.get('pct', 0):.2f}%"
            break
    if not is_hot_sector and name in hot_ctx.get("hot_leaders", []):
        is_hot_sector = True
        hot_desc = "同花顺行业领涨核心股"

    close_p = float(last["close"])
    pct_1d = float(last["pct_1d"] or 0.0)
    pct_5d = float(last["pct_5d"] or 0.0)
    pct_20d = float(last["pct_20d"] or 0.0)
    pct_60d = float(last["pct_60d"] or 0.0)
    vol_ratio = float(last["vol_ratio"] or 1.0)
    atr14 = float(last["atr14"] or close_p * 0.03)
    star = float(fund.get("star_rating", 3.0))
    profit_r = chip.get("profit_ratio", 50.0)
    upper_trap = chip.get("upper_trapped_pct", 30.0)
    conc_90 = chip.get("conc_90", 20.0)
    conc_70 = chip.get("conc_70", 15.0)
    w_up = bool(last["w_up"]) if pd.notna(last["w_up"]) else False
    day_up = bool(close_p > float(last["ma10"]) and last["dif"] > last["dea"])
    vol_max20 = float(last["vol_max20"] or 0.0)
    is_vol_king = bool(float(last["volume"]) >= vol_max20 * 0.95 or vol_ratio >= 1.8)
    dd_120 = float(last["drawdown_120"] or 0.0)

    # =========================================================================
    # 1. 超短策略 (Ultrashort) 10 项量化指标
    # =========================================================================
    ultrashort_items = [
        IndicatorItem("超级资金", super_pct >= 2.0, min(10.0, max(0.0, 5 + super_pct * 1.2)),
                      f"{super_pct:+.2f}%", "超大单净流入占比 ≥ 2% 为主力扫货"),
        IndicatorItem("大户资金", big_pct >= 1.5, min(10.0, max(0.0, 5 + big_pct * 1.2)),
                      f"{big_pct:+.2f}%", "大单净流入占比 ≥ 1.5% 协同做多"),
        IndicatorItem("散户资金", small_pct < 0, min(10.0, max(0.0, 5 - small_pct * 0.8)),
                      f"{small_pct:+.2f}%", "小单净流出(<0)代表散户交出筹码、主力承接"),
        IndicatorItem("融资资金", bool(rz_info and (rz_net or 0) > 0 and (rz_buy_ratio or 0) >= 6.0),
                      8.5 if (rz_info and (rz_net or 0) > 0) else (5.0 if rz_info is None else 2.5),
                      f"占成交{rz_buy_ratio:.1f}%" if rz_buy_ratio is not None else "非两融标的",
                      "两融标的融资净买入且占比≥6%加分"),
        IndicatorItem("筹码结构", profit_r >= 60.0 and upper_trap <= 28.0,
                      min(10.0, profit_r / 10.0),
                      f"获利{profit_r:.1f}%/套牢{upper_trap:.1f}%", "获利盘≥60%且上方阻力轻"),
        IndicatorItem("资金造势", flow_in_days >= 2 or (flow_5d_sum > 0 and main_pct > 2.0),
                      min(10.0, 4.0 + flow_in_days * 2.0),
                      f"连入{flow_in_days}日", "连续多日资金净流入形成造势"),
        IndicatorItem("资金金叉", flow_golden_cross, 9.0 if flow_golden_cross else 3.0,
                      "金叉向上" if flow_golden_cross else "未金叉", "5日资金流上穿20日资金流"),
        IndicatorItem("周期共振", day_up and w_up, 9.5 if (day_up and w_up) else (5.5 if day_up else 2.0),
                      "日周共振" if (day_up and w_up) else ("日多周震荡" if day_up else "未共振"),
                      "日线MACD/MA10与周线趋势同步向上"),
        IndicatorItem("量王叠现", is_vol_king and pct_1d > 0, 9.5 if (is_vol_king and pct_1d > 0) else 3.0,
                      f"量比{vol_ratio:.2f}", "放量接近20日天量或量比≥1.8收阳"),
        IndicatorItem("基本面星级", star >= 2.5, min(10.0, star * 2.0),
                      f"{star:.1f}星", "；".join(fund.get("star_reasons", [])[:2])),
    ]

    # =========================================================================
    # 2. 底部潜伏策略 (Bottom) 10 项量化指标
    # =========================================================================
    rsi14 = float(last["rsi14"] or 50.0)
    rsi_min10 = float(d["rsi14"].tail(10).min() or 50.0)
    kdj_cross = bool(last["kdj_k"] > last["kdj_d"] and prev["kdj_k"] <= prev["kdj_d"] and last["kdj_k"] < 40)
    kdj_low_ok = bool(last["kdj_k"] > last["kdj_d"] and d["kdj_j"].tail(5).min() < 20)
    # 极区堆量：近期5日均量高于20日均量且近20日处于相对低位区间
    pile_vol = bool(last["vol_ma5"] >= last["vol_ma20"] * 1.15 and dd_120 <= -18.0)
    # 资金潜龙：近10日价格涨幅不大但OBV已站上其10日均线并抬升
    obv_up = bool(d["obv"].iloc[-1] > d["obv"].tail(15).mean() and abs(pct_20d) <= 12.0)
    # 冰谷火焰：近5日曾触及或跌破布林下轨后收阳反包
    ice_flame = bool((d["low"].tail(5) <= d["boll_lower"].tail(5) * 1.01).any() and pct_1d > 0.5)
    # 锅底右侧：站上MA5/MA10且MA5拐头向上
    pot_right = bool(close_p > float(last["ma5"]) and float(last["ma5"]) > float(prev["ma5"]) and dd_120 <= -15.0)
    # 冲量变速：近3日量比呈阶梯放大
    vol_accel = bool(1.15 <= vol_ratio <= 2.8 and float(last["volume"]) > float(prev["volume"]))

    bottom_items = [
        IndicatorItem("深跌VIP", -65.0 <= dd_120 <= -22.0,
                      9.5 if (-60 <= dd_120 <= -25) else (6.0 if dd_120 <= -15 else 1.5),
                      f"回撤{dd_120:.1f}%", "距120日高点深跌22%~65%进入价值潜伏区"),
        IndicatorItem("趋势顶底", rsi_min10 <= 36.0, 9.0 if rsi_min10 <= 32 else (7.0 if rsi_min10 <= 40 else 2.5),
                      f"RSI最低{rsi_min10:.1f}", "RSI进入极低超卖区形成底部钝化/背离"),
        IndicatorItem("极区堆量阿尔法", pile_vol, 9.0 if pile_vol else 3.0,
                      f"5/20量比{(last['vol_ma5']/max(last['vol_ma20'],1)):.2f}", "低位区间连续温和放量吸筹"),
        IndicatorItem("资金潜龙", obv_up, 8.8 if obv_up else 3.0,
                      "OBV抬升" if obv_up else "未显现", "股价横盘但能量潮悄然上行"),
        IndicatorItem("海底寻龙", kdj_cross or kdj_low_ok, 9.0 if kdj_cross else (7.0 if kdj_low_ok else 2.5),
                      f"K:{last['kdj_k']:.1f}/J:{last['kdj_j']:.1f}", "KDJ低位(<20)拐头金叉"),
        IndicatorItem("冰谷火焰", ice_flame, 9.0 if ice_flame else 2.5,
                      "下轨反包" if ice_flame else "未触发", "跌至布林下轨极寒区后放量收阳反转"),
        IndicatorItem("锅底右侧", pot_right, 9.0 if pot_right else 3.0,
                      "站上MA5拐头" if pot_right else "仍在左侧", "脱离锅底站稳短均线"),
        IndicatorItem("冲量变速", vol_accel, 8.5 if vol_accel else 3.5,
                      f"量比{vol_ratio:.2f}", "缩量见底后温和放量变速启动"),
        IndicatorItem("筹码集中度", conc_90 <= 16.0 or conc_70 <= 11.0,
                      min(10.0, max(2.0, 12.0 - conc_70 * 0.5)),
                      f"90%:{conc_90:.1f}%/70%:{conc_70:.1f}%", "底部筹码峰高度锁仓集中"),
        IndicatorItem("基本面星级", star >= 3.0, min(10.0, star * 2.0),
                      f"{star:.1f}星", "底部潜伏必须具备≥3星基本面安全垫"),
    ]

    # =========================================================================
    # 3. 顺势中继策略 (Relay) 11 项量化指标
    # =========================================================================
    tail15 = d.tail(15)
    up_vol = float(tail15.loc[tail15["pct_1d"] > 0, "volume"].mean() or 0)
    dn_vol = float(tail15.loc[tail15["pct_1d"] < 0, "volume"].mean() or 1)
    vol_health = up_vol / max(dn_vol, 1.0)
    tv_20 = float(d["turnover"].tail(20).mean() or 3.0)
    yang_ratio_15 = float((tail15["pct_1d"] > 0).mean() * 100.0)
    ma_order = bool(float(last["ma10"]) > float(last["ma20"]) > float(last["ma60"]))
    long_wave = bool(float(last["ma20"]) > float(last["ma60"]) and close_p > float(last["ma20"]) * 0.98)
    # 黄金回踩：近5日最低点回踩至MA10或MA20附近(±2.5%)后今日止跌收阳且前期缩量
    near_ma = abs(float(d["low"].tail(4).min()) - float(last["ma20"])) / float(last["ma20"]) <= 0.035 or \
              abs(float(d["low"].tail(4).min()) - float(last["ma10"])) / float(last["ma10"]) <= 0.025
    gold_pullback = bool(long_wave and near_ma and pct_1d >= 0 and pct_20d > 2.0)

    relay_items = [
        IndicatorItem("资金博弈", vol_health >= 1.15 and flow_5d_sum > 0, 8.8 if vol_health >= 1.15 else 3.5,
                      f"阳/阴量比{vol_health:.2f}", "上涨放量、回调缩量的健康主力控盘"),
        IndicatorItem("伏击活跃", 1.8 <= tv_20 <= 12.0, 8.5 if (2.0 <= tv_20 <= 10.0) else 4.5,
                      f"20日均换手{tv_20:.2f}%", "换手温和活跃，资金持续驻守"),
        IndicatorItem("小步上扬", yang_ratio_15 >= 53.0 and pct_20d > 0, 8.8 if yang_ratio_15 >= 55 else 4.0,
                      f"15日阳线率{yang_ratio_15:.0f}%", "碎步阳线稳步推高重心"),
        IndicatorItem("长波中继", long_wave, 9.0 if long_wave else 2.5,
                      "多头通道" if long_wave else "未成多头", "MA20>MA60中期趋势通道完好"),
        IndicatorItem("龙腾四海", pct_60d >= 8.0 and pct_20d >= 0.0, 8.8 if (pct_60d >= 8 and pct_20d >= 0) else 3.5,
                      f"60日{pct_60d:+.1f}%", "中期强势主升趋势延续"),
        IndicatorItem("大单比率", big_pct > 0 or main_pct > 0, 8.5 if (big_pct > 0 or main_pct > 0) else 3.0,
                      f"大单{big_pct:+.2f}%", "中继平台大单净流入护盘"),
        IndicatorItem("筹码结构", 55.0 <= profit_r <= 92.0 and conc_70 <= 15.0,
                      8.8 if (55 <= profit_r <= 92) else 4.0,
                      f"获利{profit_r:.1f}%", "筹码锁定良好、获利盘不浮躁"),
        IndicatorItem("基本面星级", star >= 3.0, min(10.0, star * 2.0),
                      f"{star:.1f}星", "顺势中继偏好绩优成长基本面"),
        IndicatorItem("按步就班", ma_order, 9.0 if ma_order else 3.0,
                      "MA10>20>60" if ma_order else "均线未顺排", "均线系统井然有序多头排列"),
        IndicatorItem("黄金回踩", gold_pullback, 9.5 if gold_pullback else 3.0,
                      "回踩企稳" if gold_pullback else "未至回踩买点", "缩量回踩10/20日均线后收阳重启"),
        IndicatorItem("周线上摆", w_up, 9.5 if w_up else 2.5,
                      "周线向上" if w_up else "周线承压", "周线MA5/MA10及周MACD维持上摆"),
    ]

    # =========================================================================
    # 4. 强势突破策略 (Breakout) 13 项量化指标
    # =========================================================================
    high20_prev = float(last["high_20_prev"] or close_p)
    high60_prev = float(last["high_60_prev"] or close_p)
    stage_new_high = bool(close_p > high20_prev)
    big_yang_th = float(last["big_yang_thresh"])
    big_yang = bool(pct_1d >= big_yang_th and float(last["body_pct"] or 0) >= big_yang_th * 0.7)
    # 三步擒龙：近15天内出现过前期放量阳线、中间缩量回踩、今日再放量阳线
    prev_15 = d.iloc[-16:-2]
    had_first_wave = bool((prev_15["pct_1d"] >= 3.5).any())
    had_shakeout = bool((prev_15["vol_ratio"] < 0.9).any())
    three_step = bool(had_first_wave and had_shakeout and pct_1d >= 3.0 and vol_ratio >= 1.3)
    # 蹦极新生：此前10日曾位于MA20下方或贴近MA20，今日长阳一举穿过多条均线
    was_below_ma = bool((d["close"].iloc[-10:-1] < d["ma20"].iloc[-10:-1] * 1.01).any())
    bungee = bool(was_below_ma and close_p > max(float(last["ma5"]), float(last["ma10"]), float(last["ma20"])) and pct_1d >= big_yang_th * 0.8)
    strong_shape = bool(close_p > float(last["ma5"]) > float(last["ma10"]) > float(last["ma20"]))
    re_strength = bool(pct_5d >= 6.0 and pct_1d > 2.0 and close_p >= float(last["boll_upper"]) * 0.97)
    dragon_up = bool(pct_5d >= 8.0 and pct_20d >= 10.0)

    breakout_items = [
        IndicatorItem("超级资金", super_pct >= 2.5, min(10.0, max(0.0, 5 + super_pct * 1.2)),
                      f"{super_pct:+.2f}%", "超大单资金主动扫货突破"),
        IndicatorItem("资金金叉", flow_golden_cross, 9.0 if flow_golden_cross else 3.0,
                      "金叉" if flow_golden_cross else "未金叉", "短期资金线上穿中期资金线"),
        IndicatorItem("资金造势", flow_in_days >= 2 or flow_5d_sum > 0, 8.8 if flow_in_days >= 2 else 3.5,
                      f"连入{flow_in_days}日", "资金连续净流入推升势能"),
        IndicatorItem("强风口", is_hot_sector, 9.5 if is_hot_sector else 3.5,
                      hot_desc, "处于同花顺行业涨幅/资金净流入前25%风口"),
        IndicatorItem("三步擒龙", three_step, 9.2 if three_step else 3.0,
                      "三段共振" if three_step else "未成型", "放量首波->缩量洗盘->再次放量启动"),
        IndicatorItem("阶段新高", stage_new_high, 9.5 if close_p > high60_prev else (8.5 if stage_new_high else 2.5),
                      "突破60日新高" if close_p > high60_prev else ("突破20日新高" if stage_new_high else "未创新高"),
                      "有效突破前期箱体压力位"),
        IndicatorItem("形态走强", strong_shape, 9.0 if strong_shape else 3.0,
                      "标准多头" if strong_shape else "均线未顺", "收盘站稳全均线且多头发散"),
        IndicatorItem("强势再起", re_strength, 8.8 if re_strength else 3.0,
                      f"5日{pct_5d:+.1f}%", "强势沿布林上轨再次加速"),
        IndicatorItem("大阳起势", big_yang, 9.5 if big_yang else 2.5,
                      f"涨{pct_1d:+.2f}%", f"实体大阳线(≥{big_yang_th:.1f}%)确立突破"),
        IndicatorItem("大单推升", vol_ratio >= 1.6 and main_pct > 1.5, 9.0 if (vol_ratio >= 1.6 and main_pct > 1.5) else 3.5,
                      f"量比{vol_ratio:.2f}", "放量配合主力净买拉升"),
        IndicatorItem("强龙起势", dragon_up, 8.8 if dragon_up else 3.0,
                      f"20日{pct_20d:+.1f}%", "中期强势龙头领涨动能"),
        IndicatorItem("量王叠现", is_vol_king and pct_1d > 0, 9.2 if (is_vol_king and pct_1d > 0) else 3.0,
                      f"量比{vol_ratio:.2f}", "突破配合阶段天量"),
        IndicatorItem("蹦极新生", bungee, 9.0 if bungee else 3.0,
                      "一阳穿多线" if bungee else "非反包突破", "洗盘后长阳一举收复多条核心均线"),
    ]

    strategy_map = {
        "ultrashort": ultrashort_items,
        "bottom": bottom_items,
        "relay": relay_items,
        "breakout": breakout_items,
    }
    weights_all = load_strategy_weights()

    scores: dict[str, Any] = {}
    best_key = "relay"
    best_score = -1.0
    for skey, items in strategy_map.items():
        sc = _score_items(items, weights_all.get(skey))
        trig = [x.name for x in items if x.triggered]
        scores[skey] = {
            "strategy_name": STRATEGY_META[skey]["name"],
            "score": sc,
            "triggered_count": len(trig),
            "total_count": len(items),
            "triggered_names": trig,
            "items": [asdict(x) for x in items],
        }
        if sc > best_score:
            best_score = sc
            best_key = skey

    # 结合 profile/investor_profile.md 风控红线生成买点/止损/仓位建议
    meta = STRATEGY_META[best_key]
    stop_dist = atr14 * meta["stop_atr_mult"]
    # 控制硬止损幅度在 [3.5%, 10%] 合理波段范围
    stop_pct = min(0.10, max(0.035, stop_dist / close_p))
    stop_price = round(close_p * (1.0 - stop_pct), 2)
    entry_low = round(max(stop_price * 1.015, close_p * 0.98), 2)
    entry_high = round(close_p * 1.012, 2)
    risk_per_share = close_p - stop_price
    tp1 = round(close_p + risk_per_share * meta["target_rr"][0], 2)
    tp2 = round(close_p + risk_per_share * meta["target_rr"][1], 2)
    rr_ratio = round((tp1 - close_p) / max(risk_per_share, 0.01), 2)

    # 单笔最大容忍净值回撤 <= 2.5% -> 最大仓位% = 2.5% / stop_pct，且上限 <= 20%
    max_pos_pct = min(20.0, round(2.5 / stop_pct, 1))
    # 根据策略得分微调建议仓位
    rec_pos_pct = round(max_pos_pct * min(1.0, max(0.4, best_score / 80.0)), 1)

    return {
        "code": code,
        "name": name,
        "trade_date": str(last["date"]),
        "close": round(close_p, 2),
        "pct_1d": round(pct_1d, 2),
        "pct_5d": round(pct_5d, 2),
        "pct_20d": round(pct_20d, 2),
        "pct_60d": round(pct_60d, 2),
        "drawdown_120": round(dd_120, 2),
        "vol_ratio": round(vol_ratio, 2),
        "turnover_pct": round(float(last["turnover"]), 2) if pd.notna(last["turnover"]) else None,
        "atr14": round(atr14, 3),
        "is_20pct_board": is_20pct_board(code),
        "is_limit_up_locked": bool(last["is_limit_up_locked"]),
        "fund_flow_source": flow_source,
        "fund_flow": {
            "super_pct": super_pct,
            "big_pct": big_pct,
            "small_pct": small_pct,
            "main_pct": main_pct,
            "flow_in_days": flow_in_days,
        },
        "chip": chip,
        "fundamentals": fund,
        "sector_hot": is_hot_sector,
        "sector_desc": hot_desc,
        "weekly_up": w_up,
        "best_strategy": best_key,
        "best_strategy_name": meta["name"],
        "best_score": best_score,
        "strategies": scores,
        "trade_plan": {
            "entry_zone": f"{entry_low} ~ {entry_high}",
            "stop_loss": stop_price,
            "stop_loss_pct": round(stop_pct * 100, 2),
            "target_1": tp1,
            "target_2": tp2,
            "rr_ratio": rr_ratio,
            "max_pos_pct": max_pos_pct,
            "rec_pos_pct": rec_pos_pct,
            "hold_days": f"{meta['hold_days'][0]}~{meta['hold_days'][1]}个交易日",
        },
        "recent_kline": [
            {
                "date": str(r["date"]),
                "open": round(float(r["open"]), 2),
                "high": round(float(r["high"]), 2),
                "low": round(float(r["low"]), 2),
                "close": round(float(r["close"]), 2),
                "volume": float(r["volume"]),
            }
            for _, r in d.tail(60).iterrows()
        ],
    }
