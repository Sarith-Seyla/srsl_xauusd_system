from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

USD_WORDS = (
    "cpi",
    "pce",
    "nfp",
    "nonfarm",
    "payroll",
    "unemployment",
    "fomc",
    "fed",
    "powell",
    "gdp",
    "retail sales",
    "ism",
    "pmi",
    "claims",
    "inflation",
    "interest rate",
)


def fetch_calendar(url: str) -> dict:
    if not url:
        return {"status": "unavailable", "events": [], "sources": [], "error": "No calendar URL configured."}
    try:
        response = httpx.get(url, timeout=20, headers={"User-Agent": "xauusd-ai-analyst/1.0"})
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:
        return {"status": "unavailable", "events": [], "sources": [{"name": "calendar", "url": url}], "error": str(exc)}
    events = []
    for item in payload if isinstance(payload, list) else []:
        name = item.get("title") or item.get("name") or ""
        currency = (item.get("country") or item.get("currency") or "").upper()
        if currency != "USD":
            continue
        if not any(word in name.lower() for word in USD_WORDS):
            continue
        when = _parse_time(item.get("date") or item.get("time"))
        if when is None:
            continue
        impact = str(item.get("impact") or "unknown").lower()
        events.append(
            {
                "name": name,
                "currency": "USD",
                "impact": impact,
                "time": when,
                "forecast": item.get("forecast") or None,
                "previous": item.get("previous") or None,
                "actual": item.get("actual") or None,
                "source": "Forex Factory calendar mirror",
                "url": url,
            }
        )
    return {
        "status": "available",
        "events": events,
        "sources": [{"name": "Forex Factory calendar mirror", "url": url, "note": "Filtered to selected USD events."}],
        "error": None,
    }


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
