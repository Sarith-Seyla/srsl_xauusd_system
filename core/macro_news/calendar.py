from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

PUBLIC_FOREX_CALENDAR = "https://showmytrades.com/api/public/calendar/v1?currency=USD&impact=high,medium,low&days=7"


def fetch_calendar(url: str) -> dict:
    """USD events from a public forex calendar. CPI, NFP, FOMC, and rate decisions are included when the week has them."""
    primary = url or PUBLIC_FOREX_CALENDAR
    loaded = _load(primary)
    if loaded.get("status") != "available" and primary != PUBLIC_FOREX_CALENDAR:
        fallback = _load(PUBLIC_FOREX_CALENDAR)
        if fallback.get("status") == "available":
            return fallback
    return loaded


def _load(url: str) -> dict:
    try:
        response = httpx.get(url, timeout=20, headers={"User-Agent": "xauusd-ai-analyst/1.0", "Accept": "application/json"})
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        detail = str(exc).splitlines()[0][:180]
        return {"status": "unavailable", "events": [], "sources": [{"name": "forex calendar", "url": url}], "error": f"The forex calendar feed failed. {detail}"}
    events = _events(payload, url)
    return {
        "status": "available",
        "events": events,
        "sources": [{"name": "Public USD forex calendar", "url": url, "note": "USD releases, including CPI, NFP, FOMC, and rate decisions when scheduled."}],
        "error": None,
    }


def _events(payload, url: str) -> list[dict]:
    rows = payload.get("events") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return []
    events = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        name = item.get("title") or item.get("name") or ""
        currency = (item.get("country") or item.get("currency") or "").upper()
        if currency != "USD":
            continue
        when = _parse_time(item.get("date") or item.get("time"))
        if when is None:
            continue
        events.append(
            {
                "name": name,
                "currency": "USD",
                "impact": str(item.get("impact") or "unknown").lower(),
                "time": when,
                "forecast": _blank(item.get("forecast")),
                "previous": _blank(item.get("previous")),
                "actual": _blank(item.get("actual")),
                "source": "Public USD forex calendar",
                "url": url,
            }
        )
    events.sort(key=lambda item: item["time"])
    return events


def _blank(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_time(value):
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = None
        for fmt in ("%m-%d-%Y %I:%M%p", "%m-%d-%Y %I:%M %p", "%Y.%m.%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        # The public calendar feed stamps naive US event times in New York local time.
        parsed = parsed.replace(tzinfo=ZoneInfo("America/New_York"))
    return parsed.astimezone(ZoneInfo("UTC"))
