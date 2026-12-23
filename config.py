"""Central configuration for the Multi-Asset Trading Bot."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.getenv("TRADING_BOT_DB", str(DATA_DIR / "trading_bot.db")))

# Default multi-asset watchlist covering Equities, ETFs, Crypto, Forex & Commodities
DEFAULT_WATCHLIST: List[Dict[str, str]] = [
    # Equities
    {"symbol": "AAPL", "name": "Apple Inc.", "asset_class": "equity"},
    {"symbol": "MSFT", "name": "Microsoft Corp.", "asset_class": "equity"},
    {"symbol": "NVDA", "name": "NVIDIA Corp.", "asset_class": "equity"},
    {"symbol": "GOOGL", "name": "Alphabet Inc.", "asset_class": "equity"},
    {"symbol": "AMZN", "name": "Amazon.com Inc.", "asset_class": "equity"},
    {"symbol": "TSLA", "name": "Tesla Inc.", "asset_class": "equity"},
    {"symbol": "JPM", "name": "JPMorgan Chase", "asset_class": "equity"},
    # ETFs
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "asset_class": "etf"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "asset_class": "etf"},
    # Crypto
    {"symbol": "BTC-USD", "name": "Bitcoin", "asset_class": "crypto"},
    {"symbol": "ETH-USD", "name": "Ethereum", "asset_class": "crypto"},
    {"symbol": "SOL-USD", "name": "Solana", "asset_class": "crypto"},
    # Forex & Commodities
    {"symbol": "EURUSD=X", "name": "EUR / USD", "asset_class": "forex"},
    {"symbol": "GBPUSD=X", "name": "GBP / USD", "asset_class": "forex"},
    {"symbol": "GC=F", "name": "Gold Futures", "asset_class": "commodity"},
    {"symbol": "CL=F", "name": "Crude Oil WTI", "asset_class": "commodity"},
]

# Macro benchmarks for fundamental/regime context
MACRO_SYMBOLS: Dict[str, str] = {
    "vix": "^VIX",
    "us10y": "^TNX",
    "us3m": "^IRX",
    "sp500": "^GSPC",
    "dxy": "DX-Y.NYB",
}


def infer_asset_class(symbol: str) -> str:
    """Infer asset class from a Yahoo Finance ticker symbol."""
    s = symbol.upper().strip()
    if s.endswith("=X"):
        return "forex"
    if s.endswith("=F"):
        return "commodity"
    if s.endswith("-USD") or s.endswith("-USDT") or s.endswith("-EUR") or s.endswith("-BTC"):
        return "crypto"
    if s in {"SPY", "QQQ", "VOO", "VTI", "IWM", "DIA", "GLD", "SLV", "TLT", "XLK", "XLF", "XLE", "ARKK"}:
        return "etf"
    return "equity"


@dataclass
class BotConfig:
    """Runtime-configurable bot parameters."""

    # Paper account
    initial_capital: float = 100_000.0
    commission_bps: float = 5.0       # 0.05% per side
    slippage_bps: float = 3.0         # 0.03% simulated slippage

    # Signal weights (normalized dynamically per asset class)
    technical_weight: float = 0.55
    fundamental_weight: float = 0.35
    macro_weight: float = 0.10

    # Signal thresholds (composite score in [-100, +100])
    strong_buy_threshold: float = 50.0
    buy_threshold: float = 22.0
    sell_threshold: float = -22.0
    strong_sell_threshold: float = -50.0
    min_confidence_to_trade: float = 48.0

    # Risk management
    max_risk_per_trade_pct: float = 1.5       # % of equity risked to stop-loss
    max_position_pct: float = 15.0            # Max allocation to single asset
    max_open_positions: int = 8               # Max concurrent holdings
    daily_loss_limit_pct: float = 4.0         # Circuit breaker
    max_drawdown_limit_pct: float = 15.0      # Global kill-switch threshold
    atr_stop_multiplier: float = 2.0          # Stop-loss distance in ATR
    tp1_rr_ratio: float = 2.0                 # Take-profit 1 risk:reward
    tp2_rr_ratio: float = 3.2                 # Take-profit 2 risk:reward
    trailing_stop_enabled: bool = True
    trailing_stop_atr_mult: float = 2.2

    # Automation loop
    auto_trade_enabled: bool = False          # User can toggle live auto-execution in UI
    scan_interval_seconds: int = 300          # 5 min cycle when running
    allow_short_selling: bool = False         # Spot/long-only default for safety
    default_period: str = "1y"
    default_interval: str = "1d"

    # Data caching
    price_cache_ttl_seconds: int = 120
    fundamental_cache_ttl_seconds: int = 1800
    macro_cache_ttl_seconds: int = 600
    allow_synthetic_fallback: bool = True

    # Server
    host: str = field(default_factory=lambda: os.getenv("BOT_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: int(os.getenv("BOT_PORT", "8000")))

    def to_dict(self) -> Dict[str, object]:
        return {
            "initial_capital": self.initial_capital,
            "commission_bps": self.commission_bps,
            "slippage_bps": self.slippage_bps,
            "technical_weight": self.technical_weight,
            "fundamental_weight": self.fundamental_weight,
            "macro_weight": self.macro_weight,
            "strong_buy_threshold": self.strong_buy_threshold,
            "buy_threshold": self.buy_threshold,
            "sell_threshold": self.sell_threshold,
            "strong_sell_threshold": self.strong_sell_threshold,
            "min_confidence_to_trade": self.min_confidence_to_trade,
            "max_risk_per_trade_pct": self.max_risk_per_trade_pct,
            "max_position_pct": self.max_position_pct,
            "max_open_positions": self.max_open_positions,
            "daily_loss_limit_pct": self.daily_loss_limit_pct,
            "max_drawdown_limit_pct": self.max_drawdown_limit_pct,
            "atr_stop_multiplier": self.atr_stop_multiplier,
            "tp1_rr_ratio": self.tp1_rr_ratio,
            "tp2_rr_ratio": self.tp2_rr_ratio,
            "trailing_stop_enabled": self.trailing_stop_enabled,
            "trailing_stop_atr_mult": self.trailing_stop_atr_mult,
            "auto_trade_enabled": self.auto_trade_enabled,
            "scan_interval_seconds": self.scan_interval_seconds,
            "allow_short_selling": self.allow_short_selling,
            "default_period": self.default_period,
            "default_interval": self.default_interval,
        }

    def update(self, patch: Dict[str, object]) -> None:
        for key, value in patch.items():
            if hasattr(self, key) and key not in {"host", "port"}:
                expected_type = type(getattr(self, key))
                try:
                    if expected_type is bool:
                        setattr(self, key, bool(value))
                    elif expected_type is int:
                        setattr(self, key, int(value))
                    elif expected_type is float:
                        setattr(self, key, float(value))
                    elif expected_type is str:
                        setattr(self, key, str(value))
                except (ValueError, TypeError):
                    pass
