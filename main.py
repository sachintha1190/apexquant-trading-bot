"""FastAPI Backend & Dashboard Host for the Multi-Asset Technical + Fundamental Trading Bot."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backtester import run_backtest
from bot_engine import TradingBotEngine
from config import BotConfig
from models import (
    BacktestRequest,
    BotSettingsPatch,
    ManualOrderRequest,
    ResetAccountRequest,
    WatchlistItemRequest,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
config = BotConfig()
engine = TradingBotEngine(config)


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine.start()
    yield
    engine.stop()


app = FastAPI(
    title="ApexQuant Multi-Asset Trading Bot",
    description="Full-spectrum Technical & Fundamental Analysis Trading Bot with Paper Trading & Backtesting",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/api/status")
def get_status() -> Dict[str, Any]:
    return engine.get_status()


@app.get("/api/overview")
def get_overview() -> Dict[str, Any]:
    """Single payload for crisp dashboard refresh."""
    signals = sorted(
        engine.latest_signals.values(),
        key=lambda x: abs(float(x.get("composite_score") or 0)),
        reverse=True,
    )
    return {
        "status": engine.get_status(),
        "portfolio": engine.broker.get_portfolio_summary(),
        "macro": engine.latest_macro or engine.data.get_macro_context(),
        "signals": signals,
        "watchlist": engine.broker.get_watchlist(),
        "logs": engine.broker.get_logs(40),
    }


@app.get("/api/analyze/{symbol}")
def analyze_symbol(
    symbol: str,
    period: str = Query(default="1y"),
    interval: str = Query(default="1d"),
    force: bool = Query(default=False),
) -> Dict[str, Any]:
    try:
        return engine.analyze_symbol(symbol, period=period, interval=interval, include_series=True, force=force)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to analyze {symbol}: {exc}")


@app.post("/api/bot/scan")
def trigger_scan() -> Dict[str, Any]:
    engine.trigger_scan_async()
    return {"ok": True, "message": "Scan triggered"}


@app.post("/api/bot/start")
def start_bot() -> Dict[str, Any]:
    engine.start()
    return {"ok": True, "running": True}


@app.post("/api/bot/stop")
def stop_bot() -> Dict[str, Any]:
    engine.stop()
    return {"ok": True, "running": False}


@app.patch("/api/settings")
def update_settings(payload: BotSettingsPatch) -> Dict[str, Any]:
    engine.config.update(payload.settings)
    engine.broker.log("INFO", f"Updated bot settings: {list(payload.settings.keys())}")
    return {"ok": True, "settings": engine.config.to_dict()}


@app.get("/api/watchlist")
def list_watchlist() -> List[Dict[str, str]]:
    return engine.broker.get_watchlist()


@app.post("/api/watchlist")
def add_watchlist_item(item: WatchlistItemRequest) -> Dict[str, Any]:
    sym = item.symbol.upper().strip()
    # Validate & quickly fetch name
    info, _ = engine.data.get_fundamentals(sym)
    name = item.name or info.get("shortName") or sym
    saved = engine.broker.add_watchlist(sym, name=name, asset_class=item.asset_class)
    engine.trigger_scan_async()
    return {"ok": True, "item": saved}


@app.delete("/api/watchlist/{symbol}")
def delete_watchlist_item(symbol: str) -> Dict[str, Any]:
    sym = symbol.upper().strip()
    engine.broker.remove_watchlist(sym)
    engine.latest_signals.pop(sym, None)
    return {"ok": True, "removed": sym}


@app.post("/api/orders")
def place_manual_order(order: ManualOrderRequest) -> Dict[str, Any]:
    sym = order.symbol.upper().strip()
    df, _ = engine.data.get_ohlcv(sym, period="3mo", interval="1d")
    if df.empty:
        raise HTTPException(status_code=400, detail=f"No price data available for {sym}")
    price = float(df["Close"].iloc[-1])

    quantity = order.quantity
    if quantity is None and order.notional_usd:
        quantity = order.notional_usd / price
    if order.side == "SELL" and quantity is None:
        portfolio = engine.broker.get_portfolio_summary()
        pos = next((p for p in portfolio["positions"] if p["symbol"] == sym), None)
        if not pos:
            raise HTTPException(status_code=400, detail=f"No open position in {sym}")
        quantity = float(pos["quantity"])
    if not quantity or quantity <= 0:
        raise HTTPException(status_code=400, detail="Provide quantity or notional_usd")

    if order.side == "BUY":
        portfolio = engine.broker.get_portfolio_summary()
        allowed, msg = engine.risk.check_entry_allowed(
            symbol=sym,
            side="BUY",
            notional_usd=quantity * price,
            stop_loss=order.stop_loss or 0.0,
            entry_price=price,
            quantity=quantity,
            portfolio=portfolio,
        )
        # Allow manual override only if it's not a cash shortfall
        if not allowed and "Insufficient cash" in msg:
            raise HTTPException(status_code=400, detail=msg)

    try:
        res = engine.broker.execute_order(
            symbol=sym,
            side=order.side,
            price=price,
            quantity=quantity,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            reason=order.reason,
        )
        return {"ok": True, "execution": res, "portfolio": engine.broker.get_portfolio_summary()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/positions/{symbol}/close")
def close_position(symbol: str) -> Dict[str, Any]:
    sym = symbol.upper().strip()
    portfolio = engine.broker.get_portfolio_summary()
    pos = next((p for p in portfolio["positions"] if p["symbol"] == sym), None)
    if not pos:
        raise HTTPException(status_code=404, detail=f"Position {sym} not found")
    df, _ = engine.data.get_ohlcv(sym, period="1mo", interval="1d")
    px = float(df["Close"].iloc[-1]) if not df.empty else float(pos["current_price"])
    res = engine.broker.execute_order(sym, "SELL", px, float(pos["quantity"]), reason="Manual close from dashboard")
    return {"ok": True, "execution": res, "portfolio": engine.broker.get_portfolio_summary()}


@app.post("/api/account/reset")
def reset_account(req: ResetAccountRequest) -> Dict[str, Any]:
    engine.broker.reset_account(req.initial_capital)
    return {"ok": True, "portfolio": engine.broker.get_portfolio_summary()}


@app.post("/api/backtest")
def execute_backtest(req: BacktestRequest) -> Dict[str, Any]:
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


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))
