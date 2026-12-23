"""SQLite-backed Paper Trading Broker with realistic slippage, commissions, SL/TP & equity history."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DB_PATH, DEFAULT_WATCHLIST, BotConfig, infer_asset_class


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class PaperBroker:
    """Thread-safe simulated broker persisted in SQLite."""

    def __init__(self, config: BotConfig, db_path: Path = DB_PATH) -> None:
        self.config = config
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS account (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    cash REAL NOT NULL,
                    initial_capital REAL NOT NULL,
                    peak_equity REAL NOT NULL,
                    day_start_equity REAL NOT NULL,
                    day_marker TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS positions (
                    symbol TEXT PRIMARY KEY,
                    asset_class TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    entry_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    highest_price REAL NOT NULL,
                    stop_loss REAL,
                    take_profit REAL,
                    opened_at TEXT NOT NULL,
                    reason TEXT
                );
                CREATE TABLE IF NOT EXISTS trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    price REAL NOT NULL,
                    gross_value REAL NOT NULL,
                    commission REAL NOT NULL,
                    pnl REAL,
                    pnl_pct REAL,
                    reason TEXT,
                    timestamp TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS equity_curve (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    equity REAL NOT NULL,
                    cash REAL NOT NULL,
                    invested REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS watchlist (
                    symbol TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    asset_class TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )
            row = conn.execute("SELECT id FROM account WHERE id = 1").fetchone()
            if not row:
                now = _now_iso()
                today = now[:10]
                cap = float(self.config.initial_capital)
                conn.execute(
                    "INSERT INTO account (id, cash, initial_capital, peak_equity, day_start_equity, day_marker, updated_at) "
                    "VALUES (1, ?, ?, ?, ?, ?, ?)",
                    (cap, cap, cap, cap, today, now),
                )
                conn.execute(
                    "INSERT INTO equity_curve (timestamp, equity, cash, invested) VALUES (?, ?, ?, 0.0)",
                    (now, cap, cap),
                )
            wl_count = conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0]
            if wl_count == 0:
                conn.executemany(
                    "INSERT OR IGNORE INTO watchlist (symbol, name, asset_class) VALUES (?, ?, ?)",
                    [(w["symbol"], w["name"], w["asset_class"]) for w in DEFAULT_WATCHLIST],
                )
            conn.commit()

    def log(self, level: str, message: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO logs (timestamp, level, message) VALUES (?, ?, ?)",
                (_now_iso(), level.upper(), message[:400]),
            )
            conn.execute(
                "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 250)"
            )
            conn.commit()

    def get_logs(self, limit: int = 80) -> List[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT timestamp, level, message FROM logs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_watchlist(self) -> List[Dict[str, str]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT symbol, name, asset_class FROM watchlist ORDER BY asset_class, symbol").fetchall()
            return [dict(r) for r in rows]

    def add_watchlist(self, symbol: str, name: Optional[str] = None, asset_class: Optional[str] = None) -> Dict[str, str]:
        sym = symbol.upper().strip()
        ac = (asset_class or infer_asset_class(sym)).lower()
        nm = (name or sym).strip()
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO watchlist (symbol, name, asset_class) VALUES (?, ?, ?)",
                (sym, nm, ac),
            )
            conn.commit()
        self.log("INFO", f"Added {sym} ({ac}) to watchlist")
        return {"symbol": sym, "name": nm, "asset_class": ac}

    def remove_watchlist(self, symbol: str) -> None:
        sym = symbol.upper().strip()
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM watchlist WHERE symbol = ?", (sym,))
            conn.commit()
        self.log("INFO", f"Removed {sym} from watchlist")

    def reset_account(self, initial_capital: float) -> None:
        cap = float(initial_capital)
        now = _now_iso()
        today = now[:10]
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM positions")
            conn.execute("DELETE FROM trades")
            conn.execute("DELETE FROM equity_curve")
            conn.execute(
                "UPDATE account SET cash=?, initial_capital=?, peak_equity=?, day_start_equity=?, day_marker=?, updated_at=? WHERE id=1",
                (cap, cap, cap, cap, today, now),
            )
            conn.execute(
                "INSERT INTO equity_curve (timestamp, equity, cash, invested) VALUES (?, ?, ?, 0.0)",
                (now, cap, cap),
            )
            conn.commit()
        self.log("WARN", f"Paper account reset to ${cap:,.2f}")

    def execute_order(
        self,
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

        with self._lock, self._conn() as conn:
            acct = conn.execute("SELECT * FROM account WHERE id = 1").fetchone()
            cash = float(acct["cash"])
            if side == "BUY":
                total_cost = gross + commission
                if total_cost > cash:
                    raise ValueError(f"Insufficient cash: need ${total_cost:,.2f}, have ${cash:,.2f}")
                existing = conn.execute("SELECT * FROM positions WHERE symbol = ?", (sym,)).fetchone()
                if existing:
                    old_q = float(existing["quantity"])
                    old_px = float(existing["entry_price"])
                    new_q = old_q + quantity
                    new_px = (old_q * old_px + quantity * fill_price) / new_q
                    conn.execute(
                        "UPDATE positions SET quantity=?, entry_price=?, current_price=?, highest_price=?, "
                        "stop_loss=COALESCE(?, stop_loss), take_profit=COALESCE(?, take_profit) WHERE symbol=?",
                        (new_q, new_px, fill_price, max(float(existing["highest_price"]), fill_price), stop_loss, take_profit, sym),
                    )
                else:
                    conn.execute(
                        "INSERT INTO positions (symbol, asset_class, quantity, entry_price, current_price, highest_price, stop_loss, take_profit, opened_at, reason) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (sym, ac, quantity, fill_price, fill_price, fill_price, stop_loss, take_profit, now, reason),
                    )
                new_cash = cash - total_cost
                pnl, pnl_pct = None, None
            elif side == "SELL":
                existing = conn.execute("SELECT * FROM positions WHERE symbol = ?", (sym,)).fetchone()
                if not existing:
                    raise ValueError(f"No open position in {sym} to sell")
                held_q = float(existing["quantity"])
                sell_q = min(quantity, held_q)
                gross = fill_price * sell_q
                commission = gross * comm_rate
                entry_px = float(existing["entry_price"])
                pnl = (fill_price - entry_px) * sell_q - commission
                pnl_pct = ((fill_price / entry_px) - 1.0) * 100.0 if entry_px > 0 else 0.0
                if sell_q >= held_q * 0.9999:
                    conn.execute("DELETE FROM positions WHERE symbol = ?", (sym,))
                else:
                    conn.execute("UPDATE positions SET quantity = ? WHERE symbol = ?", (held_q - sell_q, sym))
                quantity = sell_q
                new_cash = cash + gross - commission
            else:
                raise ValueError(f"Unsupported side: {side}")

            conn.execute("UPDATE account SET cash = ?, updated_at = ? WHERE id = 1", (new_cash, now))
            conn.execute(
                "INSERT INTO trades (symbol, side, quantity, price, gross_value, commission, pnl, pnl_pct, reason, timestamp) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (sym, side, round(quantity, 6), round(fill_price, 4), round(gross, 2), round(commission, 2),
                 round(pnl, 2) if pnl is not None else None, round(pnl_pct, 2) if pnl_pct is not None else None,
                 reason[:240], now),
            )
            conn.commit()

        self._snapshot_equity_unlocked()
        pnl_txt = f" | PnL ${pnl:+,.2f} ({pnl_pct:+.2f}%)" if pnl is not None else ""
        self.log("TRADE", f"{side} {quantity:.4g} {sym} @ ${fill_price:,.4g}{pnl_txt} ({reason[:80]})")
        return {
            "symbol": sym,
            "side": side,
            "quantity": round(quantity, 6),
            "fill_price": round(fill_price, 4),
            "gross_value": round(gross, 2),
            "commission": round(commission, 2),
            "pnl": round(pnl, 2) if pnl is not None else None,
            "pnl_pct": round(pnl_pct, 2) if pnl_pct is not None else None,
            "timestamp": now,
        }

    def update_market_prices(self, price_map: Dict[str, float], trailing_updater=None, atr_map: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
        """Update mark-to-market prices, ratchet trailing stops, and auto-close SL/TP hits."""
        closed: List[Dict[str, Any]] = []
        to_close: List[Dict[str, Any]] = []
        atr_map = atr_map or {}

        with self._lock, self._conn() as conn:
            rows = conn.execute("SELECT * FROM positions").fetchall()
            for row in rows:
                sym = row["symbol"]
                if sym not in price_map or price_map[sym] <= 0:
                    continue
                px = float(price_map[sym])
                hi = max(float(row["highest_price"]), px)
                sl = float(row["stop_loss"]) if row["stop_loss"] is not None else None
                tp = float(row["take_profit"]) if row["take_profit"] is not None else None
                entry = float(row["entry_price"])

                if trailing_updater and sl is not None:
                    new_sl = trailing_updater(entry, px, sl, hi, float(atr_map.get(sym, 0.0)))
                    if new_sl > sl:
                        sl = new_sl

                conn.execute(
                    "UPDATE positions SET current_price=?, highest_price=?, stop_loss=? WHERE symbol=?",
                    (px, hi, sl, sym),
                )

                if sl is not None and px <= sl:
                    to_close.append({"symbol": sym, "price": px, "quantity": float(row["quantity"]), "reason": f"Stop-loss triggered @ ${sl:,.4g}"})
                elif tp is not None and px >= tp:
                    to_close.append({"symbol": sym, "price": px, "quantity": float(row["quantity"]), "reason": f"Take-profit target hit @ ${tp:,.4g}"})
            conn.commit()

        for item in to_close:
            try:
                res = self.execute_order(
                    item["symbol"], "SELL", item["price"], item["quantity"], reason=item["reason"]
                )
                closed.append(res)
            except Exception as exc:
                self.log("ERROR", f"Auto-exit failed for {item['symbol']}: {exc}")

        self._snapshot_equity_unlocked()
        return closed

    def _snapshot_equity_unlocked(self) -> None:
        now = _now_iso()
        today = now[:10]
        with self._lock, self._conn() as conn:
            acct = conn.execute("SELECT * FROM account WHERE id = 1").fetchone()
            cash = float(acct["cash"])
            invested = float(
                conn.execute("SELECT COALESCE(SUM(quantity * current_price), 0.0) FROM positions").fetchone()[0]
            )
            equity = cash + invested
            peak = max(float(acct["peak_equity"]), equity)
            day_start = float(acct["day_start_equity"])
            day_marker = acct["day_marker"]
            if day_marker != today:
                day_start = equity
                day_marker = today
            conn.execute(
                "UPDATE account SET peak_equity=?, day_start_equity=?, day_marker=?, updated_at=? WHERE id=1",
                (peak, day_start, day_marker, now),
            )
            conn.execute(
                "INSERT INTO equity_curve (timestamp, equity, cash, invested) VALUES (?, ?, ?, ?)",
                (now, round(equity, 2), round(cash, 2), round(invested, 2)),
            )
            conn.execute(
                "DELETE FROM equity_curve WHERE id NOT IN (SELECT id FROM equity_curve ORDER BY id DESC LIMIT 1000)"
            )
            conn.commit()

    def get_portfolio_summary(self) -> Dict[str, Any]:
        with self._lock, self._conn() as conn:
            acct = conn.execute("SELECT * FROM account WHERE id = 1").fetchone()
            pos_rows = conn.execute("SELECT * FROM positions ORDER BY opened_at DESC").fetchall()
            trade_rows = conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 150").fetchall()
            curve_rows = conn.execute("SELECT timestamp, equity, cash, invested FROM equity_curve ORDER BY id ASC").fetchall()

        cash = float(acct["cash"])
        initial = float(acct["initial_capital"])
        peak = float(acct["peak_equity"])
        day_start = float(acct["day_start_equity"])

        positions: List[Dict[str, Any]] = []
        invested = 0.0
        unrealized_pnl = 0.0
        for r in pos_rows:
            qty = float(r["quantity"])
            ep = float(r["entry_price"])
            cp = float(r["current_price"])
            val = qty * cp
            upnl = (cp - ep) * qty
            upnl_pct = ((cp / ep) - 1.0) * 100.0 if ep > 0 else 0.0
            invested += val
            unrealized_pnl += upnl
            positions.append({
                "symbol": r["symbol"],
                "asset_class": r["asset_class"],
                "quantity": round(qty, 6),
                "entry_price": round(ep, 4),
                "current_price": round(cp, 4),
                "market_value": round(val, 2),
                "unrealized_pnl": round(upnl, 2),
                "unrealized_pnl_pct": round(upnl_pct, 2),
                "stop_loss": round(float(r["stop_loss"]), 4) if r["stop_loss"] is not None else None,
                "take_profit": round(float(r["take_profit"]), 4) if r["take_profit"] is not None else None,
                "opened_at": r["opened_at"],
                "reason": r["reason"],
            })

        equity = cash + invested
        total_pnl = equity - initial
        total_pnl_pct = ((equity / initial) - 1.0) * 100.0 if initial > 0 else 0.0
        daily_pnl = equity - day_start
        daily_pnl_pct = ((equity / day_start) - 1.0) * 100.0 if day_start > 0 else 0.0
        drawdown_pct = ((equity - peak) / peak * 100.0) if peak > 0 else 0.0

        trades = [dict(r) for r in trade_rows]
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
            "equity_curve": [dict(r) for r in curve_rows],
        }
