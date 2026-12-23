"""Comprehensive Asset-Class-Aware Fundamental Analysis & News Sentiment Engine."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# Curated financial headline sentiment lexicon
_BULLISH_WORDS = {
    "beat", "beats", "surge", "surges", "soar", "soars", "rally", "rallies", "jump", "jumps",
    "gain", "gains", "bullish", "upgrade", "upgraded", "outperform", "buy", "record", "growth",
    "strong", "profit", "profits", "breakout", "expansion", "raised", "boost", "boosts",
    "approval", "approved", "partnership", "adoption", "inflow", "inflows", "optimistic",
    "positive", "rebound", "boom", "accelerate", "accelerating", "dividend", "buyback",
}
_BEARISH_WORDS = {
    "miss", "misses", "drop", "drops", "plunge", "plunges", "crash", "fall", "falls", "slump",
    "bearish", "downgrade", "downgraded", "underperform", "sell", "loss", "losses", "decline",
    "weak", "cut", "cuts", "warning", "lawsuit", "probe", "investigation", "sec", "fine",
    "delay", "delayed", "recall", "layoff", "layoffs", "debt", "default", "bankruptcy",
    "outflow", "outflows", "inflation", "recession", "tariff", "tariffs", "hack", "exploit",
}


def _sf(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _r(val: Optional[float], digits: int = 2) -> Optional[float]:
    return round(val, digits) if val is not None else None


def score_news_sentiment(news: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Score headline sentiment using financial lexicon in [-100, +100]."""
    if not news:
        return {"score": 0.0, "label": "Neutral", "bullish": 0, "bearish": 0, "neutral": 0, "items": []}

    bull_cnt = bear_cnt = neut_cnt = 0
    scored_items: List[Dict[str, Any]] = []
    total = 0.0
    for item in news:
        title = str(item.get("title", ""))
        tokens = set(re.findall(r"[a-z]+", title.lower()))
        pos = len(tokens & _BULLISH_WORDS)
        neg = len(tokens & _BEARISH_WORDS)
        if pos > neg:
            sent = "bullish"
            s_val = min(1.0, (pos - neg) * 0.5)
            bull_cnt += 1
        elif neg > pos:
            sent = "bearish"
            s_val = max(-1.0, (pos - neg) * 0.5)
            bear_cnt += 1
        else:
            sent = "neutral"
            s_val = 0.0
            neut_cnt += 1
        total += s_val
        scored_items.append({**item, "sentiment": sent})

    avg = (total / len(news)) * 100.0
    score = max(-100.0, min(100.0, avg * 1.6))
    label = "Bullish" if score >= 20 else ("Bearish" if score <= -20 else "Neutral")
    return {
        "score": round(score, 1),
        "label": label,
        "bullish": bull_cnt,
        "bearish": bear_cnt,
        "neutral": neut_cnt,
        "items": scored_items[:8],
    }


