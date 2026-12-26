"""Autonomous Background Trading Bot Engine (Multi-User SQLAlchemy + Live Stream aware)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from config import BotConfig, infer_asset_class
from data_provider import MarketDataProvider
from fundamental_analysis import analyze_fundamentals
from paper_broker import PaperBroker
from risk_manager import RiskManager
from signal_engine import combine_signals
from technical_analysis import analyze_technicals


class TradingBotEngine:
    """Thread-safe multi-user bot controller running scans and paper auto-trading in the background."""

    def __init__(self, config: Optional[BotConfig] = None) -> None:
        self.config = config or BotConfig()
        self.data = MarketDataProvider(self.config)
        self.broker = PaperBroker(self.config)
        self.risk = RiskManager(self.config)

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.running = False
        self.scanning = False
        self.last_scan_at: Optional[str] = None
        self.scan_count = 0
        self.last_error: Optional[str] = None
        self.latest_signals: Dict[str, Dict[str, Any]] = {}
        self.latest_macro: Dict[str, Any] = {}
        self.on_event: Optional[Callable[[Dict[str, Any]], None]] = None

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                self.running = True
                return
            self._stop_event.clear()
            self.running = True
            self._thread = threading.Thread(target=self._loop, name="TradingBotLoop", daemon=True)
            self._thread.start()
        self.broker.log("INFO", "Background trading loop started")

    def stop(self) -> None:
        with self._lock:
            self.running = False
            self._stop_event.set()
            self._wake_event.set()
        self.broker.log("INFO", "Background trading loop stopped")

    def trigger_scan_async(self) -> None:
        if not self.scanning:
            threading.Thread(target=self.run_scan_cycle, kwargs={"force": True}, daemon=True).start()

    def _emit(self, payload: Dict[str, Any]) -> None:
        if self.on_event:
            try:
                self.on_event(payload)
            except Exception:
                pass

    def _loop(self) -> None:
        try:
            self.run_scan_cycle(force=False)
        except Exception as exc:
            self.last_error = str(exc)
            self.broker.log("ERROR", f"Initial scan error: {exc}")

        while not self._stop_event.is_set():
            interval = max(30, int(self.config.scan_interval_seconds))
            self._wake_event.wait(timeout=interval)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            try:
                self.run_scan_cycle(force=False)
            except Exception as exc:
                self.last_error = str(exc)
                self.broker.log("ERROR", f"Scan cycle error: {exc}")

    def analyze_symbol(
        self,
        symbol: str,
        user_id: Optional[int] = None,
        period: Optional[str] = None,
        interval: Optional[str] = None,
        include_series: bool = True,
        force: bool = False,
        macro_ctx: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Run full TA + FA + Macro + Signal analysis for one symbol."""
        sym = symbol.upper().strip()
        p = period or self.config.default_period
        iv = interval or self.config.default_interval

        df, price_src = self.data.get_ohlcv(sym, period=p, interval=iv, force=force)
        info, fund_src = self.data.get_fundamentals(sym, force=force)
        macro = macro_ctx or self.data.get_macro_context(force=force)
        asset_class = infer_asset_class(sym)

        ta = analyze_technicals(df, include_series=include_series)
        fa = analyze_fundamentals(info, df, macro)

        equity = self.config.initial_capital
        user_cfg = self.config
        if user_id is not None:
            portfolio = self.broker.get_portfolio_summary(user_id)
            equity = float(portfolio.get("equity", self.config.initial_capital))
            u_settings = self.broker.get_user_settings(user_id)
            user_cfg = BotConfig()
            user_cfg.update(u_settings)

        sig = combine_signals(
            symbol=sym,
            asset_class=asset_class,
            technical=ta,
            fundamental=fa,
            macro=macro,
            config=user_cfg,
            account_equity=equity,
        )

        return {
            "symbol": sym,
            "name": info.get("shortName") or info.get("longName") or sym,
            "asset_class": asset_class,
            "period": p,
            "interval": iv,
            "data_source": "live" if (price_src == "live") else "simulated",
            "fundamental_source": fund_src,
            "signal": sig,
            "technical": ta,
            "fundamental": fa,
            "macro": macro,
            "analyzed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        }

    def run_scan_cycle(self, force: bool = False) -> List[Dict[str, Any]]:
        """Scan all watched symbols, update every user's open positions, and run per-user auto-trading."""
        with self._lock:
            if self.scanning:
                return list(self.latest_signals.values())
            self.scanning = True

        try:
            watchlist = self.broker.get_all_watched_symbols()
            macro = self.data.get_macro_context(force=force)

            results: Dict[str, Dict[str, Any]] = {}
            price_map: Dict[str, float] = {}
            atr_map: Dict[str, float] = {}

            def _scan_one(item: Dict[str, str]) -> Optional[Dict[str, Any]]:
                sym = item["symbol"]
                try:
                    df, p_src = self.data.get_ohlcv(
                        sym, period=self.config.default_period, interval=self.config.default_interval, force=force
                    )
                    info, f_src = self.data.get_fundamentals(sym, force=force)
                    ta = analyze_technicals(df, include_series=False)
                    fa = analyze_fundamentals(info, df, macro)
                    sig = combine_signals(
                        symbol=sym,
                        asset_class=item.get("asset_class") or infer_asset_class(sym),
                        technical=ta,
                        fundamental=fa,
                        macro=macro,
                        config=self.config,
                        account_equity=self.config.initial_capital,
                    )
                    ind = ta.get("indicators", {})
                    return {
                        "symbol": sym,
                        "name": item.get("name") or info.get("shortName") or sym,
                        "asset_class": item.get("asset_class") or infer_asset_class(sym),
                        "price": ind.get("price"),
                        "change_1d_pct": ind.get("change_1d_pct"),
                        "change_5d_pct": ind.get("change_5d_pct"),
                        "rsi14": ind.get("rsi14"),
                        "adx14": ind.get("adx14"),
                        "atr14": ind.get("atr14"),
                        "supertrend_dir": ind.get("supertrend_dir"),
                        "ttm_squeeze": ind.get("ttm_squeeze"),
                        "ta_score": ta.get("score"),
                        "ta_rating": ta.get("rating"),
                        "fa_score": fa.get("score"),
                        "fa_rating": fa.get("rating"),
                        "macro_score": macro.get("score"),
                        "composite_score": sig.get("composite_score"),
                        "action": sig.get("action"),
                        "confidence": sig.get("confidence"),
                        "trade_plan": sig.get("trade_plan"),
                        "top_reason": (sig.get("rationale") or [""])[1] if len(sig.get("rationale") or []) > 1 else "",
                        "data_source": "live" if p_src == "live" else "simulated",
                        "fundamental_source": f_src,
                    }
                except Exception as exc:
                    self.broker.log("WARN", f"Scan failed for {sym}: {exc}")
                    return None

            with ThreadPoolExecutor(max_workers=5) as pool:
                futures = [pool.submit(_scan_one, item) for item in watchlist]
                for fut in as_completed(futures):
                    res = fut.result()
                    if res:
                        results[res["symbol"]] = res
                        if res.get("price"):
                            price_map[res["symbol"]] = float(res["price"])
                        if res.get("atr14"):
                            atr_map[res["symbol"]] = float(res["atr14"])

            # Update open positions across all users (SL/TP/trailing stops)
            closed = self.broker.update_market_prices(
                price_map,
                trailing_updater=self.risk.compute_trailing_stop,
                atr_map=atr_map,
            )
            for trade in closed:
                self._emit({"type": "trade_executed", "trade": trade, "user_id": trade.get("user_id")})

            # Per-user auto-trading if enabled
            for uid in self.broker.get_user_ids():
                u_settings = self.broker.get_user_settings(uid)
                if u_settings.get("auto_trade_enabled"):
                    self._auto_execute_for_user(uid, u_settings, results)

            with self._lock:
                self.latest_signals = results
                self.latest_macro = macro
                self.last_scan_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                self.scan_count += 1
                self.last_error = None

            self.broker.log(
                "INFO",
                f"Scan #{self.scan_count} complete: {len(results)} assets analyzed (macro: {macro.get('regime')})",
            )
            self._emit({
                "type": "scan_complete",
                "scan_count": self.scan_count,
                "last_scan_at": self.last_scan_at,
                "macro": macro,
            })
            return sorted(results.values(), key=lambda x: abs(float(x.get("composite_score") or 0)), reverse=True)
        finally:
            with self._lock:
                self.scanning = False

    def _auto_execute_for_user(
        self,
        user_id: int,
        user_settings: Dict[str, Any],
        results: Dict[str, Dict[str, Any]],
    ) -> None:
        cfg = BotConfig()
        cfg.update(user_settings)
        user_risk = RiskManager(cfg)
        user_syms = {w["symbol"] for w in self.broker.get_watchlist(user_id)}
        user_results = {k: v for k, v in results.items() if k in user_syms}

        portfolio = self.broker.get_portfolio_summary(user_id)
        held = {p["symbol"]: p for p in portfolio.get("positions", [])}

        for sym, pos in list(held.items()):
            sig = user_results.get(sym)
            if not sig:
                continue
            if sig["action"] in {"SELL", "STRONG SELL"} and float(sig["confidence"]) >= cfg.min_confidence_to_trade:
                try:
                    trade = self.broker.execute_order(
                        user_id,
                        sym,
                        "SELL",
                        float(sig["price"]),
                        float(pos["quantity"]),
                        reason=f"Auto {sig['action']} (score {sig['composite_score']:+.1f}, conf {sig['confidence']:.0f}%)",
                        asset_class=sig.get("asset_class"),
                    )
                    self._emit({"type": "trade_executed", "trade": trade, "user_id": user_id})
                except Exception as exc:
                    self.broker.log("ERROR", f"Auto sell error for {sym}: {exc}", user_id=user_id)

        portfolio = self.broker.get_portfolio_summary(user_id)
        candidates = sorted(
            user_results.values(),
            key=lambda x: float(x.get("composite_score") or 0),
            reverse=True,
        )
        for sig in candidates:
            if sig["action"] not in {"BUY", "STRONG BUY"}:
                continue
            if float(sig["confidence"]) < cfg.min_confidence_to_trade:
                continue
            plan = sig.get("trade_plan") or {}
            qty = float(plan.get("suggested_qty") or 0)
            entry = float(sig.get("price") or 0)
            if qty <= 0 or entry <= 0:
                continue
            allowed, _ = user_risk.check_entry_allowed(
                symbol=sig["symbol"],
                side="BUY",
                notional_usd=qty * entry,
                stop_loss=float(plan.get("stop_loss") or 0),
                entry_price=entry,
                quantity=qty,
                portfolio=portfolio,
            )
            if allowed:
                try:
                    trade = self.broker.execute_order(
                        user_id,
                        sig["symbol"],
                        "BUY",
                        entry,
                        qty,
                        stop_loss=float(plan.get("stop_loss") or 0) or None,
                        take_profit=float(plan.get("take_profit_1") or 0) or None,
                        reason=f"Auto {sig['action']} (score {sig['composite_score']:+.1f}, conf {sig['confidence']:.0f}%)",
                        asset_class=sig.get("asset_class"),
                    )
                    self._emit({"type": "trade_executed", "trade": trade, "user_id": user_id})
                    portfolio = self.broker.get_portfolio_summary(user_id)
                except Exception as exc:
                    self.broker.log("ERROR", f"Auto buy error for {sig['symbol']}: {exc}", user_id=user_id)

    def get_status(self, user_id: Optional[int] = None) -> Dict[str, Any]:
        settings = self.broker.get_user_settings(user_id) if user_id is not None else self.config.to_dict()
        wl_count = len(self.broker.get_watchlist(user_id))
        with self._lock:
            return {
                "running": self.running,
                "scanning": self.scanning,
                "auto_trade_enabled": bool(settings.get("auto_trade_enabled", False)),
                "scan_interval_seconds": int(settings.get("scan_interval_seconds", self.config.scan_interval_seconds)),
                "scan_count": self.scan_count,
                "last_scan_at": self.last_scan_at,
                "last_error": self.last_error,
                "watchlist_count": wl_count,
                "macro": self.latest_macro,
                "settings": settings,
            }
