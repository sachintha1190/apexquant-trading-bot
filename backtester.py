"""Historical Strategy Backtester with slippage, commissions, ATR stops, trailing stops & full performance metrics."""

from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from technical_analysis import _adx, _atr, _ema, _rsi, _supertrend


def _compute_signal_series(df: pd.DataFrame, strategy: str) -> pd.Series:
    """Vectorized historical signal score in [-100, +100] with zero lookahead."""
    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    vol = df["Volume"].astype(float)
    has_vol = float(vol.sum()) > 0

    ema9 = _ema(close, 9)
    ema21 = _ema(close, 21)
    sma50 = close.rolling(50, min_periods=1).mean()
    sma200 = close.rolling(200, min_periods=1).mean()
    rsi14 = _rsi(close, 14)
    macd = _ema(close, 12) - _ema(close, 26)
    macd_sig = _ema(macd, 9)
    adx_s, pdi, mdi = _adx(df, 14)
    _, st_dir = _supertrend(df, 10, 3.0)

    bb_mid = close.rolling(20, min_periods=1).mean()
    bb_std = close.rolling(20, min_periods=1).std().fillna(0.0)
    bb_upper = bb_mid + 2.0 * bb_std
    bb_lower = bb_mid - 2.0 * bb_std

    if strategy == "trend_following":
        score = (
            np.where(ema9 > ema21, 28, -28)
            + np.where(close > sma50, 26, -26)
            + np.where(close > sma200, 22, -22)
            + np.where(st_dir == 1, 24, -24)
        )
        return pd.Series(score, index=df.index).clip(-100, 100)

    if strategy == "mean_reversion":
        score = np.zeros(len(df), dtype=float)
        score += np.where(rsi14 < 32, 40, np.where(rsi14 < 42, 16, np.where(rsi14 > 70, -40, np.where(rsi14 > 60, -14, 0))))
        score += np.where(close < bb_lower, 38, np.where(close > bb_upper, -38, 0))
        score += np.where(close > sma200, 12, -12)
        return pd.Series(score, index=df.index).clip(-100, 100)

    if strategy == "breakout":
        high20_prev = high.shift(1).rolling(20, min_periods=1).max()
        low20_prev = low.shift(1).rolling(20, min_periods=1).min()
        score = np.where(close > high20_prev, 55, np.where(close < low20_prev, -55, 0))
        score = score + np.where(adx_s > 22, np.where(pdi > mdi, 20, -20), 0)
        if has_vol:
            vol_avg = vol.rolling(20, min_periods=1).mean()
            score = score + np.where(vol > 1.3 * vol_avg, np.where(close > df["Open"], 20, -20), 0)
        return pd.Series(score, index=df.index).clip(-100, 100)

    # Default: composite_ta (balanced trend + momentum + volatility + volume)
    trend = (
        np.where((close > ema9) & (ema9 > ema21), 24, np.where((close < ema9) & (ema9 < ema21), -24, np.where(close > ema21, 8, -8)))
        + np.where(close > sma50, 20, -20)
        + np.where(close > sma200, 22, -22)
        + np.where(st_dir == 1, 18, -18)
        + np.where(adx_s >= 22, np.where(pdi > mdi, 12, -12), 0)
    )
    mom = (
        np.where(rsi14 < 30, 28, np.where(rsi14 > 72, -24, np.where(rsi14 >= 52, 14, -10)))
        + np.where(macd > macd_sig, 24, -24)
        + np.where((macd - macd_sig) > (macd - macd_sig).shift(1), 10, -10)
    )
    bb_pct = ((close - bb_lower) / (bb_upper - bb_lower).replace(0, np.nan)).fillna(0.5)
    vol_band = np.where(bb_pct < 0.08, 30, np.where(bb_pct > 0.96, -22, np.where(bb_pct > 0.55, 10, -10)))
    if has_vol:
        obv_step = np.where(close > close.shift(1), vol, np.where(close < close.shift(1), -vol, 0.0))
        obv = pd.Series(obv_step, index=df.index).cumsum()
        obv_s = np.where(obv > obv.rolling(20, min_periods=1).mean(), 28, -28)
        comp = 0.42 * trend + 0.30 * mom + 0.14 * vol_band + 0.14 * obv_s
    else:
        comp = 0.48 * trend + 0.36 * mom + 0.16 * vol_band
    return pd.Series(comp, index=df.index).clip(-100, 100)