def _score_equity_fundamentals(
    info: Dict[str, Any], df: pd.DataFrame, price: float, sentiment: Dict[str, Any]
) -> Dict[str, Any]:
    reasons: List[str] = []

    # ---- Valuation ----
    pe = _sf(info.get("trailingPE"))
    fpe = _sf(info.get("forwardPE"))
    peg = _sf(info.get("pegRatio"))
    pb = _sf(info.get("priceToBook"))
    ps = _sf(info.get("priceToSalesTrailing12Months"))
    ev_ebitda = _sf(info.get("enterpriseToEbitda"))
    ev_rev = _sf(info.get("enterpriseToRevenue"))
    mcap = _sf(info.get("marketCap"))
    fcf = _sf(info.get("freeCashflow"))
    fcf_yield = (fcf / mcap * 100.0) if (fcf is not None and mcap and mcap > 0) else None

    val_pts = 0.0
    val_cnt = 0
    if fpe is not None and fpe > 0:
        val_cnt += 1
        if fpe < 15:
            val_pts += 35
            reasons.append(f"Attractive forward P/E ({fpe:.1f}x)")
        elif fpe < 24:
            val_pts += 15
        elif fpe < 35:
            val_pts += 0
        else:
            val_pts -= 22
            reasons.append(f"Rich forward P/E valuation ({fpe:.1f}x)")
    if peg is not None and peg > 0:
        val_cnt += 1
        if peg < 1.0:
            val_pts += 35
            reasons.append(f"Undervalued relative to growth (PEG {peg:.2f})")
        elif peg < 1.8:
            val_pts += 15
        elif peg > 3.0:
            val_pts -= 25
            reasons.append(f"Expensive PEG ratio ({peg:.2f})")
    if ev_ebitda is not None and ev_ebitda > 0:
        val_cnt += 1
        if ev_ebitda < 12:
            val_pts += 25
        elif ev_ebitda < 20:
            val_pts += 8
        elif ev_ebitda > 35:
            val_pts -= 20
    if fcf_yield is not None:
        val_cnt += 1
        if fcf_yield > 5.0:
            val_pts += 25
            reasons.append(f"Strong Free Cash Flow yield ({fcf_yield:.1f}%)")
        elif fcf_yield > 2.0:
            val_pts += 10
        elif fcf_yield < 0:
            val_pts -= 25
            reasons.append("Negative Free Cash Flow")
    if pb is not None and pb > 0:
        val_cnt += 1
        if pb < 2.0:
            val_pts += 15
        elif pb > 20.0:
            val_pts -= 10
    val_score = max(-100.0, min(100.0, val_pts * (1.2 if val_cnt else 0)))

    # ---- Profitability ----
    gm = _sf(info.get("grossMargins"))
    om = _sf(info.get("operatingMargins"))
    pm = _sf(info.get("profitMargins"))
    roe = _sf(info.get("returnOnEquity"))
    roa = _sf(info.get("returnOnAssets"))

    prof_pts = 0.0
    if gm is not None and gm > 0:
        prof_pts += 22 if gm > 0.50 else (10 if gm > 0.30 else (-10 if gm < 0.15 else 0))
    if om is not None:
        if om > 0.25:
            prof_pts += 25
            reasons.append(f"High operating margin ({om*100:.1f}%)")
        elif om > 0.12:
            prof_pts += 12
        elif om < 0:
            prof_pts -= 30
            reasons.append(f"Negative operating margin ({om*100:.1f}%)")
    if pm is not None:
        prof_pts += 20 if pm > 0.20 else (10 if pm > 0.08 else (-22 if pm < 0 else 0))
    if roe is not None:
        if roe > 0.20:
            prof_pts += 25
            reasons.append(f"Strong ROE ({roe*100:.1f}%)")
        elif roe > 0.10:
            prof_pts += 10
        elif roe < 0:
            prof_pts -= 25
    if roa is not None:
        prof_pts += 12 if roa > 0.10 else (5 if roa > 0.04 else (-10 if roa < 0 else 0))
    prof_score = max(-100.0, min(100.0, prof_pts))

    # ---- Growth ----
    rg = _sf(info.get("revenueGrowth"))
    eg = _sf(info.get("earningsGrowth"))
    growth_pts = 0.0
    if rg is not None:
        if rg > 0.20:
            growth_pts += 40
            reasons.append(f"Rapid YoY revenue growth (+{rg*100:.1f}%)")
        elif rg > 0.08:
            growth_pts += 20
        elif rg < 0:
            growth_pts -= 28
            reasons.append(f"Contracting revenue ({rg*100:.1f}% YoY)")
    if eg is not None:
        if eg > 0.25:
            growth_pts += 40
            reasons.append(f"Accelerating earnings growth (+{eg*100:.1f}%)")
        elif eg > 0.08:
            growth_pts += 18
        elif eg < -0.10:
            growth_pts -= 30
            reasons.append(f"Falling earnings ({eg*100:.1f}% YoY)")
    growth_score = max(-100.0, min(100.0, growth_pts))

    # ---- Financial Health & Balance Sheet ----
    de = _sf(info.get("debtToEquity"))  # Yahoo reports as % (e.g. 50 = 0.5x)
    cr = _sf(info.get("currentRatio"))
    qr = _sf(info.get("quickRatio"))
    health_pts = 0.0
    if de is not None:
        if de < 40:
            health_pts += 32
            reasons.append(f"Conservative balance sheet (D/E {de:.0f}%)")
        elif de < 100:
            health_pts += 12
        elif de > 200:
            health_pts -= 30
            reasons.append(f"High leverage risk (D/E {de:.0f}%)")
    if cr is not None:
        if cr > 1.8:
            health_pts += 26
        elif cr > 1.1:
            health_pts += 10
        elif cr < 0.85:
            health_pts -= 22
    if qr is not None:
        if qr > 1.2:
            health_pts += 15
        elif qr < 0.6:
            health_pts -= 12
    if fcf is not None:
        health_pts += 20 if fcf > 0 else -25
    health_score = max(-100.0, min(100.0, health_pts))

    # ---- Analyst Consensus, Dividends & Sentiment ----
    target_mean = _sf(info.get("targetMeanPrice"))
    target_upside = ((target_mean / price) - 1.0) * 100.0 if (target_mean and price > 0) else None
    rec_key = str(info.get("recommendationKey") or "none").lower().replace("_", " ").title()
    rec_mean = _sf(info.get("recommendationMean"))  # 1 = Strong Buy, 5 = Sell
    div_yield = _sf(info.get("dividendYield"))
    # Normalize dividend yield if Yahoo returns e.g. 0.44 for 0.44% or 0.0044
    div_pct = (div_yield * 100.0) if (div_yield is not None and div_yield < 0.20) else div_yield
    payout = _sf(info.get("payoutRatio"))
    beta = _sf(info.get("beta"))
    short_pct = _sf(info.get("shortPercentOfFloat"))
    w52_high = _sf(info.get("fiftyTwoWeekHigh")) or (float(df["High"].max()) if not df.empty else price)
    w52_low = _sf(info.get("fiftyTwoWeekLow")) or (float(df["Low"].min()) if not df.empty else price)

    sent_pts = sentiment["score"] * 0.35
    if target_upside is not None:
        if target_upside > 18:
            sent_pts += 35
            reasons.append(f"Analyst target implies +{target_upside:.1f}% upside")
        elif target_upside > 7:
            sent_pts += 18
        elif target_upside < -5:
            sent_pts -= 28
            reasons.append(f"Trading above analyst target ({target_upside:.1f}%)")
    if rec_mean is not None:
        if rec_mean <= 1.8:
            sent_pts += 22
        elif rec_mean <= 2.4:
            sent_pts += 10
        elif rec_mean >= 3.5:
            sent_pts -= 25
    if short_pct is not None and short_pct > 0.12:
        sent_pts -= 12
        reasons.append(f"Elevated short interest ({short_pct*100:.1f}% of float)")
    sent_score = max(-100.0, min(100.0, sent_pts))

    composite = (
        0.24 * val_score
        + 0.24 * prof_score
        + 0.22 * growth_score
        + 0.15 * health_score
        + 0.15 * sent_score
    )
    composite = round(max(-100.0, min(100.0, composite)), 1)

    return {
        "score": composite,
        "rating": _rating_from_score(composite),
        "asset_class": "equity",
        "sector": info.get("sector") or "Unknown",
        "industry": info.get("industry") or "Unknown",
        "sub_scores": {
            "valuation": round(val_score, 1),
            "profitability": round(prof_score, 1),
            "growth": round(growth_score, 1),
            "health": round(health_score, 1),
            "sentiment": round(sent_score, 1),
        },
        "reasons": reasons[:8],
        "metrics": {
            "Valuation": [
                {"label": "Market Cap", "value": _fmt_big(mcap)},
                {"label": "Trailing P/E", "value": _fmt_x(pe)},
                {"label": "Forward P/E", "value": _fmt_x(fpe)},
                {"label": "PEG Ratio", "value": _fmt_num(peg)},
                {"label": "Price / Book", "value": _fmt_x(pb)},
                {"label": "Price / Sales", "value": _fmt_x(ps)},
                {"label": "EV / EBITDA", "value": _fmt_x(ev_ebitda)},
                {"label": "EV / Revenue", "value": _fmt_x(ev_rev)},
                {"label": "FCF Yield", "value": _fmt_pct_raw(fcf_yield)},
            ],
            "Profitability": [
                {"label": "Gross Margin", "value": _fmt_pct(gm)},
                {"label": "Operating Margin", "value": _fmt_pct(om)},
                {"label": "Net Profit Margin", "value": _fmt_pct(pm)},
                {"label": "ROE", "value": _fmt_pct(roe)},
                {"label": "ROA", "value": _fmt_pct(roa)},
            ],
            "Growth & Health": [
                {"label": "Revenue Growth (YoY)", "value": _fmt_pct(rg)},
                {"label": "Earnings Growth (YoY)", "value": _fmt_pct(eg)},
                {"label": "Free Cash Flow", "value": _fmt_big(fcf)},
                {"label": "Debt / Equity", "value": f"{de:.0f}%" if de is not None else "N/A"},
                {"label": "Current Ratio", "value": _fmt_num(cr)},
                {"label": "Quick Ratio", "value": _fmt_num(qr)},
            ],
            "Consensus & Risk": [
                {"label": "Analyst Rating", "value": rec_key},
                {"label": "Target Price", "value": f"${target_mean:.2f}" if target_mean else "N/A"},
                {"label": "Target Upside", "value": _fmt_pct_raw(target_upside, signed=True)},
                {"label": "Dividend Yield", "value": _fmt_pct_raw(div_pct)},
                {"label": "Payout Ratio", "value": _fmt_pct(payout)},
                {"label": "Beta", "value": _fmt_num(beta)},
                {"label": "Short % Float", "value": _fmt_pct(short_pct)},
                {"label": "52W High / Low", "value": f"${w52_high:.2f} / ${w52_low:.2f}"},
            ],
        },
        "target_price": _r(target_mean),
        "target_upside_pct": _r(target_upside),
        "news_sentiment": sentiment,
    }


