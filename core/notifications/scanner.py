from __future__ import annotations

from datetime import datetime, timedelta

from core.utils import ensure_utc

RANK = {
    "setup_forming": 1,
    "qualified_setup": 2,
    "entry_zone_reached": 3,
    "confirmation": 4,
    "news_caution": 5,
    "invalidated": 6,
    "expired": 7,
}


def scan(report: dict, preferences: dict, previous: list[dict], now: datetime) -> list[dict]:
    """Return alert payloads. The caller dedupes, rate-limits, and sends them.

    Alerts are information. They never include an order instruction.
    """
    if report["data_status"] != "valid":
        return []
    recommendation = report["recommendation"]
    direction = recommendation["direction"]
    zone = recommendation.get("entry_zone")
    stop = recommendation.get("stop_reference")
    entry = recommendation.get("entry_reference")
    if direction not in ("bullish", "bearish") or not zone or stop is None or entry is None:
        return []
    setup_id = f"{direction}:{round(entry, 1)}:{round(stop, 1)}"
    prior = [item for item in previous if item.get("setup_id") == setup_id and item.get("status") == "sent"]
    last_rank = max((RANK.get(item.get("lifecycle"), 0) for item in prior), default=0)
    price = report["quote"]["last"]
    rr = _tp2(recommendation)
    score = recommendation["score"]
    confirmed = "M15" in " ".join(recommendation.get("confirmation") or []) and recommendation["state"] in {
        "BUY_SCENARIO",
        "SELL_SCENARIO",
        "WAIT",
        "EVENT_CAUTION",
    }
    confirmed = confirmed and _scenario_confirmed(report, direction)
    lifecycle = _lifecycle(report, preferences, price, zone, score, rr, confirmed, prior, now)
    if lifecycle is None:
        return []
    if lifecycle not in ("invalidated", "expired") and RANK[lifecycle] <= last_rank:
        return []
    if not _enabled(preferences, lifecycle):
        return []
    if not _session_allowed(report, preferences):
        return []
    reason = recommendation["state_reason"]
    return [
        {
            "setup_id": setup_id,
            "lifecycle": lifecycle,
            "direction": direction,
            "reason": reason,
            "dedupe_key": f"{setup_id}:{lifecycle}",
            "score": score,
            "risk_reward": rr,
        }
    ]


def _lifecycle(report, preferences, price, zone, score, rr, confirmed, prior, now) -> str | None:
    recommendation = report["recommendation"]
    state = recommendation["state"]
    stop = recommendation["stop_reference"]
    direction = recommendation["direction"]
    if prior and _invalidated(direction, price, stop):
        return "invalidated"
    if prior and _expired(prior, now):
        return "expired"
    if state == "EVENT_CAUTION":
        return "news_caution"
    min_score = float(preferences.get("min_score", 80))
    min_rr = float(preferences.get("min_rr", 2))
    qualified = score >= min_score and rr is not None and rr >= min_rr and state in {"BUY_SCENARIO", "SELL_SCENARIO"}
    if qualified and confirmed and zone["low"] <= price <= zone["high"]:
        return "confirmation"
    if qualified and zone["low"] <= price <= zone["high"]:
        return "entry_zone_reached"
    if qualified:
        return "qualified_setup"
    if score >= 70 and state == "WAIT":
        return "setup_forming"
    return None


def _scenario_confirmed(report: dict, direction: str) -> bool:
    scenario = report["scenarios"][direction]
    return bool(scenario.get("confirmation"))


def _invalidated(direction: str, price: float, stop: float) -> bool:
    if direction == "bullish":
        return price < stop
    return price > stop


def _expired(prior: list[dict], now: datetime) -> bool:
    stamps = []
    for item in prior:
        raw = item.get("created_at")
        if isinstance(raw, str):
            stamps.append(datetime.fromisoformat(raw))
        elif raw is not None:
            stamps.append(raw)
    if not stamps:
        return False
    latest = max(ensure_utc(stamp) for stamp in stamps)
    return ensure_utc(now) - latest > timedelta(hours=36)


def _tp2(recommendation: dict) -> float | None:
    for target in recommendation.get("targets") or []:
        if target.get("name") == "TP2":
            return target.get("risk_reward")
    return None


def _enabled(preferences: dict, lifecycle: str) -> bool:
    flags = {
        "setup_forming": "alert_setup_forming",
        "qualified_setup": "alert_qualified",
        "entry_zone_reached": "alert_entry_zone",
        "confirmation": "alert_confirmation",
        "invalidated": "alert_invalidated",
        "expired": "alert_expired",
        "news_caution": "alert_news",
    }
    return bool(preferences.get(flags[lifecycle], True))


def _session_allowed(report: dict, preferences: dict) -> bool:
    wanted = preferences.get("session_filter") or "all"
    if wanted == "all":
        return True
    active = report["session"].get("active") or []
    if wanted == "overlap":
        return bool(report["session"].get("overlap"))
    return wanted in active