def run_backtest(
    symbol: str,
    df: pd.DataFrame,
    strategy: str = "composite_ta",
    initial_capital: float = 100_000.0,
    risk_per_trade_pct: float = 1.5,
    buy_threshold: float = 20.0,
    sell_threshold: float = -18.0,
    atr_stop_mult: float = 2.0,
    tp_rr_ratio: float = 2.5,
    use_trailing_stop: bool = True,
    commission_bps: float = 5.0,
    slippage_bps: float = 3.0,
) -> Dict[str, Any]:
    """Execute bar-by-bar long-only backtest with next-open / close execution & risk sizing."""
    if df is None or len(df) < 60:
        raise ValueError("Need at least 60 historical bars to run backtest")

    scores = _compute_signal_series(df, strategy).to_numpy(dtype=float)
    atr_arr = _atr(df, 14).to_numpy(dtype=float)
    closes = df["Close"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    dates = [d.strftime("%Y-%m-%d") for d in df.index]

    slip = slippage_bps / 10_000.0
    comm = commission_bps / 10_000.0
    cash = float(initial_capital)
    qty = 0.0
    entry_price = 0.0
    stop_loss = 0.0
    take_profit = 0.0
    highest_px = 0.0
    entry_date = ""

    trades: List[Dict[str, Any]] = []
    equity_curve: List[Dict[str, Any]] = []
    start_idx = 50
    bh_start = closes[start_idx]

    for i in range(start_idx, len(df)):
        px = closes[i]
        hi = highs[i]
        lo = lows[i]
        atr = max(atr_arr[i], px * 0.005)
        sc = scores[i - 1]  # decide using previous bar close (no lookahead)

        # Manage open position
        if qty > 0:
            highest_px = max(highest_px, hi)
            if use_trailing_stop and highest_px >= entry_price + atr:
                cand = highest_px - atr * max(atr_stop_mult, 1.8)
                if highest_px >= entry_price + 1.8 * atr:
                    cand = max(cand, entry_price * 1.002)
                stop_loss = max(stop_loss, cand)

            exit_reason = None
            exit_px = px
            if lo <= stop_loss:
                exit_px = stop_loss * (1.0 - slip)
                exit_reason = "Stop-Loss"
            elif hi >= take_profit:
                exit_px = take_profit * (1.0 - slip)
                exit_reason = "Take-Profit"
            elif sc <= sell_threshold:
                exit_px = px * (1.0 - slip)
                exit_reason = "Signal Exit"

            if exit_reason:
                gross = exit_px * qty
                fee = gross * comm
                cash += gross - fee
                pnl = (exit_px - entry_price) * qty - fee
                pnl_pct = ((exit_px / entry_price) - 1.0) * 100.0
                trades.append({
                    "entry_date": entry_date,
                    "exit_date": dates[i],
                    "entry_price": round(entry_price, 4),
                    "exit_price": round(exit_px, 4),
                    "quantity": round(qty, 4),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "reason": exit_reason,
                })
                qty = 0.0

        # Open new position if flat
        if qty == 0 and sc >= buy_threshold:
            fill = px * (1.0 + slip)
            stop_dist = atr * atr_stop_mult
            equity_now = cash
            risk_usd = equity_now * (risk_per_trade_pct / 100.0)
            q_risk = risk_usd / max(stop_dist, 1e-9)
            q_cash = (equity_now * 0.95) / fill
            order_qty = min(q_risk, q_cash)
            cost = order_qty * fill * (1.0 + comm)
            if order_qty > 0 and cost <= cash:
                cash -= cost
                qty = order_qty
                entry_price = fill
                stop_loss = max(0.0001, fill - stop_dist)
                take_profit = fill + stop_dist * tp_rr_ratio
                highest_px = fill
                entry_date = dates[i]

        total_eq = cash + qty * px
        bh_eq = initial_capital * (px / bh_start)
        equity_curve.append({
            "date": dates[i],
            "equity": round(total_eq, 2),
            "buy_hold": round(bh_eq, 2),
        })

    # Close any residual open position at final close
    final_px = closes[-1]
    if qty > 0:
        exit_px = final_px * (1.0 - slip)
        fee = exit_px * qty * comm
        cash += exit_px * qty - fee
        pnl = (exit_px - entry_price) * qty - fee
        trades.append({
            "entry_date": entry_date,
            "exit_date": dates[-1],
            "entry_price": round(entry_price, 4),
            "exit_price": round(exit_px, 4),
            "quantity": round(qty, 4),
            "pnl": round(pnl, 2),
            "pnl_pct": round(((exit_px / entry_price) - 1.0) * 100.0, 2),
            "reason": "End of Period",
        })
        equity_curve[-1]["equity"] = round(cash, 2)

    eq_arr = np.array([p["equity"] for p in equity_curve], dtype=float)
    final_eq = float(eq_arr[-1])
    total_ret = ((final_eq / initial_capital) - 1.0) * 100.0
    bh_ret = ((closes[-1] / bh_start) - 1.0) * 100.0

    rets = np.diff(eq_arr) / np.maximum(eq_arr[:-1], 1e-9)
    sharpe = float((np.mean(rets) / np.std(rets)) * math.sqrt(252)) if len(rets) > 2 and np.std(rets) > 0 else 0.0
    down_rets = rets[rets < 0]
    sortino = float((np.mean(rets) / np.std(down_rets)) * math.sqrt(252)) if len(down_rets) > 2 and np.std(down_rets) > 0 else 0.0

    peaks = np.maximum.accumulate(eq_arr)
    dd_arr = (eq_arr - peaks) / np.maximum(peaks, 1e-9) * 100.0
    max_dd = float(np.min(dd_arr))

    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    win_rate = (len(wins) / len(trades) * 100.0) if trades else 0.0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)
    avg_win = (gross_win / len(wins)) if wins else 0.0
    avg_loss = (-gross_loss / len(losses)) if losses else 0.0

    # Downsample curve if very long for snappy UI rendering
    step = max(1, len(equity_curve) // 250)
    sampled_curve = equity_curve[::step]
    if sampled_curve[-1] != equity_curve[-1]:
        sampled_curve.append(equity_curve[-1])

    return {
        "symbol": symbol,
        "strategy": strategy,
        "bars_tested": len(equity_curve),
        "start_date": dates[start_idx],
        "end_date": dates[-1],
        "metrics": {
            "initial_capital": round(initial_capital, 2),
            "final_equity": round(final_eq, 2),
            "total_return_pct": round(total_ret, 2),
            "buy_hold_return_pct": round(bh_ret, 2),
            "alpha_pct": round(total_ret - bh_ret, 2),
            "sharpe_ratio": round(sharpe, 2),
            "sortino_ratio": round(sortino, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "total_trades": len(trades),
            "win_rate_pct": round(win_rate, 1),
            "profit_factor": round(pf, 2),
            "avg_win_usd": round(avg_win, 2),
            "avg_loss_usd": round(avg_loss, 2),
        },
        "equity_curve": sampled_curve,
        "trades": trades[-100:],
    }
