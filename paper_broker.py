"""SQLAlchemy-backed Multi-User Paper Trading Broker with realistic slippage, commissions, SL/TP & equity history."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from config import DEFAULT_WATCHLIST, BotConfig, infer_asset_class
from database import init_db, session_scope
from db_models import (
    Account,
    ActivityLog,
    BotSetting,
    EquitySnapshot,
    Position,
    Trade,
    User,
    WatchlistItem,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class PaperBroker:
    """Thread-safe multi-user simulated broker persisted through SQLAlchemy ORM."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        init_db()

    def ensure_user_workspace(self, user_id: int, initial_capital: Optional[float] = None) -> None:
        """Provision account, default watchlist, settings, and initial equity snapshot for a user."""
        cap = float(initial_capital or self.config.initial_capital)
        now = _now_iso()
        today = now[:10]
        with self._lock, session_scope() as db:
            acct = db.execute(select(Account).where(Account.user_id == user_id)).scalar_one_or_none()
            if not acct:
                db.add(
                    Account(
                        user_id=user_id,
                        cash=cap,
                        initial_capital=cap,
                        peak_equity=cap,
                        day_start_equity=cap,
                        day_marker=today,
                        updated_at=now,
                    )
                )
                db.add(
                    EquitySnapshot(
                        user_id=user_id,
                        timestamp=now,
                        equity=cap,
                        cash=cap,
                        invested=0.0,
                    )
                )
            wl_count = db.execute(
                select(func.count(WatchlistItem.id)).where(WatchlistItem.user_id == user_id)
            ).scalar_one()
            if wl_count == 0:
                for w in DEFAULT_WATCHLIST:
                    db.add(
                        WatchlistItem(
                            user_id=user_id,
                            symbol=w["symbol"],
                            name=w["name"],
                            asset_class=w["asset_class"],
                        )
                    )
            st = db.execute(select(BotSetting).where(BotSetting.user_id == user_id)).scalar_one_or_none()
            if not st:
                db.add(
                    BotSetting(
                        user_id=user_id,
                        auto_trade_enabled=False,
                        config_json=json.dumps(self.config.to_dict()),
                        updated_at=now,
                    )
                )

    def get_user_ids(self) -> List[int]:
        with session_scope() as db:
            return list(db.execute(select(User.id).where(User.is_active.is_(True))).scalars().all())

    def get_default_user_id(self) -> Optional[int]:
        with session_scope() as db:
            uid = db.execute(select(User.id).order_by(User.id.asc()).limit(1)).scalar_one_or_none()
            return int(uid) if uid is not None else None

    def get_user_settings(self, user_id: int) -> Dict[str, Any]:
        with session_scope() as db:
            st = db.execute(select(BotSetting).where(BotSetting.user_id == user_id)).scalar_one_or_none()
            base = self.config.to_dict()
            if st and st.config_json:
                try:
                    saved = json.loads(st.config_json)
                    base.update(saved)
                except json.JSONDecodeError:
                    pass
                base["auto_trade_enabled"] = bool(st.auto_trade_enabled)
            return base

    def update_user_settings(self, user_id: int, patch: Dict[str, Any]) -> Dict[str, Any]:
        now = _now_iso()
        current = self.get_user_settings(user_id)
        for key, value in patch.items():
            if key in current:
                expected_type = type(current[key])
                try:
                    if expected_type is bool:
                        current[key] = bool(value)
                    elif expected_type is int:
                        current[key] = int(value)
                    elif expected_type is float:
                        current[key] = float(value)
                    elif expected_type is str:
                        current[key] = str(value)
                except (ValueError, TypeError):
                    pass
        with self._lock, session_scope() as db:
            st = db.execute(select(BotSetting).where(BotSetting.user_id == user_id)).scalar_one_or_none()
            if not st:
                st = BotSetting(
                    user_id=user_id,
                    auto_trade_enabled=bool(current.get("auto_trade_enabled", False)),
                    config_json=json.dumps(current),
                    updated_at=now,
                )
                db.add(st)
            else:
                st.auto_trade_enabled = bool(current.get("auto_trade_enabled", False))
                st.config_json = json.dumps(current)
                st.updated_at = now
        self.log("INFO", f"Updated bot settings: {list(patch.keys())}", user_id=user_id)
        return current

    def log(self, level: str, message: str, user_id: Optional[int] = None) -> None:
        with self._lock, session_scope() as db:
            db.add(
                ActivityLog(
                    user_id=user_id,
                    timestamp=_now_iso(),
                    level=level.upper(),
                    message=message[:420],
                )
            )
            # Keep logs bounded per user/global bucket
            keep_ids = list(
                db.execute(
                    select(ActivityLog.id)
                    .where(ActivityLog.user_id == user_id if user_id is not None else ActivityLog.user_id.is_(None))
                    .order_by(ActivityLog.id.desc())
                    .limit(250)
                ).scalars().all()
            )
            if keep_ids:
                db.execute(
                    delete(ActivityLog).where(
                        ActivityLog.user_id == user_id if user_id is not None else ActivityLog.user_id.is_(None),
                        ActivityLog.id.notin_(keep_ids),
                    )
                )

    def get_logs(self, user_id: Optional[int] = None, limit: int = 80) -> List[Dict[str, Any]]:
        with session_scope() as db:
            stmt = select(ActivityLog)
            if user_id is not None:
                stmt = stmt.where((ActivityLog.user_id == user_id) | (ActivityLog.user_id.is_(None)))
            rows = db.execute(stmt.order_by(ActivityLog.id.desc()).limit(limit)).scalars().all()
            return [
                {"timestamp": r.timestamp, "level": r.level, "message": r.message}
                for r in rows
            ]

    def get_watchlist(self, user_id: Optional[int] = None) -> List[Dict[str, str]]:
        if user_id is None:
            return [dict(w) for w in DEFAULT_WATCHLIST]
        with session_scope() as db:
            rows = db.execute(
                select(WatchlistItem)
                .where(WatchlistItem.user_id == user_id)
                .order_by(WatchlistItem.asset_class.asc(), WatchlistItem.symbol.asc())
            ).scalars().all()
            return [{"symbol": r.symbol, "name": r.name, "asset_class": r.asset_class} for r in rows]

    def get_all_watched_symbols(self) -> List[Dict[str, str]]:
        seen: Dict[str, Dict[str, str]] = {w["symbol"]: dict(w) for w in DEFAULT_WATCHLIST}
        with session_scope() as db:
            for r in db.execute(select(WatchlistItem)).scalars().all():
                if r.symbol not in seen:
                    seen[r.symbol] = {"symbol": r.symbol, "name": r.name, "asset_class": r.asset_class}
        return list(seen.values())

    def add_watchlist(
        self,
        user_id: int,
        symbol: str,
        name: Optional[str] = None,
        asset_class: Optional[str] = None,
    ) -> Dict[str, str]:
        sym = symbol.upper().strip()
        ac = (asset_class or infer_asset_class(sym)).lower()
        nm = (name or sym).strip()
        with self._lock, session_scope() as db:
            existing = db.execute(
                select(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.symbol == sym)
            ).scalar_one_or_none()
            if existing:
                existing.name = nm
                existing.asset_class = ac
            else:
                db.add(WatchlistItem(user_id=user_id, symbol=sym, name=nm, asset_class=ac))
        self.log("INFO", f"Added {sym} ({ac}) to watchlist", user_id=user_id)
        return {"symbol": sym, "name": nm, "asset_class": ac}

    def remove_watchlist(self, user_id: int, symbol: str) -> None:
        sym = symbol.upper().strip()
        with self._lock, session_scope() as db:
            db.execute(
                delete(WatchlistItem).where(WatchlistItem.user_id == user_id, WatchlistItem.symbol == sym)
            )
        self.log("INFO", f"Removed {sym} from watchlist", user_id=user_id)

    def reset_account(self, user_id: int, initial_capital: float) -> None:
        cap = float(initial_capital)
        now = _now_iso()
        today = now[:10]
        with self._lock, session_scope() as db:
            db.execute(delete(Position).where(Position.user_id == user_id))
            db.execute(delete(Trade).where(Trade.user_id == user_id))
            db.execute(delete(EquitySnapshot).where(EquitySnapshot.user_id == user_id))
            acct = db.execute(select(Account).where(Account.user_id == user_id)).scalar_one_or_none()
            if acct:
                acct.cash = cap
                acct.initial_capital = cap
                acct.peak_equity = cap
                acct.day_start_equity = cap
                acct.day_marker = today
                acct.updated_at = now
            else:
                db.add(
                    Account(
                        user_id=user_id,
                        cash=cap,
                        initial_capital=cap,
                        peak_equity=cap,
                        day_start_equity=cap,
                        day_marker=today,
                        updated_at=now,
                    )
                )
            db.add(EquitySnapshot(user_id=user_id, timestamp=now, equity=cap, cash=cap, invested=0.0))
        self.log("WARN", f"Paper account reset to ${cap:,.2f}", user_id=user_id)

    def update_position_stops(
        self,
        user_id: int,
        symbol: str,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
    ) -> Dict[str, Any]:
        sym = symbol.upper().strip()
        with self._lock, session_scope() as db:
            pos = db.execute(
                select(Position).where(Position.user_id == user_id, Position.symbol == sym)
            ).scalar_one_or_none()
            if not pos:
                raise ValueError(f"Open position {sym} not found")
            if stop_loss is not None:
                pos.stop_loss = stop_loss
            if take_profit is not None:
                pos.take_profit = take_profit
            out = {
                "symbol": pos.symbol,
                "stop_loss": pos.stop_loss,
                "take_profit": pos.take_profit,
            }
        self.log("INFO", f"Updated stops for {sym}: SL={stop_loss}, TP={take_profit}", user_id=user_id)
        return out

    def execute_order(
        self,
        user_id: int,
        symbol: str,
        side: str,
        price: float,
        quantity: float,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None,
        reason: str = "",
        asset_class: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute a simulated market BUY or SELL with slippage & commission."""
        sym = symbol.upper().strip()
        side = side.upper().strip()
        if price <= 0 or quantity <= 0:
            raise ValueError("Price and quantity must be positive")

        slip = self.config.slippage_bps / 10_000.0
        comm_rate = self.config.commission_bps / 10_000.0
        fill_price = price * (1.0 + slip) if side == "BUY" else price * (1.0 - slip)
        gross = fill_price * quantity
        commission = gross * comm_rate
        now = _now_iso()
        ac = asset_class or infer_asset_class(sym)

        with self._lock, session_scope() as db:
            acct = db.execute(select(Account).where(Account.user_id == user_id)).scalar_one_or_none()
            if not acct:
                raise ValueError("Trading account not found")
            cash = float(acct.cash)

            if side == "BUY":
                total_cost = gross + commission
                if total_cost > cash:
                    raise ValueError(f"Insufficient cash: need ${total_cost:,.2f}, have ${cash:,.2f}")
                existing = db.execute(
                    select(Position).where(Position.user_id == user_id, Position.symbol == sym)
                ).scalar_one_or_none()
                if existing:
                    old_q = float(existing.quantity)
                    old_px = float(existing.entry_price)
                    new_q = old_q + quantity
                    new_px = (old_q * old_px + quantity * fill_price) / new_q
                    existing.quantity = new_q
                    existing.entry_price = new_px
                    existing.current_price = fill_price
                    existing.highest_price = max(float(existing.highest_price), fill_price)
                    if stop_loss is not None:
                        existing.stop_loss = stop_loss
                    if take_profit is not None:
                        existing.take_profit = take_profit
                else:
                    db.add(
                        Position(
                            user_id=user_id,
                            symbol=sym,
                            asset_class=ac,
                            quantity=quantity,
                            entry_price=fill_price,
                            current_price=fill_price,
                            highest_price=fill_price,
                            stop_loss=stop_loss,
                            take_profit=take_profit,
                            opened_at=now,
                            reason=reason[:240],
                        )
                    )
                acct.cash = cash - total_cost
                pnl, pnl_pct = None, None
            elif side == "SELL":
                existing = db.execute(
                    select(Position).where(Position.user_id == user_id, Position.symbol == sym)
                ).scalar_one_or_none()
                if not existing:
                    raise ValueError(f"No open position in {sym} to sell")
                held_q = float(existing.quantity)
                sell_q = min(quantity, held_q)
                gross = fill_price * sell_q
                commission = gross * comm_rate
                entry_px = float(existing.entry_price)
                pnl = (fill_price - entry_px) * sell_q - commission
                pnl_pct = ((fill_price / entry_px) - 1.0) * 100.0 if entry_px > 0 else 0.0
                if sell_q >= held_q * 0.9999:
                    db.delete(existing)
                else:
                    existing.quantity = held_q - sell_q
                quantity = sell_q
                acct.cash = cash + gross - commission
            else:
                raise ValueError(f"Unsupported side: {side}")

            acct.updated_at = now
            trade = Trade(
                user_id=user_id,
                symbol=sym,
                side=side,
                quantity=round(quantity, 6),
                price=round(fill_price, 4),
                gross_value=round(gross, 2),
                commission=round(commission, 2),
                pnl=round(pnl, 2) if pnl is not None else None,
                pnl_pct=round(pnl_pct, 2) if pnl_pct is not None else None,
                reason=reason[:240],
                timestamp=now,
            )
            db.add(trade)
            db.flush()
            trade_id = trade.id
            self._snapshot_equity_in_session(db, user_id, now)

        pnl_txt = f" | PnL ${pnl:+,.2f} ({pnl_pct:+.2f}%)" if pnl is not None else ""
        self.log("TRADE", f"{side} {quantity:.4g} {sym} @ ${fill_price:,.4g}{pnl_txt} ({reason[:80]})", user_id=user_id)
        return {
            "id": trade_id,
            "user_id": user_id,
            "symbol": sym,
            "side": side,
            "quantity": round(quantity, 6),
            "fill_price": round(fill_price, 4),
            "gross_value": round(gross, 2),
            "commission": round(commission, 2),
            "pnl": round(pnl, 2) if pnl is not None else None,
            "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
            "reason": reason[:240],
            "timestamp": now,
        }

    def update_market_prices(
        self,
        price_map: Dict[str, float],
        trailing_updater: Optional[Callable[..., float]] = None,
        atr_map: Optional[Dict[str, float]] = None,
    ) -> List[Dict[str, Any]]:
        """Update mark-to-market prices across all users, ratchet trailing stops, and auto-close SL/TP hits."""
        atr_map = atr_map or {}
        to_close: List[Dict[str, Any]] = []
        affected_users = set()

        with self._lock, session_scope() as db:
            positions = db.execute(select(Position)).scalars().all()
            for pos in positions:
                sym = pos.symbol
                if sym not in price_map or price_map[sym] <= 0:
                    continue
                px = float(price_map[sym])
                pos.current_price = px
                pos.highest_price = max(float(pos.highest_price), px)
                affected_users.add(pos.user_id)

                if trailing_updater and pos.stop_loss is not None:
                    new_sl = trailing_updater(
                        float(pos.entry_price),
                        px,
                        float(pos.stop_loss),
                        float(pos.highest_price),
                        float(atr_map.get(sym, 0.0)),
                    )
                    if new_sl > float(pos.stop_loss):
                        pos.stop_loss = new_sl

                if pos.stop_loss is not None and px <= float(pos.stop_loss):
                    to_close.append({
                        "user_id": pos.user_id,
                        "symbol": sym,
                        "price": px,
                        "quantity": float(pos.quantity),
                        "reason": f"Stop-loss triggered @ ${float(pos.stop_loss):,.4g}",
                    })
                elif pos.take_profit is not None and px >= float(pos.take_profit):
                    to_close.append({
                        "user_id": pos.user_id,
                        "symbol": sym,
                        "price": px,
                        "quantity": float(pos.quantity),
                        "reason": f"Take-profit target hit @ ${float(pos.take_profit):,.4g}",
                    })

            now = _now_iso()
            for uid in affected_users:
                self._snapshot_equity_in_session(db, uid, now)

        closed: List[Dict[str, Any]] = []
        for item in to_close:
            try:
                res = self.execute_order(
                    item["user_id"],
                    item["symbol"],
                    "SELL",
                    item["price"],
                    item["quantity"],
                    reason=item["reason"],
                )
                closed.append(res)
            except Exception as exc:
                self.log("ERROR", f"Auto-exit failed for {item['symbol']}: {exc}", user_id=item["user_id"])
        return closed

    def _snapshot_equity_in_session(self, db: Session, user_id: int, now: str) -> None:
        today = now[:10]
        acct = db.execute(select(Account).where(Account.user_id == user_id)).scalar_one_or_none()
        if not acct:
            return
        invested = float(
            db.execute(
                select(func.coalesce(func.sum(Position.quantity * Position.current_price), 0.0)).where(
                    Position.user_id == user_id
                )
            ).scalar_one()
        )
        cash = float(acct.cash)
        equity = cash + invested
        acct.peak_equity = max(float(acct.peak_equity), equity)
        if acct.day_marker != today:
            acct.day_start_equity = equity
            acct.day_marker = today
        acct.updated_at = now
        db.add(
            EquitySnapshot(
                user_id=user_id,
                timestamp=now,
                equity=round(equity, 2),
                cash=round(cash, 2),
                invested=round(invested, 2),
            )
        )
        keep_ids = list(
            db.execute(
                select(EquitySnapshot.id)
                .where(EquitySnapshot.user_id == user_id)
                .order_by(EquitySnapshot.id.desc())
                .limit(600)
            ).scalars().all()
        )
        if keep_ids:
            db.execute(
                delete(EquitySnapshot).where(
                    EquitySnapshot.user_id == user_id,
                    EquitySnapshot.id.notin_(keep_ids),
                )
            )

    def get_portfolio_summary(self, user_id: int, live_prices: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        self.ensure_user_workspace(user_id)
        with session_scope() as db:
            acct = db.execute(select(Account).where(Account.user_id == user_id)).scalar_one()
            pos_rows = db.execute(
                select(Position).where(Position.user_id == user_id).order_by(Position.opened_at.desc())
            ).scalars().all()
            trade_rows = db.execute(
                select(Trade).where(Trade.user_id == user_id).order_by(Trade.id.desc()).limit(150)
            ).scalars().all()
            curve_rows = db.execute(
                select(EquitySnapshot).where(EquitySnapshot.user_id == user_id).order_by(EquitySnapshot.id.asc())
            ).scalars().all()

            cash = float(acct.cash)
            initial = float(acct.initial_capital)
            peak = float(acct.peak_equity)
            day_start = float(acct.day_start_equity)

            positions: List[Dict[str, Any]] = []
            invested = 0.0
            unrealized_pnl = 0.0
            for r in pos_rows:
                qty = float(r.quantity)
                ep = float(r.entry_price)
                cp = float(live_prices.get(r.symbol, r.current_price)) if live_prices else float(r.current_price)
                val = qty * cp
                upnl = (cp - ep) * qty
                upnl_pct = ((cp / ep) - 1.0) * 100.0 if ep > 0 else 0.0
                invested += val
                unrealized_pnl += upnl
                positions.append({
                    "id": r.id,
                    "symbol": r.symbol,
                    "asset_class": r.asset_class,
                    "quantity": round(qty, 6),
                    "entry_price": round(ep, 4),
                    "current_price": round(cp, 4),
                    "market_value": round(val, 2),
                    "unrealized_pnl": round(upnl, 2),
                    "unrealized_pnl_pct": round(upnl_pct, 2),
                    "stop_loss": round(float(r.stop_loss), 4) if r.stop_loss is not None else None,
                    "take_profit": round(float(r.take_profit), 4) if r.take_profit is not None else None,
                    "opened_at": r.opened_at,
                    "reason": r.reason,
                })

            trades = [
                {
                    "id": t.id,
                    "symbol": t.symbol,
                    "side": t.side,
                    "quantity": t.quantity,
                    "price": t.price,
                    "gross_value": t.gross_value,
                    "commission": t.commission,
                    "pnl": t.pnl,
                    "pnl_pct": t.pnl_pct,
                    "reason": t.reason,
                    "timestamp": t.timestamp,
                }
                for t in trade_rows
            ]
            curve = [
                {"timestamp": c.timestamp, "equity": c.equity, "cash": c.cash, "invested": c.invested}
                for c in curve_rows
            ]

        equity = cash + invested
        peak = max(peak, equity)
        total_pnl = equity - initial
        total_pnl_pct = ((equity / initial) - 1.0) * 100.0 if initial > 0 else 0.0
        daily_pnl = equity - day_start
        daily_pnl_pct = ((equity / day_start) - 1.0) * 100.0 if day_start > 0 else 0.0
        drawdown_pct = ((equity - peak) / peak * 100.0) if peak > 0 else 0.0

        closed_trades = [t for t in trades if t.get("side") == "SELL" and t.get("pnl") is not None]
        wins = [t for t in closed_trades if t["pnl"] > 0]
        losses = [t for t in closed_trades if t["pnl"] <= 0]
        realized_pnl = sum(t["pnl"] for t in closed_trades)
        gross_win = sum(t["pnl"] for t in wins)
        gross_loss = abs(sum(t["pnl"] for t in losses))
        win_rate = (len(wins) / len(closed_trades) * 100.0) if closed_trades else 0.0
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)

        return {
            "initial_capital": round(initial, 2),
            "cash": round(cash, 2),
            "invested": round(invested, 2),
            "equity": round(equity, 2),
            "peak_equity": round(peak, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl_pct, 2),
            "daily_pnl": round(daily_pnl, 2),
            "daily_pnl_pct": round(daily_pnl_pct, 2),
            "unrealized_pnl": round(unrealized_pnl, 2),
            "realized_pnl": round(realized_pnl, 2),
            "drawdown_pct": round(drawdown_pct, 2),
            "win_rate_pct": round(win_rate, 1),
            "profit_factor": round(profit_factor, 2),
            "total_closed_trades": len(closed_trades),
            "positions": positions,
            "trades": trades,
            "equity_curve": curve,
        }
