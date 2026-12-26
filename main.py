"""FastAPI Backend with SQLAlchemy ORM, JWT User Management, REST Trading API & Live WebSockets/SSE."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from auth import (
    create_access_token,
    get_current_user,
    hash_password,
    resolve_ws_user,
    serialize_user,
    verify_password,
)
from backtester import run_backtest
from bot_engine import TradingBotEngine
from config import BotConfig
from database import get_db, init_db, session_scope
from db_models import User
from models import (
    BacktestRequest,
    BotSettingsPatch,
    LoginRequest,
    ManualOrderRequest,
    PasswordChangeRequest,
    PositionStopsRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    ResetAccountRequest,
    WatchlistItemRequest,
)
from ws_manager import LiveStreamManager

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
LEGACY_STATIC = BASE_DIR / "static"

config = BotConfig()
engine = TradingBotEngine(config)
stream_manager = LiveStreamManager()
_main_loop: Optional[asyncio.AbstractEventLoop] = None
_ticker_task: Optional[asyncio.Task] = None


def _seed_demo_user() -> None:
    """Create a starter demo trader account on first run for instant exploration."""
    init_db()
    with session_scope() as db:
        existing = db.execute(select(User).where(User.email == "demo@apexquant.io")).scalar_one_or_none()
        if not existing:
            user = User(
                email="demo@apexquant.io",
                username="demo",
                full_name="Demo Trader",
                hashed_password=hash_password("demo12345"),
                role="admin",
                is_active=True,
            )
            db.add(user)
            db.flush()
            uid = user.id
        else:
            uid = existing.id
    engine.broker.ensure_user_workspace(uid, initial_capital=config.initial_capital)


def _forward_engine_event(payload: Dict[str, Any]) -> None:
    """Thread-safe bridge from background scan thread to asyncio WebSocket broadcaster."""
    if _main_loop and not _main_loop.is_closed():
        target_uid = payload.get("user_id")
        asyncio.run_coroutine_threadsafe(
            stream_manager.broadcast_json(payload, target_user_id=target_uid),
            _main_loop,
        )


async def _live_price_broadcast_loop() -> None:
    """Push real-time price ticks and live unrealized P&L every 2 seconds."""
    while True:
        try:
            await asyncio.sleep(2.0)
            if engine.latest_signals:
                ticks = stream_manager.next_ticks(engine.latest_signals)
                await stream_manager.broadcast_json({
                    "type": "price_ticks",
                    "ticks": ticks,
                    "clients": stream_manager.connected_clients,
                })
        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _main_loop, _ticker_task
    _main_loop = asyncio.get_running_loop()
    _seed_demo_user()
    engine.on_event = _forward_engine_event
    engine.start()
    _ticker_task = asyncio.create_task(_live_price_broadcast_loop())
    yield
    if _ticker_task:
        _ticker_task.cancel()
    engine.stop()


app = FastAPI(
    title="ApexQuant Multi-Asset Trading Bot API",
    description="SQLAlchemy + JWT User Management + Full TA/FA Engine + Live WebSocket Streaming",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# =============================================================================
# Health & Auth / User Management Endpoints
# =============================================================================
@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "version": "2.0.0",
        "bot_running": engine.running,
        "scan_count": engine.scan_count,
        "ws_clients": stream_manager.connected_clients,
    }


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register_user(req: RegisterRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    email = req.email.strip().lower()
    username = req.username.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    conflict = db.execute(
        select(User).where(or_(User.email == email, User.username == username))
    ).scalar_one_or_none()
    if conflict:
        raise HTTPException(status_code=409, detail="Email or username is already registered")

    user = User(
        email=email,
        username=username,
        full_name=req.full_name.strip() or username.title(),
        hashed_password=hash_password(req.password),
        role="trader",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    engine.broker.ensure_user_workspace(user.id, initial_capital=req.initial_capital)
    engine.broker.log("INFO", f"New trader account created for {user.username}", user_id=user.id)
    token = create_access_token(user.id, user.username, user.role)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@app.post("/api/auth/login")
def login_user(req: LoginRequest, db: Session = Depends(get_db)) -> Dict[str, Any]:
    ident = req.identifier.strip().lower()
    user = db.execute(
        select(User).where(or_(User.email == ident, User.username == ident))
    ).scalar_one_or_none()
    if not user or not verify_password(req.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email/username or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated")
    engine.broker.ensure_user_workspace(user.id)
    token = create_access_token(user.id, user.username, user.role)
    return {"access_token": token, "token_type": "bearer", "user": serialize_user(user)}


@app.get("/api/auth/me")
def get_me(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    return {"user": serialize_user(user)}


@app.patch("/api/auth/profile")
def update_profile(
    req: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    db_user = db.get(User, user.id)
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    if req.full_name is not None:
        db_user.full_name = req.full_name.strip()
    if req.email is not None:
        new_email = req.email.strip().lower()
        if "@" not in new_email:
            raise HTTPException(status_code=400, detail="Invalid email address")
        other = db.execute(select(User).where(User.email == new_email, User.id != user.id)).scalar_one_or_none()
        if other:
            raise HTTPException(status_code=409, detail="Email already in use")
        db_user.email = new_email
    db.commit()
    db.refresh(db_user)
    return {"ok": True, "user": serialize_user(db_user)}


@app.post("/api/auth/password")
def change_password(
    req: PasswordChangeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    db_user = db.get(User, user.id)
    if not db_user or not verify_password(req.current_password, db_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    db_user.hashed_password = hash_password(req.new_password)
    db.commit()
    engine.broker.log("INFO", "Account password updated", user_id=user.id)
    return {"ok": True, "message": "Password updated successfully"}


@app.get("/api/users")
def list_users(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required")
    users = db.execute(select(User).order_by(User.created_at.desc())).scalars().all()
    return [serialize_user(u) for u in users]


# =============================================================================
# Dashboard, Scanner & Market Analysis Endpoints
# =============================================================================
@app.get("/api/status")
def get_status(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    return engine.get_status(user_id=user.id)


@app.get("/api/overview")
def get_overview(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    watchlist = engine.broker.get_watchlist(user.id)
    wl_syms = {w["symbol"] for w in watchlist}
    signals = sorted(
        [s for s in engine.latest_signals.values() if s["symbol"] in wl_syms],
        key=lambda x: abs(float(x.get("composite_score") or 0)),
        reverse=True,
    )
    # Apply live tick prices if available
    live = stream_manager.live_prices
    enriched = []
    for s in signals:
        copy_s = dict(s)
        if s["symbol"] in live:
            copy_s["price"] = live[s["symbol"]]
        enriched.append(copy_s)
    return {
        "user": serialize_user(user),
        "status": engine.get_status(user_id=user.id),
        "portfolio": engine.broker.get_portfolio_summary(user.id, live_prices=live),
        "macro": engine.latest_macro or engine.data.get_macro_context(),
        "signals": enriched,
        "watchlist": watchlist,
        "logs": engine.broker.get_logs(user_id=user.id, limit=50),
        "ws_clients": stream_manager.connected_clients,
    }


@app.get("/api/analyze/{symbol}")
def analyze_symbol(
    symbol: str,
    period: str = Query(default="1y"),
    interval: str = Query(default="1d"),
    force: bool = Query(default=False),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        return engine.analyze_symbol(
            symbol,
            user_id=user.id,
            period=period,
            interval=interval,
            include_series=True,
            force=force,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to analyze {symbol}: {exc}")


@app.post("/api/bot/scan")
def trigger_scan(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    engine.trigger_scan_async()
    return {"ok": True, "message": "Scan triggered"}


@app.post("/api/bot/start")
def start_bot(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    engine.start()
    return {"ok": True, "running": True}


@app.post("/api/bot/stop")
def stop_bot(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    engine.stop()
    return {"ok": True, "running": False}


@app.patch("/api/settings")
def update_settings(payload: BotSettingsPatch, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    updated = engine.broker.update_user_settings(user.id, payload.settings)
    return {"ok": True, "settings": updated}


# =============================================================================
# Watchlist, Positions, Orders & Account Endpoints
# =============================================================================
@app.get("/api/watchlist")
def list_watchlist(user: User = Depends(get_current_user)) -> List[Dict[str, str]]:
    return engine.broker.get_watchlist(user.id)


@app.post("/api/watchlist")
def add_watchlist_item(item: WatchlistItemRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    sym = item.symbol.upper().strip()
    info, _ = engine.data.get_fundamentals(sym)
    name = item.name or info.get("shortName") or sym
    saved = engine.broker.add_watchlist(user.id, sym, name=name, asset_class=item.asset_class)
    engine.trigger_scan_async()
    return {"ok": True, "item": saved}


@app.delete("/api/watchlist/{symbol}")
def delete_watchlist_item(symbol: str, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    sym = symbol.upper().strip()
    engine.broker.remove_watchlist(user.id, sym)
    return {"ok": True, "removed": sym}


@app.get("/api/positions")
def get_positions(user: User = Depends(get_current_user)) -> List[Dict[str, Any]]:
    summary = engine.broker.get_portfolio_summary(user.id, live_prices=stream_manager.live_prices)
    return summary["positions"]


@app.patch("/api/positions/{symbol}")
def update_position(
    symbol: str,
    req: PositionStopsRequest,
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        updated = engine.broker.update_position_stops(user.id, symbol, req.stop_loss, req.take_profit)
        return {"ok": True, "position": updated}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/trades")
def get_trades(user: User = Depends(get_current_user)) -> List[Dict[str, Any]]:
    summary = engine.broker.get_portfolio_summary(user.id)
    return summary["trades"]


@app.post("/api/orders")
async def place_manual_order(order: ManualOrderRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    sym = order.symbol.upper().strip()
    price = stream_manager.live_prices.get(sym)
    if not price:
        df, _ = engine.data.get_ohlcv(sym, period="3mo", interval="1d")
        if df.empty:
            raise HTTPException(status_code=400, detail=f"No price data available for {sym}")
        price = float(df["Close"].iloc[-1])

    quantity = order.quantity
    if quantity is None and order.notional_usd:
        quantity = order.notional_usd / price
    if order.side == "SELL" and quantity is None:
        portfolio = engine.broker.get_portfolio_summary(user.id)
        pos = next((p for p in portfolio["positions"] if p["symbol"] == sym), None)
        if not pos:
            raise HTTPException(status_code=400, detail=f"No open position in {sym}")
        quantity = float(pos["quantity"])
    if not quantity or quantity <= 0:
        raise HTTPException(status_code=400, detail="Provide quantity or notional_usd")

    try:
        res = engine.broker.execute_order(
            user_id=user.id,
            symbol=sym,
            side=order.side,
            price=price,
            quantity=quantity,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            reason=order.reason,
        )
        portfolio = engine.broker.get_portfolio_summary(user.id, live_prices=stream_manager.live_prices)
        await stream_manager.broadcast_json(
            {"type": "trade_executed", "trade": res, "portfolio": portfolio},
            target_user_id=user.id,
        )
        return {"ok": True, "execution": res, "portfolio": portfolio}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/positions/{symbol}/close")
async def close_position(symbol: str, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    sym = symbol.upper().strip()
    portfolio = engine.broker.get_portfolio_summary(user.id)
    pos = next((p for p in portfolio["positions"] if p["symbol"] == sym), None)
    if not pos:
        raise HTTPException(status_code=404, detail=f"Position {sym} not found")
    px = stream_manager.live_prices.get(sym)
    if not px:
        df, _ = engine.data.get_ohlcv(sym, period="1mo", interval="1d")
        px = float(df["Close"].iloc[-1]) if not df.empty else float(pos["current_price"])
    res = engine.broker.execute_order(
        user.id, sym, "SELL", px, float(pos["quantity"]), reason="Manual close from dashboard"
    )
    updated_portfolio = engine.broker.get_portfolio_summary(user.id, live_prices=stream_manager.live_prices)
    await stream_manager.broadcast_json(
        {"type": "trade_executed", "trade": res, "portfolio": updated_portfolio},
        target_user_id=user.id,
    )
    return {"ok": True, "execution": res, "portfolio": updated_portfolio}


@app.post("/api/account/reset")
async def reset_account(req: ResetAccountRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    engine.broker.reset_account(user.id, req.initial_capital)
    portfolio = engine.broker.get_portfolio_summary(user.id, live_prices=stream_manager.live_prices)
    await stream_manager.broadcast_json(
        {"type": "portfolio_update", "portfolio": portfolio},
        target_user_id=user.id,
    )
    return {"ok": True, "portfolio": portfolio}


@app.post("/api/backtest")
def execute_backtest(req: BacktestRequest, user: User = Depends(get_current_user)) -> Dict[str, Any]:
    sym = req.symbol.upper().strip()
    df, src = engine.data.get_ohlcv(sym, period=req.period, interval=req.interval)
    if df.empty or len(df) < 60:
        raise HTTPException(status_code=400, detail=f"Insufficient historical bars for {sym}")
    try:
        res = run_backtest(
            symbol=sym,
            df=df,
            strategy=req.strategy,
            initial_capital=req.initial_capital,
            risk_per_trade_pct=req.risk_per_trade_pct,
            buy_threshold=req.buy_threshold,
            sell_threshold=req.sell_threshold,
            atr_stop_mult=req.atr_stop_mult,
            tp_rr_ratio=req.tp_rr_ratio,
            use_trailing_stop=req.use_trailing_stop,
            commission_bps=engine.config.commission_bps,
            slippage_bps=engine.config.slippage_bps,
        )
        res["data_source"] = src
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# =============================================================================
# Real-Time Streaming: WebSocket & Server-Sent Events (SSE)
# =============================================================================
@app.websocket("/ws/live")
async def websocket_live(websocket: WebSocket, token: Optional[str] = Query(default=None)):
    with session_scope() as db:
        user = resolve_ws_user(token, db)
        uid = user.id if user else None

    if token and uid is None:
        await websocket.close(code=4401)
        return

    await stream_manager.connect(websocket, uid)
    try:
        # Send immediate welcome snapshot
        await stream_manager.send_personal(
            websocket,
            {
                "type": "connected",
                "authenticated": uid is not None,
                "ws_clients": stream_manager.connected_clients,
                "ticks": {
                    sym: {"symbol": sym, "price": px, "direction": "flat"}
                    for sym, px in stream_manager.live_prices.items()
                },
            },
        )
        while True:
            # Handle optional client ping / subscribe messages
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
                if msg.get("type") == "ping":
                    await stream_manager.send_personal(websocket, {"type": "pong"})
            except json.JSONDecodeError:
                pass
    except WebSocketDisconnect:
        pass
    finally:
        await stream_manager.disconnect(websocket)


@app.get("/api/stream/prices")
async def sse_price_stream():
    """Server-Sent Events (SSE) endpoint mirroring the live price stream."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=32)
    stream_manager.sse_subscribers.add(queue)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'connected'})}\n\n"
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            stream_manager.sse_subscribers.discard(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


# =============================================================================
# Serve React Frontend (frontend/dist) with Legacy Static Fallback
# =============================================================================
if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")
if LEGACY_STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(LEGACY_STATIC)), name="static")


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="Not found")
    if FRONTEND_DIST.exists():
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = FRONTEND_DIST / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})
    legacy = LEGACY_STATIC / "index.html"
    if legacy.exists():
        return FileResponse(str(legacy))
    raise HTTPException(status_code=404, detail="Frontend not built yet")
