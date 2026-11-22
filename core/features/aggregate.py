from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.market_data.types import Candle
from core.utils import ensure_utc


def aggregate(candles: list[Candle], hours: int) -> list[Candle]:
    """Build higher-timeframe candles aligned to UTC hour boundaries."""
    buckets: dict[datetime, list[Candle]] = {}
    for candle in sorted(candles, key=lambda item: ensure_utc(item.timestamp)):
        ts = ensure_utc(candle.timestamp).astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        bucket = ts.replace(hour=(ts.hour // hours) * hours)
        buckets.setdefault(bucket, []).append(candle)
    rows: list[Candle] = []
    for bucket, items in buckets.items():
        rows.append(
            Candle(
                timestamp=bucket,
                open=items[0].open,
                high=max(item.high for item in items),
                low=min(item.low for item in items),
                close=items[-1].close,
                volume=None if all(item.volume is None for item in items) else sum(item.volume or 0 for item in items),
            )
        )
    return rows


def expected_open(timestamp: datetime, hours: int) -> datetime:
    ts = ensure_utc(timestamp).astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return ts.replace(hour=(ts.hour // hours) * hours)


def add_minutes(timestamp: datetime, minutes: int) -> datetime:
    return ensure_utc(timestamp) + timedelta(minutes=minutes)
