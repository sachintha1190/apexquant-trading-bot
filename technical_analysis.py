"""Comprehensive Technical Analysis Engine covering Trend, Momentum, Volatility, Volume, Structure & Patterns."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


def _f(val: Any, digits: int = 4) -> Optional[float]:
    if val is None:
        return None
    try:
        v = float(val)
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, digits)
    except (TypeError, ValueError):
        return None


def _ema(s: pd.Series, span: int) -> pd.Series:
    return s.ewm(span=span, adjust=False, min_periods=min(span, len(s))).mean()


def _rma(s: pd.Series, length: int) -> pd.Series:
    """Wilder's smoothing average."""
    return s.ewm(alpha=1.0 / length, adjust=False, min_periods=min(length, len(s))).mean()


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = _rma(gain, period)
    avg_loss = _rma(loss, period)
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


def _true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["Close"].shift(1)
    tr1 = df["High"] - df["Low"]
    tr2 = (df["High"] - prev_close).abs()
    tr3 = (df["Low"] - prev_close).abs()
    return pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)


def _atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return _rma(_true_range(df), period)


def _adx(df: pd.DataFrame, period: int = 14) -> Tuple[pd.Series, pd.Series, pd.Series]:
    high, low = df["High"], df["Low"]
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr = _true_range(df)
    atr_s = _rma(tr, period).replace(0, np.nan)
    plus_di = 100.0 * _rma(pd.Series(plus_dm, index=df.index), period) / atr_s
    minus_di = 100.0 * _rma(pd.Series(minus_dm, index=df.index), period) / atr_s
    dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
    adx_s = _rma(dx, period)
    return adx_s.fillna(0.0), plus_di.fillna(0.0), minus_di.fillna(0.0)


def _supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> Tuple[pd.Series, pd.Series]:
    atr = _atr(df, period)
    hl2 = (df["High"] + df["Low"]) / 2.0
    upper_basic = hl2 + multiplier * atr
    lower_basic = hl2 - multiplier * atr

    n = len(df)
    upper = upper_basic.to_numpy(dtype=float, copy=True)
    lower = lower_basic.to_numpy(dtype=float, copy=True)
    close = df["Close"].to_numpy(dtype=float, copy=True)
    direction = np.ones(n, dtype=int)  # 1 bullish, -1 bearish
    st = np.copy(lower)

    for i in range(1, n):
        if math.isnan(upper[i]) or math.isnan(lower[i]):
            direction[i] = direction[i - 1]
            st[i] = close[i]
            continue
        if upper[i] < upper[i - 1] or close[i - 1] > upper[i - 1]:
            pass
        else:
            upper[i] = upper[i - 1]
        if lower[i] > lower[i - 1] or close[i - 1] < lower[i - 1]:
            pass
        else:
            lower[i] = lower[i - 1]

        if direction[i - 1] == -1 and close[i] > upper[i]:
            direction[i] = 1
        elif direction[i - 1] == 1 and close[i] < lower[i]:
            direction[i] = -1
        else:
            direction[i] = direction[i - 1]
        st[i] = lower[i] if direction[i] == 1 else upper[i]

    return pd.Series(st, index=df.index), pd.Series(direction, index=df.index)


def _parabolic_sar(df: pd.DataFrame, af_start: float = 0.02, af_step: float = 0.02, af_max: float = 0.2) -> Tuple[pd.Series, pd.Series]:
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    n = len(df)
    sar = np.zeros(n)
    trend = np.ones(n, dtype=int)
    if n < 2:
        return pd.Series(low, index=df.index), pd.Series(trend, index=df.index)
    sar[0] = low[0]
    ep = high[0]
    af = af_start
    for i in range(1, n):
        prev_sar = sar[i - 1]
        if trend[i - 1] == 1:
            curr_sar = prev_sar + af * (ep - prev_sar)
            curr_sar = min(curr_sar, low[i - 1], low[max(0, i - 2)])
            if low[i] < curr_sar:
                trend[i] = -1
                sar[i] = ep
                ep = low[i]
                af = af_start
            else:
                trend[i] = 1
                sar[i] = curr_sar
                if high[i] > ep:
                    ep = high[i]
                    af = min(af + af_step, af_max)
        else:
            curr_sar = prev_sar + af * (ep - prev_sar)
            curr_sar = max(curr_sar, high[i - 1], high[max(0, i - 2)])
            if high[i] > curr_sar:
                trend[i] = 1
                sar[i] = ep
                ep = high[i]
                af = af_start
            else:
                trend[i] = -1
                sar[i] = curr_sar
                if low[i] < ep:
                    ep = low[i]
                    af = min(af + af_step, af_max)
    return pd.Series(sar, index=df.index), pd.Series(trend, index=df.index)


