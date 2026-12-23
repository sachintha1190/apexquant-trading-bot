"""Multi-asset market data provider powered by Yahoo Finance with TTL caching & offline fallback."""

from __future__ import annotations

import hashlib
import math
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from config import MACRO_SYMBOLS, BotConfig, infer_asset_class


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize yfinance DataFrame (including MultiIndex columns in v0.2+/v1.x)."""
    if df is None or df.empty:
        return pd.DataFrame()
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [c[0] if isinstance(c, tuple) else c for c in out.columns]
    # Deduplicate if any column names repeat
    out = out.loc[:, ~out.columns.duplicated()]
    rename_map = {}
    for col in out.columns:
        low = str(col).strip().lower()
        if low in {"open", "high", "low", "close", "volume", "adj close"}:
            rename_map[col] = "Adj Close" if low == "adj close" else low.capitalize()
    out = out.rename(columns=rename_map)
    required = ["Open", "High", "Low", "Close"]
    if not all(c in out.columns for c in required):
        return pd.DataFrame()
    if "Volume" not in out.columns:
        out["Volume"] = 0.0
    out = out[["Open", "High", "Low", "Close", "Volume"]].copy()
    for c in out.columns:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out = out.dropna(subset=["Open", "High", "Low", "Close"])
    out["Volume"] = out["Volume"].fillna(0.0).clip(lower=0.0)
    out = out.sort_index()
    # Ensure tz-naive timestamps for consistency
    if isinstance(out.index, pd.DatetimeIndex) and out.index.tz is not None:
        out.index = out.index.tz_convert("UTC").tz_localize(None)
    return out


class MarketDataProvider:
    """Fetches OHLCV, fundamentals, news, and macro context with thread-safe TTL caches."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._ohlcv_cache: Dict[Tuple[str, str, str], Tuple[float, pd.DataFrame, str]] = {}
        self._fund_cache: Dict[str, Tuple[float, Dict[str, Any], str]] = {}
        self._news_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}
        self._macro_cache: Optional[Tuple[float, Dict[str, Any]]] = None

    def get_ohlcv(
        self, symbol: str, period: str = "1y", interval: str = "1d", force: bool = False
    ) -> Tuple[pd.DataFrame, str]:
        """Return (OHLCV DataFrame, source_tag where source_tag in {'live', 'simulated'})."""
        sym = symbol.upper().strip()
        key = (sym, period, interval)
        now = time.time()
        if not force:
            with self._lock:
                cached = self._ohlcv_cache.get(key)
                if cached and (now - cached[0]) < self.config.price_cache_ttl_seconds:
                    return cached[1].copy(), cached[2]

        df = pd.DataFrame()
        source = "live"
        try:
            ticker = yf.Ticker(sym)
            raw = ticker.history(period=period, interval=interval, auto_adjust=True, timeout=12)
            df = _normalize_ohlcv(raw)
        except Exception:
            df = pd.DataFrame()

        if df.empty or len(df) < 30:
            try:
                raw = yf.download(
                    sym, period=period, interval=interval, progress=False, auto_adjust=True, timeout=12
                )
                df = _normalize_ohlcv(raw)
            except Exception:
                df = pd.DataFrame()

        if df.empty or len(df) < 30:
            if not self.config.allow_synthetic_fallback:
                return pd.DataFrame(), "unavailable"
            df = self._generate_synthetic_ohlcv(sym, period=period, interval=interval)
            source = "simulated"

        with self._lock:
            self._ohlcv_cache[key] = (now, df.copy(), source)
        return df, source

    def get_fundamentals(self, symbol: str, force: bool = False) -> Tuple[Dict[str, Any], str]:
        """Return raw fundamental info dict and source tag ('live' or 'simulated')."""
        sym = symbol.upper().strip()
        now = time.time()
        if not force:
            with self._lock:
                cached = self._fund_cache.get(sym)
                if cached and (now - cached[0]) < self.config.fundamental_cache_ttl_seconds:
                    return dict(cached[1]), cached[2]

        info: Dict[str, Any] = {}
        source = "live"
        try:
            ticker = yf.Ticker(sym)
            raw_info = ticker.info
            if isinstance(raw_info, dict) and len(raw_info) > 5:
                info = dict(raw_info)
        except Exception:
            info = {}

        # Supplement minimal price fields from OHLCV if info unavailable
        if not info:
            if self.config.allow_synthetic_fallback:
                info = self._generate_synthetic_fundamentals(sym)
                source = "simulated"
            else:
                source = "unavailable"

        # Fetch news headlines best-effort
        news = self.get_news(sym, force=force)
        info["_news"] = news
        info["_asset_class"] = infer_asset_class(sym)

        with self._lock:
            self._fund_cache[sym] = (now, dict(info), source)
        return info, source

    def get_news(self, symbol: str, force: bool = False) -> List[Dict[str, Any]]:
        sym = symbol.upper().strip()
        now = time.time()
        if not force:
            with self._lock:
                cached = self._news_cache.get(sym)
                if cached and (now - cached[0]) < self.config.fundamental_cache_ttl_seconds:
                    return list(cached[1])

        items: List[Dict[str, Any]] = []
        try:
            ticker = yf.Ticker(sym)
            raw_news = ticker.news or []
            for entry in raw_news[:12]:
                # Handle both legacy and newer nested yfinance news payloads
                content = entry.get("content", entry) if isinstance(entry, dict) else {}
                title = content.get("title") or entry.get("title") or ""
                if not title:
                    continue
                pub = content.get("provider") or {}
                publisher = (
                    pub.get("displayName") if isinstance(pub, dict) else entry.get("publisher")
                ) or "Market News"
                link_obj = content.get("canonicalUrl") or content.get("clickThroughUrl") or {}
                link = (
                    link_obj.get("url") if isinstance(link_obj, dict) else entry.get("link")
                ) or ""
                pub_date = content.get("pubDate") or entry.get("providerPublishTime") or ""
                if isinstance(pub_date, (int, float)):
                    pub_date = datetime.fromtimestamp(pub_date, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
                elif isinstance(pub_date, str) and "T" in pub_date:
                    pub_date = pub_date.replace("T", " ")[:16]
                items.append(
                    {
                        "title": title,
                        "publisher": publisher,
                        "link": link,
                        "published": str(pub_date),
                    }
                )
        except Exception:
            items = []

        with self._lock:
            self._news_cache[sym] = (now, list(items))
        return items

    def get_macro_context(self, force: bool = False) -> Dict[str, Any]:
        """Fetch macro benchmarks (VIX, 10Y/3M yields, S&P 500, DXY) and compute macro regime."""
        now = time.time()
        if not force:
            with self._lock:
                if self._macro_cache and (now - self._macro_cache[0]) < self.config.macro_cache_ttl_seconds:
                    return dict(self._macro_cache[1])

        metrics: Dict[str, Any] = {}
        any_live = False
        for key, sym in MACRO_SYMBOLS.items():
            df, src = self.get_ohlcv(sym, period="6mo", interval="1d", force=force)
            if df.empty:
                continue
            if src == "live":
                any_live = True
            close = df["Close"]
            last = float(close.iloc[-1])
            prev_1d = float(close.iloc[-2]) if len(close) >= 2 else last
            prev_20d = float(close.iloc[-21]) if len(close) >= 21 else float(close.iloc[0])
            sma50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else float(close.mean())
            metrics[key] = {
                "symbol": sym,
                "value": round(last, 3),
                "change_1d_pct": round(((last / prev_1d) - 1.0) * 100.0, 2) if prev_1d else 0.0,
                "change_20d_pct": round(((last / prev_20d) - 1.0) * 100.0, 2) if prev_20d else 0.0,
                "vs_sma50_pct": round(((last / sma50) - 1.0) * 100.0, 2) if sma50 else 0.0,
                "source": src,
            }

        # Yield curve spread (10Y - 3M; Yahoo quotes ^TNX and ^IRX as % * 10 or % depending on feed)
        y10 = _safe_float(metrics.get("us10y", {}).get("value"))
        y3m = _safe_float(metrics.get("us3m", {}).get("value"))
        yield_spread = None
        if y10 is not None and y3m is not None:
            # Normalize if > 20 (tenths of a percent)
            n10 = y10 / 10.0 if y10 > 20 else y10
            n3m = y3m / 10.0 if y3m > 20 else y3m
            metrics["us10y"]["normalized_pct"] = round(n10, 2)
            metrics["us3m"]["normalized_pct"] = round(n3m, 2)
            yield_spread = round(n10 - n3m, 2)

        vix_val = _safe_float(metrics.get("vix", {}).get("value")) or 18.0
        sp_vs_50 = _safe_float(metrics.get("sp500", {}).get("vs_sma50_pct")) or 0.0
        sp_20d = _safe_float(metrics.get("sp500", {}).get("change_20d_pct")) or 0.0
        dxy_20d = _safe_float(metrics.get("dxy", {}).get("change_20d_pct")) or 0.0

        # Score macro environment in [-100, +100] (positive = risk-on supportive)
        score = 0.0
        reasons: List[str] = []

        if vix_val < 15:
            score += 25
            reasons.append(f"Low volatility regime (VIX {vix_val:.1f})")
        elif vix_val < 20:
            score += 10
            reasons.append(f"Calm volatility (VIX {vix_val:.1f})")
        elif vix_val < 28:
            score -= 15
            reasons.append(f"Elevated volatility (VIX {vix_val:.1f})")
        else:
            score -= 35
            reasons.append(f"High stress / fear regime (VIX {vix_val:.1f})")

        if sp_vs_50 > 2.0:
            score += 25
            reasons.append(f"S&P 500 strong above 50D SMA (+{sp_vs_50:.1f}%)")
        elif sp_vs_50 > 0:
            score += 12
            reasons.append(f"S&P 500 above 50D SMA (+{sp_vs_50:.1f}%)")
        elif sp_vs_50 > -3.0:
            score -= 15
            reasons.append(f"S&P 500 below 50D SMA ({sp_vs_50:.1f}%)")
        else:
            score -= 30
            reasons.append(f"S&P 500 weak below 50D SMA ({sp_vs_50:.1f}%)")

        if sp_20d > 2.0:
            score += 12
        elif sp_20d < -3.0:
            score -= 12

        if yield_spread is not None:
            if yield_spread > 0.3:
                score += 15
                reasons.append(f"Positive yield curve (+{yield_spread:.2f}%)")
            elif yield_spread < -0.1:
                score -= 18
                reasons.append(f"Inverted yield curve ({yield_spread:.2f}%)")
            else:
                reasons.append(f"Flat yield curve ({yield_spread:.2f}%)")

        if dxy_20d < -1.0:
            score += 10
            reasons.append(f"Weakening USD supports risk assets ({dxy_20d:.1f}% 20D)")
        elif dxy_20d > 2.0:
            score -= 12
            reasons.append(f"Rising USD headwind (+{dxy_20d:.1f}% 20D)")

        score = max(-100.0, min(100.0, score))
        if score >= 25:
            regime = "Risk-On (Bullish Macro)"
        elif score <= -25:
            regime = "Risk-Off (Defensive Macro)"
        else:
            regime = "Neutral / Mixed Macro"

        result = {
            "score": round(score, 1),
            "regime": regime,
            "yield_spread_10y_3m": yield_spread,
            "metrics": metrics,
            "reasons": reasons,
            "source": "live" if any_live else "simulated",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._macro_cache = (now, dict(result))
        return result

    def _generate_synthetic_ohlcv(self, symbol: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
        """Deterministic realistic GBM + regime-switching OHLCV fallback when offline."""
        seed = int(hashlib.sha256(symbol.encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)

        bars_map = {"1mo": 25, "3mo": 66, "6mo": 130, "1y": 260, "2y": 510, "5y": 1260}
        n_bars = bars_map.get(period, 260)
        if interval in {"1h", "60m"}:
            n_bars = min(720, n_bars * 4)

        asset_class = infer_asset_class(symbol)
        base_prices = {
            "AAPL": 225.0, "MSFT": 430.0, "NVDA": 140.0, "GOOGL": 185.0,
            "AMZN": 215.0, "TSLA": 320.0, "JPM": 240.0, "SPY": 595.0,
            "QQQ": 515.0, "BTC-USD": 95000.0, "ETH-USD": 3400.0, "SOL-USD": 210.0,
            "EURUSD=X": 1.055, "GBPUSD=X": 1.265, "GC=F": 2650.0, "CL=F": 71.0,
            "^VIX": 16.5, "^TNX": 4.35, "^IRX": 4.25, "^GSPC": 5950.0, "DX-Y.NYB": 106.5,
        }
        start_price = base_prices.get(symbol, 100.0 if asset_class != "crypto" else 50.0)
        vol = {"crypto": 0.032, "forex": 0.0055, "commodity": 0.017, "etf": 0.011}.get(asset_class, 0.018)
        drift = {"crypto": 0.0012, "forex": 0.0, "commodity": 0.0004, "etf": 0.0005}.get(asset_class, 0.0006)
        if symbol == "^VIX":
            vol, drift = 0.05, 0.0

        # Generate regime-switching returns for realistic trends, pullbacks & squeezes
        returns = np.zeros(n_bars)
        regime_shift = rng.choice([-0.0008, 0.0009, 0.0002])
        for i in range(n_bars):
            if i % 45 == 0:
                regime_shift = rng.normal(drift, vol * 0.15)
            returns[i] = regime_shift + rng.normal(0, vol)
            if symbol == "^VIX":
                returns[i] *= 0.8

        # Build prices ending near base_price
        raw_path = np.exp(np.cumsum(returns))
        prices = raw_path * (start_price / raw_path[-1])

        end_dt = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
        if interval in {"1h", "60m"}:
            dates = [end_dt - timedelta(hours=(n_bars - 1 - i)) for i in range(n_bars)]
        elif asset_class == "crypto":
            dates = [end_dt - timedelta(days=(n_bars - 1 - i)) for i in range(n_bars)]
        else:
            dates = pd.bdate_range(end=end_dt, periods=n_bars).to_pydatetime().tolist()

        opens, highs, lows, closes, volumes = [], [], [], [], []
        base_vol = 25_000_000 if asset_class == "equity" else (4_000_000 if asset_class == "etf" else 1_200_000)
        for i in range(n_bars):
            c = float(prices[i])
            o = float(prices[i - 1] * (1 + rng.normal(0, vol * 0.25))) if i > 0 else c * 0.998
            spread = abs(rng.normal(0, vol * 0.7))
            h = max(o, c) * (1 + spread)
            l = min(o, c) * (1 - abs(rng.normal(0, vol * 0.65)))
            v = float(max(1000, base_vol * (1 + 2.2 * abs(returns[i]) / vol) * rng.uniform(0.65, 1.45)))
            if asset_class == "forex":
                v = 0.0
            opens.append(o)
            highs.append(h)
            lows.append(l)
            closes.append(c)
            volumes.append(v)

        return pd.DataFrame(
            {"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": volumes},
            index=pd.DatetimeIndex(dates, name="Date"),
        )

    def _generate_synthetic_fundamentals(self, symbol: str) -> Dict[str, Any]:
        """Deterministic realistic fundamental snapshot when live Yahoo fundamentals fail."""
        asset_class = infer_asset_class(symbol)
        seed = int(hashlib.sha256((symbol + "_fund").encode("utf-8")).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)

        if asset_class == "equity":
            presets = {
                "AAPL": dict(sector="Technology", industry="Consumer Electronics", pe=32.5, fpe=28.4, peg=2.4, pb=42.0, ps=8.9, ev_ebitda=25.0, gm=0.462, om=0.315, pm=0.253, roe=1.45, roa=0.22, rg=0.06, eg=0.11, de=145.0, cr=0.98, qr=0.84, div=0.0044, payout=0.15, beta=1.24, target_mult=1.09, rec="buy", rec_mean=2.0, fcf=108e9, mcap=3.45e12, short_pct=0.008),
                "MSFT": dict(sector="Technology", industry="Software—Infrastructure", pe=34.0, fpe=29.1, peg=2.2, pb=11.5, ps=12.6, ev_ebitda=24.2, gm=0.695, om=0.445, pm=0.358, roe=0.36, roa=0.15, rg=0.16, eg=0.19, de=32.0, cr=1.35, qr=1.22, div=0.0075, payout=0.25, beta=0.91, target_mult=1.16, rec="strong_buy", rec_mean=1.4, fcf=74e9, mcap=3.20e12, short_pct=0.007),
                "NVDA": dict(sector="Technology", industry="Semiconductors", pe=48.0, fpe=33.5, peg=1.15, pb=45.0, ps=28.0, ev_ebitda=40.5, gm=0.75, om=0.62, pm=0.55, roe=1.12, roa=0.49, rg=0.94, eg=1.09, de=18.0, cr=4.1, qr=3.5, div=0.0003, payout=0.02, beta=1.68, target_mult=1.22, rec="strong_buy", rec_mean=1.3, fcf=56e9, mcap=3.40e12, short_pct=0.012),
                "GOOGL": dict(sector="Communication Services", industry="Internet Content & Info", pe=23.5, fpe=20.2, peg=1.28, pb=7.1, ps=6.7, ev_ebitda=17.4, gm=0.58, om=0.32, pm=0.275, roe=0.31, roa=0.16, rg=0.15, eg=0.31, de=9.5, cr=2.0, qr=1.9, div=0.0042, payout=0.10, beta=1.04, target_mult=1.18, rec="strong_buy", rec_mean=1.5, fcf=60e9, mcap=2.25e12, short_pct=0.009),
                "AMZN": dict(sector="Consumer Cyclical", industry="Internet Retail", pe=42.0, fpe=34.0, peg=1.65, pb=8.9, ps=3.6, ev_ebitda=19.8, gm=0.48, om=0.105, pm=0.082, roe=0.22, roa=0.075, rg=0.11, eg=0.55, de=58.0, cr=1.09, qr=0.87, div=0.0, payout=0.0, beta=1.15, target_mult=1.15, rec="strong_buy", rec_mean=1.4, fcf=52e9, mcap=2.28e12, short_pct=0.009),
                "TSLA": dict(sector="Consumer Cyclical", industry="Auto Manufacturers", pe=72.0, fpe=62.0, peg=3.6, pb=14.2, ps=10.5, ev_ebitda=58.0, gm=0.182, om=0.085, pm=0.13, roe=0.19, roa=0.065, rg=0.08, eg=0.14, de=19.0, cr=1.84, qr=1.35, div=0.0, payout=0.0, beta=2.25, target_mult=0.92, rec="hold", rec_mean=2.7, fcf=4.2e9, mcap=1.02e12, short_pct=0.025),
                "JPM": dict(sector="Financial Services", industry="Banks—Diversified", pe=13.4, fpe=13.8, peg=1.9, pb=2.05, ps=3.8, ev_ebitda=None, gm=0.0, om=0.44, pm=0.33, roe=0.175, roa=0.014, rg=0.07, eg=0.09, de=112.0, cr=None, qr=None, div=0.021, payout=0.28, beta=1.08, target_mult=1.06, rec="buy", rec_mean=2.1, fcf=None, mcap=680e9, short_pct=0.008),
            }
            p = presets.get(
                symbol,
                dict(
                    sector="Technology", industry="Diversified",
                    pe=float(rng.uniform(14, 34)), fpe=float(rng.uniform(12, 28)),
                    peg=float(rng.uniform(0.9, 2.5)), pb=float(rng.uniform(2, 10)),
                    ps=float(rng.uniform(1.5, 9)), ev_ebitda=float(rng.uniform(10, 26)),
                    gm=float(rng.uniform(0.28, 0.68)), om=float(rng.uniform(0.08, 0.34)),
                    pm=float(rng.uniform(0.06, 0.28)), roe=float(rng.uniform(0.09, 0.32)),
                    roa=float(rng.uniform(0.04, 0.16)), rg=float(rng.uniform(-0.02, 0.24)),
                    eg=float(rng.uniform(-0.05, 0.30)), de=float(rng.uniform(15, 130)),
                    cr=float(rng.uniform(0.9, 2.8)), qr=float(rng.uniform(0.7, 2.2)),
                    div=float(rng.uniform(0, 0.03)), payout=float(rng.uniform(0, 0.45)),
                    beta=float(rng.uniform(0.75, 1.55)), target_mult=float(rng.uniform(0.95, 1.2)),
                    rec="buy", rec_mean=float(rng.uniform(1.6, 2.8)),
                    fcf=float(rng.uniform(1e9, 40e9)), mcap=float(rng.uniform(20e9, 500e9)),
                    short_pct=float(rng.uniform(0.005, 0.04)),
                ),
            )
            df, _ = self.get_ohlcv(symbol, period="1y", interval="1d")
            last_px = float(df["Close"].iloc[-1]) if not df.empty else 150.0
            return {
                "shortName": symbol,
                "sector": p["sector"],
                "industry": p["industry"],
                "currentPrice": last_px,
                "trailingPE": p["pe"],
                "forwardPE": p["fpe"],
                "pegRatio": p["peg"],
                "priceToBook": p["pb"],
                "priceToSalesTrailing12Months": p["ps"],
                "enterpriseToEbitda": p["ev_ebitda"],
                "enterpriseToRevenue": p["ps"] * 1.04,
                "grossMargins": p["gm"],
                "operatingMargins": p["om"],
                "profitMargins": p["pm"],
                "returnOnEquity": p["roe"],
                "returnOnAssets": p["roa"],
                "revenueGrowth": p["rg"],
                "earningsGrowth": p["eg"],
                "debtToEquity": p["de"],
                "currentRatio": p["cr"],
                "quickRatio": p["qr"],
                "dividendYield": p["div"],
                "payoutRatio": p["payout"],
                "beta": p["beta"],
                "targetMeanPrice": round(last_px * p["target_mult"], 2),
                "recommendationKey": p["rec"],
                "recommendationMean": p["rec_mean"],
                "numberOfAnalystOpinions": 28,
                "freeCashflow": p["fcf"],
                "marketCap": p["mcap"],
                "shortPercentOfFloat": p["short_pct"],
                "fiftyTwoWeekHigh": float(df["High"].max()) if not df.empty else last_px * 1.15,
                "fiftyTwoWeekLow": float(df["Low"].min()) if not df.empty else last_px * 0.72,
            }

        if asset_class == "crypto":
            mcaps = {"BTC-USD": 1.88e12, "ETH-USD": 410e9, "SOL-USD": 98e9}
            vols = {"BTC-USD": 42e9, "ETH-USD": 22e9, "SOL-USD": 5.5e9}
            return {
                "shortName": symbol,
                "marketCap": mcaps.get(symbol, 15e9),
                "volume24Hr": vols.get(symbol, 1.2e9),
                "circulatingSupply": 19_800_000 if symbol == "BTC-USD" else 120_000_000,
                "beta": 1.85,
            }

        if asset_class == "etf":
            return {
                "shortName": symbol,
                "category": "Large Blend" if symbol == "SPY" else "Large Growth",
                "annualReportExpenseRatio": 0.0009 if symbol == "SPY" else 0.0020,
                "yield": 0.0125 if symbol == "SPY" else 0.0058,
                "beta3Year": 1.0 if symbol == "SPY" else 1.18,
                "totalAssets": 620e9 if symbol == "SPY" else 310e9,
                "trailingPE": 25.4 if symbol == "SPY" else 31.2,
            }

        return {"shortName": symbol, "beta": 0.35 if asset_class == "forex" else 0.55}
