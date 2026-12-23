"""Signal Combination Engine: blends Technical, Fundamental & Macro into actionable trade plans."""

from __future__ import annotations

from typing import Any, Dict, List

from config import BotConfig


def combine_signals(
    symbol: str,
    asset_class: str,
    technical: Dict[str, Any],
    fundamental: Dict[str, Any],
    macro: Dict[str, Any],
    config: BotConfig,
    account_equity: float = 100_000.0,
) -> Dict[str, Any]:
    """Produce composite score, action, confidence, and ATR-based entry/stop/target plan."""
    ta_score = float(technical.get("score", 0.0))
    fa_score = float(fundamental.get("score", 0.0))
    macro_score = float(macro.get("score", 0.0))

    # Adjust weights gracefully by asset class (Forex/Commodities rely more on TA + Macro)
    tw = config.technical_weight
    fw = config.fundamental_weight
    mw = config.macro_weight
    if asset_class in {"forex", "commodity"}:
        tw, fw, mw = max(tw, 0.60), min(fw, 0.20), max(mw, 0.20)
    elif asset_class == "crypto":
        tw, fw, mw = max(tw, 0.62), min(fw, 0.26), max(mw, 0.12)

    total_w = max(tw + fw + mw, 1e-9)
    tw, fw, mw = tw / total_w, fw / total_w, mw / total_w

    composite = max(-100.0, min(100.0, tw * ta_score + fw * fa_score + mw * macro_score))
    composite = round(composite, 1)

    # Confidence measures magnitude + alignment between TA, FA and Macro
    agree_ta_fa = (ta_score >= 0 and fa_score >= 0) or (ta_score <= 0 and fa_score <= 0)
    alignment_bonus = 18.0 if agree_ta_fa else -10.0
    if abs(ta_score) > 15 and abs(fa_score) > 15 and agree_ta_fa:
        alignment_bonus += 8.0
    raw_conf = min(98.0, abs(composite) * 1.15 + 26.0 + alignment_bonus)
    confidence = round(max(12.0, raw_conf), 1)

    if composite >= config.strong_buy_threshold:
        action = "STRONG BUY"
    elif composite >= config.buy_threshold:
        action = "BUY"
    elif composite <= config.strong_sell_threshold:
        action = "STRONG SELL"
    elif composite <= config.sell_threshold:
        action = "SELL"
    else:
        action = "HOLD"

    ind = technical.get("indicators", {})
    price = float(ind.get("price") or 0.0)
    atr = float(ind.get("atr14") or (price * 0.02))
    atr = max(atr, price * 0.0025)  # floor stop distance at 0.25%
    stop_dist = atr * config.atr_stop_multiplier

    is_bearish = action in {"SELL", "STRONG SELL"}
    if is_bearish:
        stop_loss = price + stop_dist
        tp1 = max(0.0001, price - stop_dist * config.tp1_rr_ratio)
        tp2 = max(0.0001, price - stop_dist * config.tp2_rr_ratio)
    else:
        stop_loss = max(0.0001, price - stop_dist)
        tp1 = price + stop_dist * config.tp1_rr_ratio
        tp2 = price + stop_dist * config.tp2_rr_ratio

    # Suggested position size by fixed-risk rule capped by max_position_pct
    risk_budget = account_equity * (config.max_risk_per_trade_pct / 100.0)
    qty_by_risk = risk_budget / max(stop_dist, 1e-9)
    max_notional = account_equity * (config.max_position_pct / 100.0)
    qty_by_cap = max_notional / max(price, 1e-9)
    suggested_qty = min(qty_by_risk, qty_by_cap)
    # Round crypto/fx cleanly, equities to 4 decimals (fractional) or whole shares for high notionals
    if price >= 1000:
        suggested_qty = round(suggested_qty, 4)
    elif price < 5:
        suggested_qty = round(suggested_qty, 2)
    else:
        suggested_qty = round(suggested_qty, 3)

    suggested_notional = round(suggested_qty * price, 2)
    risk_dollars = round(suggested_qty * stop_dist, 2)

    # Combine top key reasons
    rationale: List[str] = []
    rationale.append(
        f"Blend: TA {ta_score:+.1f} ({tw*100:.0f}%) · FA {fa_score:+.1f} ({fw*100:.0f}%) · Macro {macro_score:+.1f} ({mw*100:.0f}%)"
    )
    if agree_ta_fa and abs(ta_score) > 10 and abs(fa_score) > 10:
        rationale.append("Technical & Fundamental signals are aligned")
    elif not agree_ta_fa and abs(ta_score) > 15 and abs(fa_score) > 15:
        rationale.append("Divergence: Technicals and Fundamentals disagree — reduced conviction")

    for r in (technical.get("reasons") or [])[:4]:
        rationale.append(f"[TA] {r}")
    for r in (fundamental.get("reasons") or [])[:3]:
        rationale.append(f"[FA] {r}")

    return {
        "symbol": symbol,
        "asset_class": asset_class,
        "action": action,
        "composite_score": composite,
        "confidence": confidence,
        "weights": {
            "technical": round(tw, 2),
            "fundamental": round(fw, 2),
            "macro": round(mw, 2),
        },
        "scores": {
            "technical": ta_score,
            "fundamental": fa_score,
            "macro": macro_score,
        },
        "trade_plan": {
            "entry": round(price, 4),
            "stop_loss": round(stop_loss, 4),
            "take_profit_1": round(tp1, 4),
            "take_profit_2": round(tp2, 4),
            "stop_distance_pct": round((stop_dist / max(price, 1e-9)) * 100.0, 2),
            "rr_tp1": config.tp1_rr_ratio,
            "rr_tp2": config.tp2_rr_ratio,
            "suggested_qty": suggested_qty,
            "suggested_notional_usd": suggested_notional,
            "max_risk_usd": risk_dollars,
        },
        "rationale": rationale,
    }
