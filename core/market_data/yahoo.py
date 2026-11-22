from __future__ import annotations

from datetime import datetime, timezone

import httpx

from core.features.aggregate import aggregate
from core.market_data.types import Candle, ProviderPayload, Quote

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
REQUESTS = {
    "D1": ("1d", "5y"),
    "H1": ("60m", "60d"),
    "M15": ("15m", "60d"),
    "M5": ("5m", "5d"),
}


class YahooProvider:
    name = "yahoo"

    def __init__(self, symbol: str = "XAUUSD=X", fallback_symbol: str = "GC=F"):
        self.symbol = symbol
        self.fallback_symbol = fallback_symbol

    def fetch(self) -> ProviderPayload:
        symbol, warnings = self._resolve_symbol()
        candles: dict[str, list[Candle]] = {}
        quote: Quote | None = None
        sources = []
        with httpx.Client(timeout=20, headers={"User-Agent": "xauusd-ai-analyst/1.0"}) as client:
            for timeframe, (interval, range_) in REQUESTS.items():
                payload = self._get(client, symbol, interval, range_)
                parsed_quote, parsed = parse_yahoo_chart(payload, symbol)
                candles[timeframe] = parsed
                quote = parsed_quote
                sources.append(
                    {
                        "name": "Yahoo Finance chart",
                        "symbol": symbol,
                        "timeframe": timeframe,
                        "interval": interval,
                        "range": range_,
                        "url": CHART_URL.format(symbol=symbol),
                    }
                )
        if quote is None:
            raise RuntimeError("Yahoo Finance returned no quote.")
        candles["H4"] = aggregate(candles.get("H1", []), 4)
        note = (
            "Yahoo Finance market data. XAUUSD=X is a spot-style symbol when the feed provides it. "
            "GC=F is COMEX gold futures and is a proxy, not broker XAUUSD spot."
        )
        if symbol == "GC=F":
            warnings.append("Using GC=F COMEX gold futures as a proxy because the spot symbol was unavailable. Levels are for that symbol, not a broker XAUUSD quote.")
        warnings.append(note)
        return ProviderPayload(quote=quote, candles=candles, sources=sources, warnings=warnings)

    def _resolve_symbol(self) -> tuple[str, list[str]]:
        try:
            with httpx.Client(timeout=15, headers={"User-Agent": "xauusd-ai-analyst/1.0"}) as client:
                payload = self._get(client, self.symbol, "1d", "5d")
            quote, candles = parse_yahoo_chart(payload, self.symbol)
            if candles and quote.last:
                return self.symbol, []
        except Exception:
            pass
        return self.fallback_symbol, []

    def _get(self, client: httpx.Client, symbol: str, interval: str, range_: str) -> dict:
        response = client.get(CHART_URL.format(symbol=symbol), params={"interval": interval, "range": range_})
        response.raise_for_status()
        return response.json()


def parse_yahoo_chart(payload: dict, symbol: str) -> tuple[Quote, list[Candle]]:
    chart = payload.get("chart") or {}
    error = chart.get("error")
    if error:
        raise RuntimeError(str(error.get("description") or error))
    result = (chart.get("result") or [None])[0]
    if not result:
        raise RuntimeError(f"Yahoo Finance returned no candles for {symbol}.")
    meta = result.get("meta") or {}
    timestamps = result.get("timestamp") or []
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    candles: list[Candle] = []
    for index, stamp in enumerate(timestamps):
        values = {key: _at(quote.get(key), index) for key in ("open", "high", "low", "close", "volume")}
        if None in (values["open"], values["high"], values["low"], values["close"]):
            continue
        candles.append(
            Candle(
                timestamp=datetime.fromtimestamp(int(stamp), tz=timezone.utc),
                open=values["open"],
                high=values["high"],
                low=values["low"],
                close=values["close"],
                volume=values["volume"],
            )
        )
    if not candles:
        raise RuntimeError(f"Yahoo Finance candles for {symbol} were empty.")
    last = float(meta.get("regularMarketPrice") or candles[-1].close)
    previous = meta.get("previousClose") or meta.get("chartPreviousClose")
    previous_f = float(previous) if previous is not None else None
    change = None if previous_f is None else last - previous_f
    change_pct = None if not previous_f else (change / previous_f) * 100
    market_time = meta.get("regularMarketTime")
    timestamp = datetime.fromtimestamp(int(market_time), tz=timezone.utc) if market_time else candles[-1].timestamp
    return (
        Quote(
            last=last,
            timestamp=timestamp,
            provider="Yahoo Finance",
            symbol=symbol,
            previous_close=previous_f,
            daily_change=change,
            daily_change_pct=change_pct,
        ),
        candles,
    )


def _at(values, index):
    if not values or index >= len(values) or values[index] is None:
        return None
    return float(values[index])