def _score_crypto_fundamentals(
    info: Dict[str, Any], df: pd.DataFrame, price: float, sentiment: Dict[str, Any]
) -> Dict[str, Any]:
    reasons: List[str] = []
    mcap = _sf(info.get("marketCap"))
    vol_24h = _sf(info.get("volume24Hr")) or _sf(info.get("volume24h")) or _sf(info.get("regularMarketVolume"))
    supply = _sf(info.get("circulatingSupply"))
    close = df["Close"] if not df.empty else pd.Series([price])

    r7 = (price / float(close.iloc[-8]) - 1.0) * 100.0 if len(close) >= 8 else 0.0
    r30 = (price / float(close.iloc[-31]) - 1.0) * 100.0 if len(close) >= 31 else 0.0
    r90 = (price / float(close.iloc[-91]) - 1.0) * 100.0 if len(close) >= 91 else r30
    high_52w = float(df["High"].max()) if not df.empty else price
    dd_52w = (price / max(high_52w, 1e-9) - 1.0) * 100.0
    log_ret = np.log(close / close.shift(1)).dropna()
    ann_vol = float(log_ret.tail(30).std() * math.sqrt(365) * 100.0) if len(log_ret) >= 5 else 60.0
    ann_ret = float(log_ret.tail(90).mean() * 365 * 100.0) if len(log_ret) >= 10 else 0.0
    sharpe = ann_ret / max(ann_vol, 1.0)

    vol_mcap = (vol_24h / mcap * 100.0) if (vol_24h and mcap and mcap > 0) else None

    score = 0.0
    if mcap and mcap > 100e9:
        score += 22
        reasons.append(f"Blue-chip crypto market cap ({_fmt_big(mcap)})")
    elif mcap and mcap > 15e9:
        score += 12
    else:
        score -= 5

    if vol_mcap is not None:
        if 2.0 <= vol_mcap <= 18.0:
            score += 15
            reasons.append(f"Healthy liquidity turnover ({vol_mcap:.1f}% Vol/MCap)")
        elif vol_mcap > 25:
            score -= 5

    if r30 > 12:
        score += 25
        reasons.append(f"Strong 30D network momentum (+{r30:.1f}%)")
    elif r30 < -15:
        score -= 22
        reasons.append(f"Weak 30D momentum ({r30:.1f}%)")

    if sharpe > 1.2:
        score += 22
        reasons.append(f"Strong risk-adjusted return (Sharpe {sharpe:.2f})")
    elif sharpe < -0.5:
        score -= 20

    if dd_52w < -45:
        score -= 10
        reasons.append(f"Deep drawdown from 52W high ({dd_52w:.1f}%)")
    elif dd_52w > -15:
        score += 10

    score += sentiment["score"] * 0.25
    score = round(max(-100.0, min(100.0, score)), 1)

    return {
        "score": score,
        "rating": _rating_from_score(score),
        "asset_class": "crypto",
        "sector": "Digital Assets",
        "industry": "Cryptocurrency",
        "sub_scores": {
            "valuation": round(15 if (mcap or 0) > 100e9 else 0, 1),
            "profitability": round(max(-100, min(100, sharpe * 35)), 1),
            "growth": round(max(-100, min(100, r30 * 2.0)), 1),
            "health": round(max(-100, min(100, 100 - ann_vol)), 1),
            "sentiment": sentiment["score"],
        },
        "reasons": reasons[:8],
        "metrics": {
            "Network & Valuation": [
                {"label": "Market Cap", "value": _fmt_big(mcap)},
                {"label": "24H Volume", "value": _fmt_big(vol_24h)},
                {"label": "Vol / Market Cap", "value": _fmt_pct_raw(vol_mcap)},
                {"label": "Circulating Supply", "value": _fmt_big(supply, prefix="")},
            ],
            "Performance & Risk": [
                {"label": "7D Return", "value": _fmt_pct_raw(r7, signed=True)},
                {"label": "30D Return", "value": _fmt_pct_raw(r30, signed=True)},
                {"label": "90D Return", "value": _fmt_pct_raw(r90, signed=True)},
                {"label": "Drawdown vs 52W High", "value": _fmt_pct_raw(dd_52w, signed=True)},
                {"label": "Annualized Vol (30D)", "value": _fmt_pct_raw(ann_vol)},
                {"label": "Sharpe Proxy (90D)", "value": f"{sharpe:.2f}"},
            ],
        },
        "news_sentiment": sentiment,
    }


