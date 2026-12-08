from __future__ import annotations

from core.market_data.mock import MockProvider
from core.market_data.mt5_feed import MetaTraderProvider
from core.market_data.twelvedata import TwelveDataProvider
from core.market_data.yahoo import YahooProvider


def build_provider(name: str, settings):
    if name == "mock":
        return MockProvider()
    if name == "mt5":
        return MetaTraderProvider(
            settings.mt5_symbol,
            settings.mt5_terminal_path,
            settings.mt5_server_utc_offset_hours,
        )
    if name == "twelvedata":
        return TwelveDataProvider(settings.twelvedata_api_key)
    return YahooProvider(settings.yahoo_symbol, settings.yahoo_fallback_symbol)
