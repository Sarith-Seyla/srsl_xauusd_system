from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

from core.market_data.types import Candle
from core.utils import ensure_utc

TIMEFRAME_SECONDS = {
    "M5": 5 * 60,
    "M15": 15 * 60,
    "H1": 60 * 60,
    "H4": 4 * 60 * 60,
    "D1": 24 * 60 * 60,
}

MIN_BARS = {"M5": 50, "M15": 80, "H1": 80, "H4": 80, "D1": 120}

# Age that means the feed is stale while the market is open.
STALE_AFTER = {
    "M5": timedelta(minutes=20),
    "M15": timedelta(minutes=45),
    "H1": timedelta(hours=3),
    "H4": timedelta(hours=10),
    "D1": timedelta(days=4),
}


def normalize(candles: list[Candle]) -> tuple[list[Candle], list[str]]:
    notes: list[str] = []
    if not candles:
        return [], notes
    ordered = sorted(candles, key=lambda candle: ensure_utc(candle.timestamp))
    if [c.timestamp for c in candles] != [c.timestamp for c in ordered]:
        notes.append("Candles arrived out of order and were sorted.")
    grouped: dict[datetime, list[Candle]] = {}
    for candle in ordered:
        grouped.setdefault(ensure_utc(candle.timestamp), []).append(candle)
    cleaned: list[Candle] = []
    identical = 0
    conflicts: list[str] = []
    for timestamp, items in grouped.items():
        if len(items) == 1:
            cleaned.append(items[0])
            continue
        signatures = {(item.open, item.high, item.low, item.close) for item in items}
        if len(signatures) > 1:
            conflicts.append(timestamp.isoformat())
        else:
            identical += 1
        cleaned.append(items[-1])
    if identical:
        notes.append(f"Removed {identical} identical duplicate candle(s).")
    if conflicts:
        notes.append("Conflicting duplicate candles at " + ", ".join(conflicts[:3]))
    return cleaned, notes


def market_is_closed(now: datetime) -> bool:
    """COMEX-style gold break: Friday 17:00 New York through Sunday 18:00 New York."""
    local = ensure_utc(now).astimezone(timezone.utc).astimezone(
        __import__("zoneinfo").ZoneInfo("America/New_York")
    )
    weekday = local.weekday()
    if weekday == 5:
        return True
    if weekday == 6 and local.hour < 18:
        return True
    if weekday == 4 and local.hour >= 17:
        return True
    return False


def assess(candles: list[Candle], timeframe: str, now: datetime) -> dict:
    issues: list[str] = []
    notes: list[str] = []
    cleaned, normalize_notes = normalize(candles)
    notes.extend(normalize_notes)
    if any(note.startswith("Conflicting duplicate") for note in normalize_notes):
        issues.append(f"{timeframe} has conflicting duplicate timestamps.")
    if len(cleaned) < MIN_BARS[timeframe]:
        issues.append(f"{timeframe} has {len(cleaned)} candles; {MIN_BARS[timeframe]} are required.")
    for candle in cleaned:
        if candle.high < candle.low or candle.high < max(candle.open, candle.close) or candle.low > min(candle.open, candle.close):
            issues.append(f"{timeframe} contains an OHLC relationship that is impossible.")
            break
    if len(cleaned) >= 3:
        frame = pd.DataFrame(
            {
                "timestamp": [ensure_utc(c.timestamp) for c in cleaned],
                "close": [c.close for c in cleaned],
            }
        )
        deltas = frame["timestamp"].diff().dt.total_seconds().dropna()
        expected = TIMEFRAME_SECONDS[timeframe]
        # Allow weekend gaps. Flag only unusually large gaps in the most recent bars.
        recent = deltas.tail(30)
        if len(recent) and timeframe != "D1":
            too_wide = recent[recent > expected * 6]
            if len(too_wide) >= 3:
                notes.append(f"{timeframe} has gaps in recent candles. Missing bars are not filled.")
    if cleaned:
        age = ensure_utc(now) - ensure_utc(cleaned[-1].timestamp)
        if age > STALE_AFTER[timeframe]:
            if market_is_closed(now):
                notes.append(f"{timeframe} last candle is from the prior session. The quoted market is closed.")
            else:
                issues.append(f"{timeframe} is stale. Last candle is {int(age.total_seconds() // 60)} minutes old.")
    if cleaned and market_is_closed(now) and timeframe in {"M5", "M15", "H1", "H4"}:
        issues.append(f"{timeframe} is not actionable because the tracked gold market is closed.")
    status = "incomplete" if any("required" in item or "impossible" in item or "Conflicting" in item or "conflicting" in item for item in issues) else "valid"
    if any("stale" in item or "not actionable" in item for item in issues):
        status = "stale" if status == "valid" else status
    if any("impossible" in item or "required" in item or "conflicting" in item.lower() for item in issues):
        status = "incomplete"
    return {
        "timeframe": timeframe,
        "status": status if cleaned or issues else "incomplete",
        "issues": issues,
        "notes": notes,
        "candles": cleaned,
        "bars": len(cleaned),
        "last_timestamp": cleaned[-1].timestamp if cleaned else None,
    }