def _score_etf_fundamentals(
    info: Dict[str, Any], df: pd.DataFrame, price: float, sentiment: Dict[str, Any]
) -> Dict[str, Any]:
    reasons: List[str] = []
    exp_ratio = _sf(info.get("annualReportExpenseRatio")) or _sf(info.get("netExpenseRatio"))
    div_yield = _sf(info.get("yield"))
    beta = _sf(info.get("beta3Year")) or _sf(info.get("beta"))
    pe = _sf(info.get("trailingPE"))
    aum = _sf(info.get("totalAssets"))
    close = df["Close"] if not df.empty else pd.Series([price])
    r90 = (price / float(close.iloc[-63]) - 1.0) * 100.0 if len(close) >= 63 else 0.0
    r252 = (price / float(close.iloc[0]) - 1.0) * 100.0 if len(close) >= 2 else 0.0
    log_ret = np.log(close / close.shift(1)).dropna()
    ann_vol = float(log_ret.tail(60).std() * math.sqrt(252) * 100.0) if len(log_ret) >= 10 else 15.0
    sharpe = (r252) / max(ann_vol, 1.0)

    score = 0.0
    if exp_ratio is not None:
        if exp_ratio <= 0.0015:
            score += 22
            reasons.append(f"Ultra-low expense ratio ({exp_ratio*100:.2f}%)")
        elif exp_ratio <= 0.005:
            score += 10
        else:
            score -= 10
    if pe is not None:
        if pe < 20:
            score += 18
        elif pe > 32:
            score -= 12
    if sharpe > 0.8:
        score += 25
        reasons.append(f"Strong risk-adjusted return (Sharpe {sharpe:.2f})")
    elif sharpe < 0:
        score -= 22
    if r90 > 5:
        score += 16
    elif r90 < -5:
        score -= 16
    score += sentiment["score"] * 0.2
    score = round(max(-100.0, min(100.0, score)), 1)

    return {
        "score": score,
        "rating": _rating_from_score(score),
        "asset_class": "etf",
        "sector": info.get("category") or "Index / ETF",
        "industry": "Exchange-Traded Fund",
        "sub_scores": {
            "valuation": round(18 if (pe or 25) < 22 else (-10 if (pe or 25) > 32 else 5), 1),
            "profitability": round(max(-100, min(100, sharpe * 35)), 1),
            "growth": round(max(-100, min(100, r90 * 2.5)), 1),
            "health": round(25 if (exp_ratio or 0.003) <= 0.002 else 5, 1),
            "sentiment": sentiment["score"],
        },
        "reasons": reasons[:8],
        "metrics": {
            "Fund Profile": [
                {"label": "Total Assets (AUM)", "value": _fmt_big(aum)},
                {"label": "Expense Ratio", "value": _fmt_pct(exp_ratio)},
                {"label": "Distribution Yield", "value": _fmt_pct(div_yield)},
                {"label": "Trailing P/E", "value": _fmt_x(pe)},
                {"label": "3Y Beta", "value": _fmt_num(beta)},
            ],
            "Performance & Risk": [
                {"label": "3M Return", "value": _fmt_pct_raw(r90, signed=True)},
                {"label": "Period Return", "value": _fmt_pct_raw(r252, signed=True)},
                {"label": "Annualized Vol (60D)", "value": _fmt_pct_raw(ann_vol)},
                {"label": "Sharpe Proxy", "value": f"{sharpe:.2f}"},
            ],
        },
        "news_sentiment": sentiment,
    }


