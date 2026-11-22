from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class Candle(BaseModel):
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None


class Quote(BaseModel):
    instrument: str = "XAUUSD"
    bid: float | None = None
    ask: float | None = None
    last: float
    timestamp: datetime
    provider: str
    symbol: str
    previous_close: float | None = None
    daily_change: float | None = None
    daily_change_pct: float | None = None
    spread: float | None = None


class ProviderPayload(BaseModel):
    quote: Quote
    candles: dict[str, list[Candle]]
    sources: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
