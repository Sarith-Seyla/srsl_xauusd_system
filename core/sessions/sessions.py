from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from core.market_data.types import Candle
from core.utils import ensure_utc, price

SESSIONS = {
    "asian": {"timezone": "Asia/Tokyo", "start": 9, "end": 18, "label": "Asian"},
    "london": {"timezone": "Europe/London", "start": 8, "end": 17, "label": "London"},
    "new_york": {"timezone": "America/New_York", "start": 8, "end": 17, "label": "New York"},
}


def _window(now: datetime, tz_name: str, start_hour: int, end_hour: int) -> tuple[datetime, datetime, bool]:
    tz = ZoneInfo(tz_name)
    local = ensure_utc(now).astimezone(tz)
    start = local.replace(hour=start_hour, minute=0, second=0, microsecond=0)
    end = local.replace(hour=end_hour, minute=0, second=0, microsecond=0)
    active = start <= local < end
    if local < start:
        start -= timedelta(days=1)
        end -= timedelta(days=1)
        active = False
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc), active


def active_sessions(now: datetime) -> list[dict]:
    rows = []
    for key, spec in SESSIONS.items():
        start, end, active = _window(now, spec["timezone"], spec["start"], spec["end"])
        rows.append(
            {
                "id": key,
                "label": spec["label"],
                "timezone": spec["timezone"],
                "active": active,
                "window_start": start.isoformat(),
                "window_end": end.isoformat(),
            }
        )
    active_ids = [row["id"] for row in rows if row["active"]]
    return rows, active_ids


def session_context(candles: list[Candle], now: datetime) -> dict:
    """Session membership uses each market's local clock, including daylight saving."""
    definitions, active_ids = active_sessions(now)
    levels = []
    for row, spec in zip(definitions, SESSIONS.values()):
        start = datetime.fromisoformat(row["window_start"])
        end = datetime.fromisoformat(row["window_end"])
        inside = [candle for candle in candles if start <= ensure_utc(candle.timestamp) < end]
        if not inside:
            row["high"] = None
            row["low"] = None
            row["bars"] = 0
            continue
        high = max(candle.high for candle in inside)
        low = min(candle.low for candle in inside)
        row["high"] = price(high)
        row["low"] = price(low)
        row["bars"] = len(inside)
        levels.append(
            {
                "type": "session_high",
                "price": price(high),
                "timeframe": "M15",
                "label": f"{spec['label']} session high",
                "method": f"Max high of M15 candles inside {spec['timezone']} {spec['start']:02d}:00-{spec['end']:02d}:00.",
                "quality": "rule",
                "source_timestamps": [ensure_utc(inside[-1].timestamp).isoformat()],
            }
        )
        levels.append(
            {
                "type": "session_low",
                "price": price(low),
                "timeframe": "M15",
                "label": f"{spec['label']} session low",
                "method": f"Min low of M15 candles inside {spec['timezone']} {spec['start']:02d}:00-{spec['end']:02d}:00.",
                "quality": "rule",
                "source_timestamps": [ensure_utc(inside[-1].timestamp).isoformat()],
            }
        )
    overlap = len(active_ids) >= 2
    if overlap:
        label = " + ".join(item["label"] for item in definitions if item["active"]) + " overlap"
    elif active_ids:
        label = next(item["label"] for item in definitions if item["active"])
    else:
        label = "Between main sessions"
    return {
        "timezone_note": "Session clocks follow Asia/Tokyo, Europe/London, and America/New_York so daylight saving is included. Display time is separate.",
        "active": active_ids,
        "overlap": overlap,
        "label": label,
        "sessions": definitions,
        "levels": levels,
    }