def _score_fx_commodity_fundamentals(
    asset_class: str,
    df: pd.DataFrame,
    price: float,
    macro: Dict[str, Any],
    sentiment: Dict[str, Any],
) -> Dict[str, Any]:
    reasons: List[str] = []
    close = df["Close"] if not df.empty else pd.Series([price])
    hi = float(df["High"].max()) if not df.empty else price
    lo = float(df["Low"].min()) if not df.empty else price
    range_pos = (price - lo) / max(hi - lo, 1e-9) * 100.0
    r20 = (price / float(close.iloc[-21]) - 1.0) * 100.0 if len(close) >= 21 else 0.0
    r90 = (price / float(close.iloc[-63]) - 1.0) * 100.0 if len(close) >= 63 else r20
    log_ret = np.log(close / close.shift(1)).dropna()
    ann_vol = float(log_ret.tail(60).std() * math.sqrt(252) * 100.0) if len(log_ret) >= 10 else 10.0

    dxy_20d = _sf(macro.get("metrics", {}).get("dxy", {}).get("change_20d_pct")) or 0.0
    vix = _sf(macro.get("metrics", {}).get("vix", {}).get("value")) or 18.0
    y_spread = _sf(macro.get("yield_spread_10y_3m"))

    score = 0.0
    # Weakening USD generally supports EUR/GBP/Gold/Oil quoted in USD
    if dxy_20d < -1.0:
        score += 22
        reasons.append(f"Weakening USD (DXY {dxy_20d:+.1f}% 20D) is a tailwind")
    elif dxy_20d > 1.5:
        score -= 22
        reasons.append(f"Strengthening USD (DXY {dxy_20d:+.1f}% 20D) is a headwind")

    if asset_class == "commodity" and vix > 22:
        score += 12
        reasons.append(f"Safe-haven/inflation hedge bid with VIX at {vix:.1f}")

    if r90 > 4:
        score += 18
        reasons.append(f"Positive 3M macro flow (+{r90:.1f}%)")
    elif r90 < -4:
        score -= 18
        reasons.append(f"Negative 3M macro flow ({r90:.1f}%)")

    # Mean reversion nudge at extremes of 52W range
    if range_pos < 18:
        score += 12
        reasons.append(f"Near bottom of 52W range ({range_pos:.0f}%)")
    elif range_pos > 88:
        score -= 10
        reasons.append(f"Near top of 52W range ({range_pos:.0f}%)")

    score += sentiment["score"] * 0.25
    score = round(max(-100.0, min(100.0, score)), 1)

    return {
        "score": score,
        "rating": _rating_from_score(score),
        "asset_class": asset_class,
        "sector": "Macro / FX" if asset_class == "forex" else "Commodities",
        "industry": "Currency Pair" if asset_class == "forex" else "Futures Contract",
        "sub_scores": {
            "valuation": round(max(-100, min(100, (50 - range_pos) * 1.1)), 1),
            "profitability": round(max(-100, min(100, -dxy_20d * 10)), 1),
            "growth": round(max(-100, min(100, r90 * 3.0)), 1),
            "health": round(max(-100, min(100, 40 - ann_vol)), 1),
            "sentiment": sentiment["score"],
        },
        "reasons": reasons[:8],
        "metrics": {
            "Macro Drivers": [
                {"label": "DXY 20D Change", "value": _fmt_pct_raw(dxy_20d, signed=True)},
                {"label": "VIX Level", "value": f"{vix:.1f}"},
                {"label": "10Y - 3M Spread", "value": f"{y_spread:+.2f}%" if y_spread is not None else "N/A"},
                {"label": "Macro Regime", "value": macro.get("regime", "Neutral")},
            ],
            "Range & Momentum": [
                {"label": "20D Return", "value": _fmt_pct_raw(r20, signed=True)},
                {"label": "3M Return", "value": _fmt_pct_raw(r90, signed=True)},
                {"label": "52W Range Position", "value": f"{range_pos:.1f}%"},
                {"label": "Annualized Vol (60D)", "value": _fmt_pct_raw(ann_vol)},
            ],
        },
        "news_sentiment": sentiment,
    }


