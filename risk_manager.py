"""Portfolio-level Risk Manager enforcing drawdown limits, exposure caps, and trailing stops."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from config import BotConfig


class RiskManager:
    """Evaluates whether proposed trades pass portfolio risk constraints."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config

    def check_entry_allowed(
        self,
        symbol: str,
        side: str,
        notional_usd: float,
        stop_loss: float,
        entry_price: float,
        quantity: float,
        portfolio: Dict[str, Any],
    ) -> Tuple[bool, str]:
        """Return (allowed, reason)."""
        if side == "SELL" and not self.config.allow_short_selling:
            positions = {p["symbol"]: p for p in portfolio.get("positions", [])}
            if symbol not in positions:
                return False, "Short selling disabled in settings"
            return True, "Closing existing long position"

        equity = float(portfolio.get("equity", 0.0))
        cash = float(portfolio.get("cash", 0.0))
        peak_equity = float(portfolio.get("peak_equity", equity))
        daily_pnl_pct = float(portfolio.get("daily_pnl_pct", 0.0))
        positions: List[Dict[str, Any]] = portfolio.get("positions", [])

        # Circuit breakers
        if daily_pnl_pct <= -abs(self.config.daily_loss_limit_pct):
            return False, f"Daily loss limit hit ({daily_pnl_pct:.2f}% <= -{self.config.daily_loss_limit_pct:.1f}%)"

        dd_pct = ((equity - peak_equity) / max(peak_equity, 1e-9)) * 100.0
        if dd_pct <= -abs(self.config.max_drawdown_limit_pct):
            return False, f"Max drawdown kill-switch active ({dd_pct:.2f}%)"

        # Already holding symbol?
        if any(p["symbol"] == symbol for p in positions):
            return False, f"Already holding {symbol}"

        if len(positions) >= self.config.max_open_positions:
            return False, f"Max open positions reached ({len(positions)}/{self.config.max_open_positions})"

        if notional_usd > cash * 0.995:
            return False, f"Insufficient cash (${cash:,.2f} available vs ${notional_usd:,.2f} needed)"

        max_pos_usd = equity * (self.config.max_position_pct / 100.0)
        if notional_usd > max_pos_usd * 1.05:
            return False, f"Exceeds max position size ({self.config.max_position_pct:.1f}% of equity)"

        if stop_loss and entry_price > 0 and stop_loss < entry_price:
            risk_usd = (entry_price - stop_loss) * quantity
            max_risk_usd = equity * (self.config.max_risk_per_trade_pct / 100.0)
            if risk_usd > max_risk_usd * 1.25:
                return False, f"Trade risk ${risk_usd:,.0f} exceeds max ${max_risk_usd:,.0f}"

        return True, "Approved by risk manager"

    def compute_trailing_stop(
        self,
        entry_price: float,
        current_price: float,
        current_stop: float,
        highest_price: float,
        atr: float,
    ) -> float:
        """Ratchet trailing stop upward only (never widens risk)."""
        if not self.config.trailing_stop_enabled or atr <= 0:
            return current_stop
        # Activate trailing stop once price moves at least 1 ATR in favor
        if highest_price >= entry_price + atr:
            candidate = highest_price - atr * self.config.trailing_stop_atr_mult
            # Also lock in break-even once price reaches +1.8 ATR
            if highest_price >= entry_price + atr * 1.8:
                candidate = max(candidate, entry_price * 1.002)
            if candidate > current_stop and candidate < current_price:
                return round(candidate, 4)
        return current_stop
