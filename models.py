"""Pydantic request/response models for the Trading Bot REST & Auth API."""

from __future__ import annotations

from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=4, max_length=255)
    username: str = Field(..., min_length=2, max_length=60)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="", max_length=120)
    initial_capital: float = Field(default=100_000.0, gt=100, le=100_000_000)


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=2, max_length=255, description="Email or username")
    password: str = Field(..., min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    email: Optional[str] = Field(default=None, min_length=4, max_length=255)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class WatchlistItemRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)
    name: Optional[str] = None
    asset_class: Optional[str] = None


class ManualOrderRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=20)
    side: str = Field(..., pattern="^(BUY|SELL)$")
    quantity: Optional[float] = Field(default=None, gt=0)
    notional_usd: Optional[float] = Field(default=None, gt=0)
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    reason: str = "Manual trade from dashboard"


class PositionStopsRequest(BaseModel):
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)


class BacktestRequest(BaseModel):
    symbol: str = "AAPL"
    period: str = "2y"
    interval: str = "1d"
    initial_capital: float = Field(default=100_000.0, gt=100)
    risk_per_trade_pct: float = Field(default=1.5, gt=0.1, le=10.0)
    buy_threshold: float = Field(default=20.0, ge=0, le=90)
    sell_threshold: float = Field(default=-18.0, ge=-90, le=0)
    atr_stop_mult: float = Field(default=2.0, gt=0.5, le=6.0)
    tp_rr_ratio: float = Field(default=2.5, gt=0.5, le=10.0)
    use_trailing_stop: bool = True
    strategy: str = Field(default="composite_ta", pattern="^(composite_ta|trend_following|mean_reversion|breakout)$")


class BotSettingsPatch(BaseModel):
    settings: Dict[str, Any]


class ResetAccountRequest(BaseModel):
    initial_capital: float = Field(default=100_000.0, gt=100)
