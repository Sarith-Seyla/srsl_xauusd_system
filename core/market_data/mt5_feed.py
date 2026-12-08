from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from core.market_data.types import Candle, ProviderPayload, Quote

# Counts are large enough for EMA200 on every timeframe the analyst uses.
REQUESTS = {
    "M1": ("TIMEFRAME_M1", 1500),
    "M5": ("TIMEFRAME_M5", 5000),
    "M15": ("TIMEFRAME_M15", 8000),
    "H1": ("TIMEFRAME_H1", 4000),
    "H4": ("TIMEFRAME_H4", 1600),
    "D1": ("TIMEFRAME_D1", 500),
}

_SESSION_LOCK = threading.RLock()
_SESSION = {"ready": False}


class MetaTraderProvider:
    """Read bid candles from a local MetaTrader 5 terminal.

    The phone chart and this feed match when the desktop terminal is logged into
    the same broker account and the same symbol is visible. The connection is
    used for quotes and candles only. This class never sends an order.
    """

    name = "mt5"

    def __init__(self, symbol: str = "XAUUSD", terminal_path: str = "", server_utc_offset_hours: float = 0):
        self.symbol = symbol.strip()
        self.terminal_path = terminal_path.strip()
        self.offset = timedelta(hours=float(server_utc_offset_hours or 0))
        self._clock_checked = False

    def fetch(self) -> ProviderPayload:
        try:
            mt5 = self._open()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(
                "MetaTrader 5 did not respond. Open the desktop terminal, log in, and show "
                f"{self.symbol} in Market Watch. This app reads prices only and does not send orders."
            ) from exc
        try:
            with _SESSION_LOCK:
                _SESSION["ready"] = True
                return self._fetch(mt5)
        except Exception:
            self._reset(mt5)
            raise

    def read_live(self, seconds: int = 180) -> dict:
        """Latest bid plus one-second bars built from the terminal's recent ticks."""
        mt5 = self._open()
        with _SESSION_LOCK:
            _SESSION["ready"] = True
            self._ensure_symbol(mt5)
            self._match_machine_clock(mt5)
            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None or not tick.bid:
                raise RuntimeError(f"MetaTrader 5 returned no bid for {self.symbol}.")
            start = datetime.now(timezone.utc) - timedelta(seconds=seconds + 5)
            raw = mt5.copy_ticks_from(self.symbol, start, 100_000, mt5.COPY_TICKS_ALL)
            if raw is None:
                raw = mt5.copy_ticks_from(self.symbol, start.replace(tzinfo=None), 100_000, mt5.COPY_TICKS_ALL)
        bid = float(tick.bid)
        ask = float(tick.ask) if tick.ask else None
        return {
            "symbol": self.symbol,
            "provider": "MetaTrader 5",
            "last": bid,
            "bid": bid,
            "ask": ask,
            "spread": None if ask is None else round(ask - bid, 3),
            "timestamp": self._to_utc(int(tick.time)).isoformat(),
            "seconds": _second_bars(raw, self.offset)[-seconds:],
        }

    def _open(self):
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise RuntimeError('The MetaTrader 5 Python package is not installed. Run: pip install -e ".[mt5]"') from exc
        with _SESSION_LOCK:
            if _SESSION["ready"]:
                return mt5
        kwargs = {"path": self.terminal_path} if self.terminal_path else {}
        result: dict = {}
        finished = threading.Event()

        def _connect() -> None:
            result["ok"] = mt5.initialize(**kwargs)
            if not result["ok"]:
                result["error"] = mt5.last_error()
            finished.set()

        threading.Thread(target=_connect, daemon=True).start()
        if not finished.wait(8) or not result.get("ok"):
            code, message = result.get("error") or ("", "no response")
            raise RuntimeError(f"MetaTrader 5 is not connected ({code}: {message}).")
        return mt5

    def _reset(self, mt5) -> None:
        with _SESSION_LOCK:
            _SESSION["ready"] = False
            mt5.shutdown()

    def _fetch(self, mt5) -> ProviderPayload:
        self._ensure_symbol(mt5)
        self._match_machine_clock(mt5)
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None or not tick.bid:
            raise RuntimeError(f"MetaTrader 5 returned no bid for {self.symbol}.")
        candles = {}
        for timeframe, (constant_name, count) in REQUESTS.items():
            rates = mt5.copy_rates_from_pos(self.symbol, getattr(mt5, constant_name), 0, count)
            if rates is None or len(rates) == 0:
                if timeframe == "M1":
                    continue
                code, message = mt5.last_error()
                raise RuntimeError(f"No {timeframe} candles for {self.symbol} ({code}: {message}).")
            candles[timeframe] = [self._candle(row) for row in rates]
        bid = float(tick.bid)
        ask = float(tick.ask) if tick.ask else None
        spread = None if ask is None else round(ask - bid, 3)
        previous = candles["D1"][-2].close if len(candles["D1"]) >= 2 else None
        change = None if previous is None else bid - previous
        quote = Quote(
            last=bid,
            bid=bid,
            ask=ask,
            spread=spread,
            timestamp=self._to_utc(int(tick.time)),
            provider="MetaTrader 5",
            symbol=self.symbol,
            previous_close=previous,
            daily_change=change,
            daily_change_pct=None if not previous else (change / previous) * 100,
        )
        warning = (
            f"Bid prices for {self.symbol} from the desktop MetaTrader 5 terminal. "
            "The phone chart matches these numbers when that terminal is logged into the same account. "
            "No order is sent."
        )
        if self.offset:
            hours = self.offset.total_seconds() / 3600
            warning += f" Broker server clock is treated as UTC{hours:+g} when storing candle times."
        return ProviderPayload(
            quote=quote,
            candles=candles,
            sources=[{"name": "MetaTrader 5", "symbol": self.symbol, "note": "Broker bid candles from the local terminal."}],
            warnings=[warning],
        )

    def _ensure_symbol(self, mt5) -> None:
        info = mt5.symbol_info(self.symbol)
        if info is None:
            found = []
            for item in mt5.symbols_get("*XAU*") or []:
                name = getattr(item, "name", "")
                if "XAU" in name.upper():
                    found.append(name)
            listed = ", ".join(found[:12]) or "none"
            raise RuntimeError(
                f"{self.symbol} is not on this terminal. Gold symbols available: {listed}. "
                "Set MT5_SYMBOL to the exact name in Market Watch."
            )
        if not info.visible and not mt5.symbol_select(self.symbol, True):
            raise RuntimeError(f"Could not add {self.symbol} to Market Watch.")

    def _candle(self, row) -> Candle:
        return Candle(
            timestamp=self._to_utc(int(row["time"])),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["tick_volume"]) if row["tick_volume"] is not None else None,
        )

    def _match_machine_clock(self, mt5) -> None:
        """The analysis clock is this machine. A broker clock that is a whole number of hours ahead must use the same UTC."""
        if self._clock_checked or self.offset:
            self._clock_checked = True
            return
        self._clock_checked = True
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None or not getattr(tick, "time", None):
            return
        server = datetime.fromtimestamp(int(tick.time), tz=timezone.utc)
        self.offset = clock_offset(server, datetime.now(timezone.utc), self.offset)

    def _to_utc(self, server_timestamp: int) -> datetime:
        # MetaTrader stores the broker server clock in the timestamp field.
        return datetime.fromtimestamp(server_timestamp, tz=timezone.utc) - self.offset


def clock_offset(server_time: datetime, machine_time: datetime, configured: timedelta) -> timedelta:
    """Use a configured offset. Otherwise adopt a whole-hour gap between the terminal and this machine."""
    if configured:
        return configured
    skew = (server_time - machine_time).total_seconds()
    hours = round(skew / 3600)
    if hours and abs(skew - hours * 3600) <= 180:
        return timedelta(hours=hours)
    return configured


def _second_bars(raw, offset: timedelta) -> list[dict]:
    if raw is None or len(raw) == 0:
        return []
    bars: dict[int, dict] = {}
    for row in raw:
        bid = float(row["bid"])
        if bid <= 0:
            continue
        stamp = int(row["time"]) - int(offset.total_seconds())
        bar = bars.get(stamp)
        if bar is None:
            bars[stamp] = {"time": stamp, "open": bid, "high": bid, "low": bid, "close": bid}
            continue
        bar["high"] = max(bar["high"], bid)
        bar["low"] = min(bar["low"], bid)
        bar["close"] = bid
    return [bars[key] for key in sorted(bars)]


def close_mt5() -> None:
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return
    with _SESSION_LOCK:
        if _SESSION["ready"]:
            mt5.shutdown()
        _SESSION["ready"] = False