def _detect_candlestick_patterns(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Detect classic Japanese candlestick patterns over the most recent 5 bars."""
    patterns: List[Dict[str, Any]] = []
    if len(df) < 5:
        return patterns
    sub = df.iloc[-5:]
    o = sub["Open"].to_numpy(dtype=float)
    h = sub["High"].to_numpy(dtype=float)
    l = sub["Low"].to_numpy(dtype=float)
    c = sub["Close"].to_numpy(dtype=float)

    def body(i: int) -> float:
        return abs(c[i] - o[i])

    def rng(i: int) -> float:
        return max(h[i] - l[i], 1e-9)

    def upper_wick(i: int) -> float:
        return h[i] - max(o[i], c[i])

    def lower_wick(i: int) -> float:
        return min(o[i], c[i]) - l[i]

    def bull(i: int) -> bool:
        return c[i] > o[i]

    def bear(i: int) -> bool:
        return c[i] < o[i]

    idx = -1
    # Recent trend context (5 bars before last)
    prior_trend = "up" if df["Close"].iloc[-2] > df["Close"].iloc[max(0, len(df) - 10)] else "down"

    # Single-candle patterns on latest bar
    if body(idx) / rng(idx) <= 0.12:
        patterns.append({"name": "Doji", "bias": "neutral", "strength": 1, "note": "Indecision candle; watch for breakout"})
    elif lower_wick(idx) >= 2.0 * body(idx) and upper_wick(idx) <= 0.5 * body(idx):
        if prior_trend == "down":
            patterns.append({"name": "Hammer", "bias": "bullish", "strength": 2, "note": "Bullish rejection of lower prices"})
        else:
            patterns.append({"name": "Hanging Man", "bias": "bearish", "strength": 1, "note": "Potential exhaustion at highs"})
    elif upper_wick(idx) >= 2.0 * body(idx) and lower_wick(idx) <= 0.5 * body(idx):
        if prior_trend == "up":
            patterns.append({"name": "Shooting Star", "bias": "bearish", "strength": 2, "note": "Bearish rejection of higher prices"})
        else:
            patterns.append({"name": "Inverted Hammer", "bias": "bullish", "strength": 1, "note": "Possible bottoming attempt"})

    # Two-candle patterns
    if bear(-2) and bull(-1) and o[-1] <= c[-2] and c[-1] >= o[-2] and body(-1) > body(-2):
        patterns.append({"name": "Bullish Engulfing", "bias": "bullish", "strength": 3, "note": "Strong bullish reversal engulfing prior candle"})
    elif bull(-2) and bear(-1) and o[-1] >= c[-2] and c[-1] <= o[-2] and body(-1) > body(-2):
        patterns.append({"name": "Bearish Engulfing", "bias": "bearish", "strength": 3, "note": "Strong bearish reversal engulfing prior candle"})
    elif bear(-2) and bull(-1) and body(-2) > rng(-2) * 0.5 and o[-1] < c[-2] and c[-1] > (o[-2] + c[-2]) / 2:
        patterns.append({"name": "Piercing Line", "bias": "bullish", "strength": 2, "note": "Buyers reclaimed >50% of prior down candle"})
    elif bull(-2) and bear(-1) and body(-2) > rng(-2) * 0.5 and o[-1] > c[-2] and c[-1] < (o[-2] + c[-2]) / 2:
        patterns.append({"name": "Dark Cloud Cover", "bias": "bearish", "strength": 2, "note": "Sellers erased >50% of prior up candle"})

    # Three-candle patterns
    if bear(-3) and body(-2) / rng(-2) < 0.35 and bull(-1) and c[-1] > (o[-3] + c[-3]) / 2:
        patterns.append({"name": "Morning Star", "bias": "bullish", "strength": 3, "note": "Classic 3-candle bullish bottom reversal"})
    elif bull(-3) and body(-2) / rng(-2) < 0.35 and bear(-1) and c[-1] < (o[-3] + c[-3]) / 2:
        patterns.append({"name": "Evening Star", "bias": "bearish", "strength": 3, "note": "Classic 3-candle bearish top reversal"})
    elif bull(-3) and bull(-2) and bull(-1) and c[-1] > c[-2] > c[-3] and body(-1) / rng(-1) > 0.55 and body(-2) / rng(-2) > 0.55:
        patterns.append({"name": "Three White Soldiers", "bias": "bullish", "strength": 3, "note": "Sustained bullish momentum breakout"})
    elif bear(-3) and bear(-2) and bear(-1) and c[-1] < c[-2] < c[-3] and body(-1) / rng(-1) > 0.55 and body(-2) / rng(-2) > 0.55:
        patterns.append({"name": "Three Black Crows", "bias": "bearish", "strength": 3, "note": "Sustained bearish selling pressure"})

    return patterns


def _detect_rsi_divergence(close: pd.Series, rsi_s: pd.Series, lookback: int = 45) -> Optional[Dict[str, str]]:
    """Detect simple bullish/bearish RSI divergence over recent swing window."""
    if len(close) < lookback:
        return None
    c = close.iloc[-lookback:].to_numpy(dtype=float)
    r = rsi_s.iloc[-lookback:].to_numpy(dtype=float)
    half = lookback // 2
    # Compare swing lows
    low1_idx = int(np.argmin(c[:half]))
    low2_idx = int(half + np.argmin(c[half:]))
    if c[low2_idx] < c[low1_idx] * 0.995 and r[low2_idx] > r[low1_idx] + 3.0 and r[low2_idx] < 48:
        return {"type": "Bullish Divergence", "bias": "bullish", "note": "Lower price low with higher RSI low"}
    # Compare swing highs
    high1_idx = int(np.argmax(c[:half]))
    high2_idx = int(half + np.argmax(c[half:]))
    if c[high2_idx] > c[high1_idx] * 1.005 and r[high2_idx] < r[high1_idx] - 3.0 and r[high2_idx] > 52:
        return {"type": "Bearish Divergence", "bias": "bearish", "note": "Higher price high with lower RSI high"}
    return None


def _compute_support_resistance(df: pd.DataFrame, price: float, lookback: int = 120) -> Dict[str, Any]:
    """Identify pivot points, clustered swing S/R levels, Donchian channels & Fibonacci retracements."""
    sub = df.iloc[-min(len(df), lookback):]
    high_arr = sub["High"].to_numpy(dtype=float)
    low_arr = sub["Low"].to_numpy(dtype=float)

    # Classic Pivot Points from previous bar
    if len(df) >= 2:
        ph, pl, pc = float(df["High"].iloc[-2]), float(df["Low"].iloc[-2]), float(df["Close"].iloc[-2])
    else:
        ph, pl, pc = float(df["High"].iloc[-1]), float(df["Low"].iloc[-1]), float(df["Close"].iloc[-1])
    pp = (ph + pl + pc) / 3.0
    r1 = 2 * pp - pl
    s1 = 2 * pp - ph
    r2 = pp + (ph - pl)
    s2 = pp - (ph - pl)
    r3 = ph + 2 * (pp - pl)
    s3 = pl - 2 * (ph - pp)

    # Swing highs/lows (window=3 on each side)
    swings_h: List[float] = []
    swings_l: List[float] = []
    w = 3
    for i in range(w, len(sub) - w):
        if high_arr[i] == np.max(high_arr[i - w:i + w + 1]):
            swings_h.append(float(high_arr[i]))
        if low_arr[i] == np.min(low_arr[i - w:i + w + 1]):
            swings_l.append(float(low_arr[i]))

    def cluster_levels(levels: List[float], tol_pct: float = 0.015) -> List[float]:
        if not levels:
            return []
        levels_sorted = sorted(levels)
        clusters: List[List[float]] = [[levels_sorted[0]]]
        for lv in levels_sorted[1:]:
            if abs(lv - clusters[-1][-1]) / max(clusters[-1][-1], 1e-9) <= tol_pct:
                clusters[-1].append(lv)
            else:
                clusters.append([lv])
        # Sort by touch count then proximity to price
        ranked = sorted(clusters, key=lambda cl: (-len(cl), abs(np.mean(cl) - price)))
        return [round(float(np.mean(cl)), 4) for cl in ranked[:6]]

    supports = sorted([lv for lv in cluster_levels(swings_l) if lv < price], reverse=True)[:3]
    resistances = sorted([lv for lv in cluster_levels(swings_h) if lv > price])[:3]

    # Fibonacci retracement over lookback range
    swing_high = float(np.max(high_arr))
    swing_low = float(np.min(low_arr))
    diff = max(swing_high - swing_low, 1e-9)
    fibs = {
        "0.0%": _f(swing_high),
        "23.6%": _f(swing_high - 0.236 * diff),
        "38.2%": _f(swing_high - 0.382 * diff),
        "50.0%": _f(swing_high - 0.500 * diff),
        "61.8%": _f(swing_high - 0.618 * diff),
        "78.6%": _f(swing_high - 0.786 * diff),
        "100.0%": _f(swing_low),
    }

    return {
        "pivots": {
            "pp": _f(pp), "r1": _f(r1), "r2": _f(r2), "r3": _f(r3),
            "s1": _f(s1), "s2": _f(s2), "s3": _f(s3),
        },
        "supports": supports,
        "resistances": resistances,
        "nearest_support": supports[0] if supports else _f(s1),
        "nearest_resistance": resistances[0] if resistances else _f(r1),
        "fibonacci": fibs,
        "range_high": _f(swing_high),
        "range_low": _f(swing_low),
        "range_position_pct": _f(((price - swing_low) / diff) * 100.0, 2),
    }


def analyze_technicals(df: pd.DataFrame, include_series: bool = False) -> Dict[str, Any]:
    """Run full multi-pillar technical analysis and return indicators, scores, reasons & optional chart series."""
    if df is None or len(df) < 30:
        return {
            "score": 0.0,
            "rating": "Insufficient Data",
            "sub_scores": {"trend": 0, "momentum": 0, "volatility": 0, "volume": 0, "structure": 0},
            "reasons": ["Not enough historical bars for technical analysis"],
            "indicators": {},
            "patterns": [],
            "levels": {},
        }

    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    volume = df["Volume"].astype(float)
    has_volume = float(volume.tail(30).sum()) > 0
    price = float(close.iloc[-1])

    # ---- 1. TREND INDICATORS ----
    sma20 = close.rolling(20, min_periods=1).mean()
    sma50 = close.rolling(50, min_periods=1).mean()
    sma200 = close.rolling(200, min_periods=1).mean()
    ema9 = _ema(close, 9)
    ema21 = _ema(close, 21)
    ema55 = _ema(close, 55)
    ema200 = _ema(close, 200)

    adx_s, plus_di_s, minus_di_s = _adx(df, 14)
    st_line, st_dir = _supertrend(df, 10, 3.0)
    sar_line, sar_dir = _parabolic_sar(df)

    # Ichimoku Cloud
    tenkan = (high.rolling(9, min_periods=1).max() + low.rolling(9, min_periods=1).min()) / 2.0
    kijun = (high.rolling(26, min_periods=1).max() + low.rolling(26, min_periods=1).min()) / 2.0
    senkou_a = ((tenkan + kijun) / 2.0).shift(26)
    senkou_b = ((high.rolling(52, min_periods=1).max() + low.rolling(52, min_periods=1).min()) / 2.0).shift(26)
    cloud_top = pd.concat([senkou_a, senkou_b], axis=1).max(axis=1)
    cloud_bot = pd.concat([senkou_a, senkou_b], axis=1).min(axis=1)

    # Linear regression slope (20 bars) normalized as % per bar
    y = close.iloc[-20:].to_numpy(dtype=float)
    x = np.arange(len(y), dtype=float)
    slope = float(np.polyfit(x, y, 1)[0]) if len(y) >= 5 else 0.0
    linreg_slope_pct = (slope / max(price, 1e-9)) * 100.0

    # Golden / Death Cross check
    cross_status = "Neutral"
    if len(close) >= 55:
        if sma50.iloc[-1] > sma200.iloc[-1]:
            if sma50.iloc[-5] <= sma200.iloc[-5]:
                cross_status = "Golden Cross (Recent)"
            else:
                cross_status = "Bullish (SMA50 > SMA200)"
        else:
            if sma50.iloc[-5] >= sma200.iloc[-5]:
                cross_status = "Death Cross (Recent)"
            else:
                cross_status = "Bearish (SMA50 < SMA200)"

    # ---- 2. MOMENTUM INDICATORS ----
    rsi14 = _rsi(close, 14)
    rsi7 = _rsi(close, 7)
    ema12 = _ema(close, 12)
    ema26 = _ema(close, 26)
    macd_line = ema12 - ema26
    macd_signal = _ema(macd_line, 9)
    macd_hist = macd_line - macd_signal

    # Stochastic Oscillator (14, 3)
    low14 = low.rolling(14, min_periods=1).min()
    high14 = high.rolling(14, min_periods=1).max()
    stoch_k = 100.0 * (close - low14) / (high14 - low14).replace(0, np.nan)
    stoch_k = stoch_k.fillna(50.0).rolling(3, min_periods=1).mean()
    stoch_d = stoch_k.rolling(3, min_periods=1).mean()

    # Stochastic RSI
    rsi_min = rsi14.rolling(14, min_periods=1).min()
    rsi_max = rsi14.rolling(14, min_periods=1).max()
    stoch_rsi = (100.0 * (rsi14 - rsi_min) / (rsi_max - rsi_min).replace(0, np.nan)).fillna(50.0)

    # Williams %R (14)
    williams_r = (-100.0 * (high14 - close) / (high14 - low14).replace(0, np.nan)).fillna(-50.0)

    # CCI (20)
    tp = (high + low + close) / 3.0
    tp_sma = tp.rolling(20, min_periods=1).mean()
    mad = tp.rolling(20, min_periods=1).apply(lambda a: np.mean(np.abs(a - np.mean(a))), raw=True).replace(0, np.nan)
    cci20 = ((tp - tp_sma) / (0.015 * mad)).fillna(0.0)

    # ROC (12 & 24)
    roc12 = close.pct_change(12).fillna(0.0) * 100.0
    roc24 = close.pct_change(24).fillna(0.0) * 100.0

    # Money Flow Index (14)
    if has_volume:
        raw_mf = tp * volume
        pos_mf = np.where(tp > tp.shift(1), raw_mf, 0.0)
        neg_mf = np.where(tp < tp.shift(1), raw_mf, 0.0)
        pos_sum = pd.Series(pos_mf, index=df.index).rolling(14, min_periods=1).sum()
        neg_sum = pd.Series(neg_mf, index=df.index).rolling(14, min_periods=1).sum().replace(0, np.nan)
        mfi14 = (100.0 - 100.0 / (1.0 + pos_sum / neg_sum)).fillna(50.0)
    else:
        mfi14 = pd.Series(50.0, index=df.index)

    rsi_div = _detect_rsi_divergence(close, rsi14)

    # ---- 3. VOLATILITY INDICATORS ----
    atr14 = _atr(df, 14)
    atr_val = float(atr14.iloc[-1])
    atr_pct = (atr_val / max(price, 1e-9)) * 100.0

    bb_mid = sma20
    bb_std = close.rolling(20, min_periods=1).std().fillna(0.0)
    bb_upper = bb_mid + 2.0 * bb_std
    bb_lower = bb_mid - 2.0 * bb_std
    bb_width = ((bb_upper - bb_lower) / bb_mid.replace(0, np.nan)).fillna(0.0) * 100.0
    bb_pct_b = ((close - bb_lower) / (bb_upper - bb_lower).replace(0, np.nan)).fillna(0.5)

    # Keltner Channel (20, 1.5 ATR) for TTM Squeeze
    kc_mid = _ema(close, 20)
    kc_upper = kc_mid + 1.5 * atr14
    kc_lower = kc_mid - 1.5 * atr14
    ttm_squeeze = bool(bb_lower.iloc[-1] > kc_lower.iloc[-1] and bb_upper.iloc[-1] < kc_upper.iloc[-1])

    # Historical Volatility (annualized)
    log_ret = np.log(close / close.shift(1)).dropna()
    hv20 = float(log_ret.tail(20).std() * math.sqrt(252) * 100.0) if len(log_ret) >= 5 else 0.0
    hv60 = float(log_ret.tail(60).std() * math.sqrt(252) * 100.0) if len(log_ret) >= 20 else hv20

    # ---- 4. VOLUME INDICATORS ----
    if has_volume:
        obv_step = np.where(close > close.shift(1), volume, np.where(close < close.shift(1), -volume, 0.0))
        obv = pd.Series(obv_step, index=df.index).cumsum()
        obv_sma20 = obv.rolling(20, min_periods=1).mean()
        obv_trend = "Rising" if obv.iloc[-1] > obv_sma20.iloc[-1] else "Falling"

        # Rolling 20-bar VWAP
        pv = tp * volume
        vwap20 = pv.rolling(20, min_periods=1).sum() / volume.rolling(20, min_periods=1).sum().replace(0, np.nan)
        vwap20 = vwap20.fillna(close)

        # Chaikin Money Flow (20)
        mfm = ((close - low) - (high - close)) / (high - low).replace(0, np.nan)
        mfm = mfm.fillna(0.0)
        cmf20 = (mfm * volume).rolling(20, min_periods=1).sum() / volume.rolling(20, min_periods=1).sum().replace(0, np.nan)
        cmf20 = cmf20.fillna(0.0)

        # Accumulation / Distribution Line
        ad_line = (mfm * volume).cumsum()
        ad_trend = "Accumulation" if ad_line.iloc[-1] > ad_line.iloc[max(0, len(ad_line) - 15)] else "Distribution"

        vol_sma20 = float(volume.rolling(20, min_periods=1).mean().iloc[-1])
        vol_ratio = float(volume.iloc[-1]) / max(vol_sma20, 1e-9)
    else:
        obv_trend = "N/A (No Volume)"
        vwap20 = tp
        cmf20 = pd.Series(0.0, index=df.index)
        ad_trend = "N/A"
        vol_ratio = 1.0

    # ---- 5. DONCHIAN, STRUCTURE & PATTERNS ----
    donch_high20 = float(high.rolling(20, min_periods=1).max().iloc[-1])
    donch_low20 = float(low.rolling(20, min_periods=1).min().iloc[-1])
    levels = _compute_support_resistance(df, price)
    patterns = _detect_candlestick_patterns(df)

    # =========================================================================
    # COMPOSITE SCORING (-100 to +100 across 5 pillars)
    # =========================================================================
    reasons: List[str] = []

    # Pillar 1: Trend (-100..+100)
    trend_pts = 0.0
    if price > ema9.iloc[-1] > ema21.iloc[-1]:
        trend_pts += 22
        reasons.append("Short-term EMA stack bullish (Price > EMA9 > EMA21)")
    elif price < ema9.iloc[-1] < ema21.iloc[-1]:
        trend_pts -= 22
        reasons.append("Short-term EMA stack bearish (Price < EMA9 < EMA21)")
    elif price > ema21.iloc[-1]:
        trend_pts += 8
    else:
        trend_pts -= 8

    if price > sma50.iloc[-1]:
        trend_pts += 18
    else:
        trend_pts -= 18

    if price > sma200.iloc[-1]:
        trend_pts += 22
        if sma50.iloc[-1] > sma200.iloc[-1]:
            trend_pts += 10
            reasons.append("Long-term uptrend confirmed (Price & SMA50 > SMA200)")
    else:
        trend_pts -= 22
        if sma50.iloc[-1] < sma200.iloc[-1]:
            trend_pts -= 10
            reasons.append("Long-term downtrend confirmed (Price & SMA50 < SMA200)")

    if st_dir.iloc[-1] == 1:
        trend_pts += 15
    else:
        trend_pts -= 15

    if sar_dir.iloc[-1] == 1:
        trend_pts += 8
    else:
        trend_pts -= 8

    # Ichimoku cloud check
    ct = cloud_top.iloc[-1]
    cb = cloud_bot.iloc[-1]
    if not (pd.isna(ct) or pd.isna(cb)):
        if price > ct:
            trend_pts += 12
            reasons.append("Price trading above Ichimoku cloud")
        elif price < cb:
            trend_pts -= 12
            reasons.append("Price trading below Ichimoku cloud")

    # ADX strength adjustment
    adx_val = float(adx_s.iloc[-1])
    pdi_val = float(plus_di_s.iloc[-1])
    mdi_val = float(minus_di_s.iloc[-1])
    if adx_val >= 25:
        if pdi_val > mdi_val:
            trend_pts += 10
            reasons.append(f"Strong bullish trend strength (ADX {adx_val:.1f}, +DI > -DI)")
        else:
            trend_pts -= 10
            reasons.append(f"Strong bearish trend strength (ADX {adx_val:.1f}, -DI > +DI)")
    trend_score = max(-100.0, min(100.0, trend_pts))

    # Pillar 2: Momentum (-100..+100)
    mom_pts = 0.0
    rsi_val = float(rsi14.iloc[-1])
    if rsi_val < 30:
        mom_pts += 26
        reasons.append(f"RSI oversold bounce zone ({rsi_val:.1f})")
    elif rsi_val < 42:
        mom_pts += 8
    elif rsi_val > 72:
        mom_pts -= 24
        reasons.append(f"RSI overbought caution ({rsi_val:.1f})")
    elif rsi_val >= 52:
        mom_pts += 14
    else:
        mom_pts -= 10

    mh_now = float(macd_hist.iloc[-1])
    mh_prev = float(macd_hist.iloc[-2]) if len(macd_hist) >= 2 else mh_now
    if macd_line.iloc[-1] > macd_signal.iloc[-1]:
        mom_pts += 20
        if mh_now > mh_prev:
            mom_pts += 10
            reasons.append("MACD bullish with expanding positive momentum")
    else:
        mom_pts -= 20
        if mh_now < mh_prev:
            mom_pts -= 10
            reasons.append("MACD bearish with weakening momentum")

    sk = float(stoch_k.iloc[-1])
    sd = float(stoch_d.iloc[-1])
    if sk < 20 and sk > sd:
        mom_pts += 16
        reasons.append("Stochastic bullish crossover from oversold")
    elif sk > 80 and sk < sd:
        mom_pts -= 16
        reasons.append("Stochastic bearish crossover from overbought")
    elif sk > sd:
        mom_pts += 6
    else:
        mom_pts -= 6

    wr = float(williams_r.iloc[-1])
    if wr < -80:
        mom_pts += 10
    elif wr > -20:
        mom_pts -= 10

    cci_val = float(cci20.iloc[-1])
    if cci_val > 100:
        mom_pts += 10
    elif cci_val < -100:
        mom_pts -= 10

    roc_val = float(roc12.iloc[-1])
    if roc_val > 3.0:
        mom_pts += 10
    elif roc_val < -3.0:
        mom_pts -= 10

    if rsi_div:
        if rsi_div["bias"] == "bullish":
            mom_pts += 20
            reasons.append(f"RSI {rsi_div['type']}: {rsi_div['note']}")
        else:
            mom_pts -= 20
            reasons.append(f"RSI {rsi_div['type']}: {rsi_div['note']}")
    mom_score = max(-100.0, min(100.0, mom_pts))

    # Pillar 3: Volatility (-100..+100)
    vol_pts = 0.0
    pb_val = float(bb_pct_b.iloc[-1])
    if pb_val < 0.08:
        vol_pts += 32
        reasons.append("Price below lower Bollinger Band (mean-reversion zone)")
    elif pb_val > 0.95:
        vol_pts -= 24
        reasons.append("Price extended above upper Bollinger Band")
    elif pb_val > 0.55 and trend_score > 0:
        vol_pts += 14
    elif pb_val < 0.45 and trend_score < 0:
        vol_pts -= 14

    if ttm_squeeze:
        vol_pts += 12 if trend_score >= 0 else -12
        reasons.append("TTM Volatility Squeeze active (breakout imminent)")

    if atr_pct > 5.5:
        vol_pts *= 0.8  # dampen conviction during extreme volatility
    vol_score = max(-100.0, min(100.0, vol_pts))

    # Pillar 4: Volume (-100..+100)
    volume_pts = 0.0
    if has_volume:
        cmf_val = float(cmf20.iloc[-1])
        mfi_val = float(mfi14.iloc[-1])
        if obv_trend == "Rising":
            volume_pts += 24
        else:
            volume_pts -= 24

        if cmf_val > 0.1:
            volume_pts += 26
            reasons.append(f"Strong institutional buying pressure (CMF {cmf_val:+.2f})")
        elif cmf_val < -0.1:
            volume_pts -= 26
            reasons.append(f"Institutional distribution pressure (CMF {cmf_val:+.2f})")
        elif cmf_val > 0:
            volume_pts += 10
        else:
            volume_pts -= 10

        if price > float(vwap20.iloc[-1]):
            volume_pts += 18
        else:
            volume_pts -= 18

        if mfi_val < 25:
            volume_pts += 16
        elif mfi_val > 78:
            volume_pts -= 16

        if vol_ratio > 1.5:
            day_dir = 1 if close.iloc[-1] >= close.iloc[-2] else -1
            volume_pts += day_dir * 16
            reasons.append(f"High volume surge ({vol_ratio:.1f}x avg) confirming move")
    volume_score = max(-100.0, min(100.0, volume_pts))

    # Pillar 5: Structure & Candlestick Patterns (-100..+100)
    struct_pts = 0.0
    rpos = levels.get("range_position_pct") or 50.0
    if rpos > 82 and trend_score > 20:
        struct_pts += 15
    elif rpos < 20:
        struct_pts += 12 if mom_score > -10 else -15

    pp = levels["pivots"]["pp"] or price
    if price > pp:
        struct_pts += 16
    else:
        struct_pts -= 16

    for p in patterns:
        delta = p["strength"] * 12
        if p["bias"] == "bullish":
            struct_pts += delta
            reasons.append(f"Pattern: {p['name']} ({p['note']})")
        elif p["bias"] == "bearish":
            struct_pts -= delta
            reasons.append(f"Pattern: {p['name']} ({p['note']})")

    struct_score = max(-100.0, min(100.0, struct_pts))

    # Weighted Technical Composite
    if has_volume:
        composite = (
            0.34 * trend_score
            + 0.28 * mom_score
            + 0.16 * volume_score
            + 0.10 * vol_score
            + 0.12 * struct_score
        )
    else:
        composite = (
            0.40 * trend_score
            + 0.34 * mom_score
            + 0.12 * vol_score
            + 0.14 * struct_score
        )
    composite = round(max(-100.0, min(100.0, composite)), 1)

    if composite >= 50:
        rating = "Strong Bullish"
    elif composite >= 20:
        rating = "Bullish"
    elif composite <= -50:
        rating = "Strong Bearish"
    elif composite <= -20:
        rating = "Bearish"
    else:
        rating = "Neutral"

    result: Dict[str, Any] = {
        "score": composite,
        "rating": rating,
        "sub_scores": {
            "trend": round(trend_score, 1),
            "momentum": round(mom_score, 1),
            "volatility": round(vol_score, 1),
            "volume": round(volume_score, 1),
            "structure": round(struct_score, 1),
        },
        "has_volume": has_volume,
        "reasons": reasons[:10],
        "patterns": patterns,
        "divergence": rsi_div,
        "levels": levels,
        "indicators": {
            "price": _f(price),
            "change_1d_pct": _f(((price / float(close.iloc[-2])) - 1.0) * 100.0, 2) if len(close) >= 2 else 0.0,
            "change_5d_pct": _f(((price / float(close.iloc[-6])) - 1.0) * 100.0, 2) if len(close) >= 6 else 0.0,
            "change_20d_pct": _f(((price / float(close.iloc[-21])) - 1.0) * 100.0, 2) if len(close) >= 21 else 0.0,
            # Trend
            "sma20": _f(sma20.iloc[-1]),
            "sma50": _f(sma50.iloc[-1]),
            "sma200": _f(sma200.iloc[-1]),
            "ema9": _f(ema9.iloc[-1]),
            "ema21": _f(ema21.iloc[-1]),
            "ema55": _f(ema55.iloc[-1]),
            "cross_status": cross_status,
            "adx14": _f(adx_val, 2),
            "plus_di": _f(pdi_val, 2),
            "minus_di": _f(mdi_val, 2),
            "supertrend": _f(st_line.iloc[-1]),
            "supertrend_dir": "Bullish" if st_dir.iloc[-1] == 1 else "Bearish",
            "parabolic_sar": _f(sar_line.iloc[-1]),
            "sar_dir": "Bullish" if sar_dir.iloc[-1] == 1 else "Bearish",
            "ichimoku_tenkan": _f(tenkan.iloc[-1]),
            "ichimoku_kijun": _f(kijun.iloc[-1]),
            "ichimoku_cloud_top": _f(ct),
            "ichimoku_cloud_bot": _f(cb),
            "linreg_slope_pct": _f(linreg_slope_pct, 3),
            # Momentum
            "rsi14": _f(rsi_val, 2),
            "rsi7": _f(rsi7.iloc[-1], 2),
            "macd": _f(macd_line.iloc[-1], 4),
            "macd_signal": _f(macd_signal.iloc[-1], 4),
            "macd_hist": _f(mh_now, 4),
            "stoch_k": _f(sk, 2),
            "stoch_d": _f(sd, 2),
            "stoch_rsi": _f(stoch_rsi.iloc[-1], 2),
            "williams_r": _f(wr, 2),
            "cci20": _f(cci_val, 2),
            "roc12": _f(roc_val, 2),
            "roc24": _f(roc24.iloc[-1], 2),
            "mfi14": _f(mfi14.iloc[-1], 2) if has_volume else None,
            # Volatility
            "atr14": _f(atr_val, 4),
            "atr_pct": _f(atr_pct, 2),
            "bb_upper": _f(bb_upper.iloc[-1]),
            "bb_mid": _f(bb_mid.iloc[-1]),
            "bb_lower": _f(bb_lower.iloc[-1]),
            "bb_width_pct": _f(bb_width.iloc[-1], 2),
            "bb_pct_b": _f(pb_val, 3),
            "kc_upper": _f(kc_upper.iloc[-1]),
            "kc_lower": _f(kc_lower.iloc[-1]),
            "ttm_squeeze": ttm_squeeze,
            "hv20_pct": _f(hv20, 2),
            "hv60_pct": _f(hv60, 2),
            # Volume
            "obv_trend": obv_trend,
            "vwap20": _f(vwap20.iloc[-1]),
            "cmf20": _f(cmf20.iloc[-1], 3) if has_volume else None,
            "ad_trend": ad_trend,
            "volume_ratio": _f(vol_ratio, 2) if has_volume else None,
            # Donchian
            "donchian_high20": _f(donch_high20),
            "donchian_low20": _f(donch_low20),
        },
    }

    if include_series:
        tail_n = min(len(df), 200)
        idx = df.index[-tail_n:]
        dates = [d.strftime("%Y-%m-%d %H:%M") if d.hour or d.minute else d.strftime("%Y-%m-%d") for d in idx]
        result["series"] = {
            "dates": dates,
            "open": [_f(v) for v in df["Open"].iloc[-tail_n:]],
            "high": [_f(v) for v in df["High"].iloc[-tail_n:]],
            "low": [_f(v) for v in df["Low"].iloc[-tail_n:]],
            "close": [_f(v) for v in df["Close"].iloc[-tail_n:]],
            "volume": [_f(v, 0) for v in df["Volume"].iloc[-tail_n:]],
            "sma20": [_f(v) for v in sma20.iloc[-tail_n:]],
            "sma50": [_f(v) for v in sma50.iloc[-tail_n:]],
            "sma200": [_f(v) for v in sma200.iloc[-tail_n:]],
            "ema21": [_f(v) for v in ema21.iloc[-tail_n:]],
            "bb_upper": [_f(v) for v in bb_upper.iloc[-tail_n:]],
            "bb_lower": [_f(v) for v in bb_lower.iloc[-tail_n:]],
            "vwap20": [_f(v) for v in vwap20.iloc[-tail_n:]],
            "supertrend": [_f(v) for v in st_line.iloc[-tail_n:]],
            "supertrend_dir": [int(v) for v in st_dir.iloc[-tail_n:]],
            "rsi14": [_f(v, 2) for v in rsi14.iloc[-tail_n:]],
            "macd": [_f(v, 4) for v in macd_line.iloc[-tail_n:]],
            "macd_signal": [_f(v, 4) for v in macd_signal.iloc[-tail_n:]],
            "macd_hist": [_f(v, 4) for v in macd_hist.iloc[-tail_n:]],
        }

    return result