def analyze_fundamentals(
    info: Dict[str, Any],
    df: pd.DataFrame,
    macro: Dict[str, Any],
) -> Dict[str, Any]:
    """Dispatch fundamental analysis according to asset class."""
    asset_class = str(info.get("_asset_class") or "equity")
    news = info.get("_news") or []
    sentiment = score_news_sentiment(news)
    price = float(df["Close"].iloc[-1]) if (df is not None and not df.empty) else (_sf(info.get("currentPrice")) or 1.0)

    if asset_class == "equity":
        return _score_equity_fundamentals(info, df, price, sentiment)
    if asset_class == "crypto":
        return _score_crypto_fundamentals(info, df, price, sentiment)
    if asset_class == "etf":
        return _score_etf_fundamentals(info, df, price, sentiment)
    return _score_fx_commodity_fundamentals(asset_class, df, price, macro, sentiment)


def _rating_from_score(score: float) -> str:
    if score >= 45:
        return "Strong Fundamentals"
    if score >= 18:
        return "Solid"
    if score <= -45:
        return "Weak Fundamentals"
    if score <= -18:
        return "Soft"
    return "Fair / Neutral"


def _fmt_big(val: Optional[float], prefix: str = "$") -> str:
    if val is None:
        return "N/A"
    abs_v = abs(val)
    sign = "-" if val < 0 else ""
    if abs_v >= 1e12:
        return f"{sign}{prefix}{abs_v/1e12:.2f}T"
    if abs_v >= 1e9:
        return f"{sign}{prefix}{abs_v/1e9:.2f}B"
    if abs_v >= 1e6:
        return f"{sign}{prefix}{abs_v/1e6:.2f}M"
    return f"{sign}{prefix}{abs_v:,.0f}"


def _fmt_x(val: Optional[float]) -> str:
    return f"{val:.2f}x" if val is not None else "N/A"


def _fmt_num(val: Optional[float]) -> str:
    return f"{val:.2f}" if val is not None else "N/A"


def _fmt_pct(val: Optional[float]) -> str:
    return f"{val*100:.2f}%" if val is not None else "N/A"


def _fmt_pct_raw(val: Optional[float], signed: bool = False) -> str:
    if val is None:
        return "N/A"
    return f"{val:+.2f}%" if signed else f"{val:.2f}%"
