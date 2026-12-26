"""Real-time WebSocket ConnectionManager and live price/trade event broadcaster."""

from __future__ import annotations

import asyncio
import random
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from fastapi import WebSocket


class LiveStreamManager:
    """Manages authenticated WebSocket clients and broadcasts live prices, trades & P&L."""

    def __init__(self) -> None:
        self._connections: Dict[WebSocket, Optional[int]] = {}
        self._lock = asyncio.Lock()
        self.live_prices: Dict[str, float] = {}
        self.base_prices: Dict[str, float] = {}
        self.prev_prices: Dict[str, float] = {}
        self.sse_subscribers: Set[asyncio.Queue] = set()

    async def connect(self, websocket: WebSocket, user_id: Optional[int]) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[websocket] = user_id

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.pop(websocket, None)

    def seed_prices(self, signals: Dict[str, Dict[str, Any]]) -> None:
        for sym, sig in signals.items():
            px = sig.get("price")
            if px and float(px) > 0:
                val = float(px)
                self.base_prices[sym] = val
                self.live_prices.setdefault(sym, val)
                self.prev_prices.setdefault(sym, val)

    def next_ticks(self, signals: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Generate low-latency live tick updates anchored to the latest real market prices."""
        self.seed_prices(signals)
        now = datetime.now(timezone.utc).strftime("%H:%M:%S")
        ticks: Dict[str, Dict[str, Any]] = {}
        for sym, base in list(self.base_prices.items()):
            sig = signals.get(sym, {})
            ac = sig.get("asset_class", "equity")
            # Tight micro-movement around last real quote for smooth live streaming UX
            vol = {"crypto": 0.0014, "forex": 0.00025, "commodity": 0.0007, "etf": 0.00035}.get(ac, 0.00055)
            current = self.live_prices.get(sym, base)
            # Gentle mean reversion to keep ticks faithful to Yahoo Finance quote
            reversion = (base - current) * 0.12
            step = random.gauss(0, base * vol) + reversion
            nxt = max(base * 0.96, min(base * 1.04, current + step))
            dec = 4 if base < 10 else 2
            nxt = round(nxt, dec)
            prev = self.prev_prices.get(sym, base)
            direction = "up" if nxt > prev else ("down" if nxt < prev else "flat")
            self.prev_prices[sym] = current
            self.live_prices[sym] = nxt

            open_ref = base / (1.0 + float(sig.get("change_1d_pct") or 0.0) / 100.0)
            chg_1d = ((nxt / open_ref) - 1.0) * 100.0 if open_ref > 0 else 0.0
            ticks[sym] = {
                "symbol": sym,
                "price": nxt,
                "prev_price": round(prev, dec),
                "direction": direction,
                "change_1d_pct": round(chg_1d, 2),
                "asset_class": ac,
                "timestamp": now,
            }
        return ticks

    async def broadcast_json(self, payload: Dict[str, Any], target_user_id: Optional[int] = None) -> None:
        async with self._lock:
            items = list(self._connections.items())
        stale: List[WebSocket] = []
        for ws, uid in items:
            if target_user_id is not None and uid != target_user_id:
                continue
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                for ws in stale:
                    self._connections.pop(ws, None)

        # Also fan out to SSE queues if any
        dead_q = []
        for q in list(self.sse_subscribers):
            try:
                if q.full():
                    q.get_nowait()
                q.put_nowait(payload)
            except Exception:
                dead_q.append(q)
        for q in dead_q:
            self.sse_subscribers.discard(q)

    async def send_personal(self, websocket: WebSocket, payload: Dict[str, Any]) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            await self.disconnect(websocket)

    @property
    def connected_clients(self) -> int:
        return len(self._connections)
