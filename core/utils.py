from __future__ import annotations

import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ICT = ZoneInfo("Asia/Phnom_Penh")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def num(value) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def price(value) -> float | None:
    parsed = num(value)
    if parsed is None:
        return None
    return round(parsed, 2)


def format_ict(value: datetime, zone: str = "Asia/Phnom_Penh") -> str:
    local = ensure_utc(value).astimezone(ZoneInfo(zone))
    label = "ICT" if zone == "Asia/Phnom_Penh" else zone
    return local.strftime(f"%Y-%m-%d %H:%M {label}")


def iso(value: datetime) -> str:
    return ensure_utc(value).isoformat()
