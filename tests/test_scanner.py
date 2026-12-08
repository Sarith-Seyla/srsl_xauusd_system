from datetime import datetime, timezone

from core.notifications.scanner import scan

NOW = datetime(2026, 11, 23, 14, 0, tzinfo=timezone.utc)


def _report(price, zone_status, confirmed, state="WAIT", score=92):
    return {
        "data_status": "valid",
        "timestamp": NOW.isoformat(),
        "quote": {"last": price, "provider": "MetaTrader 5", "symbol": "XAUUSD", "timestamp": NOW.isoformat()},
        "session": {"label": "London", "active": ["London"], "overlap": False},
        "recommendation": {
            "direction": "bullish",
            "state": state,
            "state_reason": "waiting",
            "score": score,
            "entry_zone": {"low": 3610.92, "high": 3614.44},
            "entry_reference": 3612.68,
            "stop_reference": 3602.45,
            "zone_status": zone_status,
            "confirmation": ["M15 close back above the zone"] if confirmed else [],
            "targets": [{"name": "TP2", "risk_reward": 1.71}],
            "stop_rationale": "M15 stop",
        },
        "scenarios": {"bullish": {"confirmation": confirmed}},
    }


def test_high_score_warns_before_price_reaches_the_zone():
    drafts = scan(_report(3618.0, "approaching", False), {"min_score": 80}, [], NOW)
    assert drafts[0]["lifecycle"] == "before_entry"
    assert "has not reached" in drafts[0]["reason"]


def test_a_move_that_already_left_the_zone_is_not_an_early_alert():
    drafts = scan(_report(3673.05, "extended", True, state="BUY_SCENARIO"), {"min_score": 80}, [], NOW)
    assert drafts == []
