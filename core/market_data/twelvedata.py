from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from core.market_data.types import Candle, ProviderPayload, Quote

INTERVALS = {"M5": "5min", "M15": "15min", "H1": "1h", "H4": "4h", "D1": "1day"}


class TwelveDataProvider:
    name = "twelvedata"

    def __init__(self, api_key: str):
        if not api_key:
            raise RuntimeError("TWELVEDATA_API_KEY is empty.")
        self.api_key = api_key

    def fetch(self) -> ProviderPayload:
        candles: dict[str, list[Candle]] = {}
        with httpx.Client(timeout=20) as client:
            quote_response = client.get(
                "https://api.twelvedata.com/quote",
                params={"symbol": "XAU/USD", "apikey": self.api_key},
            )
            quote_response.raise_for_status()
            quote_payload = quote_response.json()
            if quote_payload.get("status") == "error":
                raise RuntimeError(quote_payload.get("message") or "Twelve Data quote failed.")
            for timeframe, interval in INTERVALS.items():
                response = client.get(
                    "https://api.twelvedata.com/time_series",
                    params={"symbol": "XAU/USD", "interval": interval, "outputsize": 500, "apikey": self.api_key, "order": "ASC"},
                )
                response.raise_for_status()
                payload = response.json()
                if payload.get("status") == "error":
                    raise RuntimeError(payload.get("message") or f"Twelve Data {timeframe} failed.")
                candles[timeframe] = [_candle(row) for row in payload.get("values") or [] if _complete(row)]
        last = float(quote_payload["close"])
        previous = quote_payload.get("previous_close")
        previous_f = float(previous) if previous not in (None, "") else None
        change = None if previous_f is None else last - previous_f
        stamp = quote_payload.get("timestamp")
        when = datetime.fromtimestamp(int(stamp), tz=timezone.utc) if str(stamp).isdigit() else candles["M15"][-1].timestamp
        quote = Quote(
            last=last,
            timestamp=when,
            provider="Twelve Data",
            symbol="XAU/USD",
            previous_close=previous_f,
            daily_change=change,
            daily_change_pct=None if not previous_f else (change / previous_f) * 100,
        )
        return ProviderPayload(
            quote=quote,
            candles=candles,
            sources=[{"name": "Twelve Data", "symbol": "XAU/USD", "url": "https://twelvedata.com"}],
            warnings=["Twelve Data XAU/USD feed. Bid/ask spread is not assumed."],
        )


def _complete(row: dict) -> bool:
    return all(row.get(key) not in (None, "") for key in ("datetime", "open", "high", "low", "close"))


def _candle(row: dict) -> Candle:
    raw = row["datetime"]
    if len(raw) == 10:
        stamp = datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
    else:
        stamp = datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
    return Candle(
        timestamp=stamp,
        open=float(row["open"]),
        high=float(row["high"]),
        low=float(row["low"]),
        close=float(row["close"]),
        volume=float(row["volume"]) if row.get("volume") not in (None, "") else None,
    )
