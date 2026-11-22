from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from core.features.aggregate import aggregate
from core.market_data.types import Candle, ProviderPayload, Quote


class MockProvider:
    """Deterministic XAUUSD-like candles for offline development and tests.

    The series is synthetic. The source label says so, and it must not be presented as a live feed.
    """

    name = "mock"

    def fetch(self, now: datetime | None = None) -> ProviderPayload:
        moment = now or datetime.now(timezone.utc)
        start = moment - timedelta(minutes=15 * 5000)
        # Anchor the series so the last bar is the current M15 boundary.
        start = start.replace(minute=(start.minute // 15) * 15, second=0, microsecond=0)
        m15 = _series(start, 5000, 15)
        h1 = aggregate(m15, 1)
        daily = _daily_history(m15[-1].close, m15[-1].timestamp)
        h4 = aggregate(h1, 4)
        m5 = _series(moment - timedelta(minutes=5 * 400), 400, 5, origin=m15[-1].close - 8)
        last = m15[-1].close
        quote = Quote(
            last=round(last, 2),
            bid=round(last - 0.15, 2),
            ask=round(last + 0.15, 2),
            spread=0.30,
            timestamp=m15[-1].timestamp,
            provider="Synthetic mock",
            symbol="XAUUSD-MOCK",
            previous_close=round(daily[-2].close, 2),
            daily_change=round(last - daily[-2].close, 2),
            daily_change_pct=round(((last - daily[-2].close) / daily[-2].close) * 100, 3),
        )
        return ProviderPayload(
            quote=quote,
            candles={"M5": m5, "M15": m15, "H1": h1, "H4": h4, "D1": daily},
            sources=[{"name": "Synthetic mock", "symbol": "XAUUSD-MOCK", "note": "Generated candles, not a market."}],
            warnings=["Mock provider is synthetic. Do not treat these prices as live XAUUSD."],
        )


def _series(start: datetime, count: int, minutes: int, origin: float = 4000.0) -> list[Candle]:
    price = origin
    rows = []
    for index in range(count):
        drift = 0.08 if minutes >= 15 else 0.03
        wave = math.sin(index / 17) * (0.35 if minutes >= 15 else 0.15)
        pullback = -0.22 if index > count - 48 else 0.0
        open_ = price
        close = price + drift + wave * 0.08 + pullback
        high = max(open_, close) + 0.55
        low = min(open_, close) - 0.45
        rows.append(
            Candle(
                timestamp=start + timedelta(minutes=minutes * index),
                open=round(open_, 2),
                high=round(high, 2),
                low=round(low, 2),
                close=round(close, 2),
                volume=100 + index % 7,
            )
        )
        price = close
    return rows


def _daily_history(end_close: float, end: datetime) -> list[Candle]:
    """320 daily bars so EMA200 can be calculated. The path ends at the intraday price."""
    days = 320
    end_day = end.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    price = end_close - days * 0.45
    rows = []
    for index in range(days):
        drift = 0.45
        wave = math.sin(index / 9) * 1.2
        open_ = price
        close = price + drift + wave * 0.1
        if index == days - 1:
            close = end_close
        high = max(open_, close) + 3.5
        low = min(open_, close) - 3.0
        rows.append(
            Candle(
                timestamp=end_day - timedelta(days=days - 1 - index),
                open=round(open_, 2),
                high=round(high, 2),
                low=round(low, 2),
                close=round(close, 2),
                volume=1000 + index,
            )
        )
        price = close
    return rows
