from datetime import datetime, timedelta, timezone

from core.tracking.outcomes import track_record

START = datetime(2026, 11, 24, 5, 0, tzinfo=timezone.utc)


def _report(state="SELL_SCENARIO"):
    return {
        "timestamp": START.isoformat(),
        "recommendation": {
            "state": state,
            "direction": "bearish",
            "score": 79,
            "entry_zone": {"low": 3635.4, "high": 3638.6},
            "stop_reference": 3662.0,
            "targets": [
                {"name": "TP1", "price": 3612.0, "available": True},
                {"name": "TP2", "price": 3600.0, "available": True},
            ],
        },
    }


def _bar(minutes, high, low):
    return {
        "timestamp": (START + timedelta(minutes=minutes)).isoformat(),
        "open": 3636,
        "high": high,
        "low": low,
        "close": (high + low) / 2,
    }


def test_target_before_the_stop_counts_as_a_win():
    first = _bar(10, 3634, 3610)
    record = track_record([_report()], [_bar(5, 3640, 3630), first, _bar(15, 3605, 3590)])
    signal = record["signals"][0]
    assert record["win_rate"] == 100.0
    assert signal["result"] == "tp1"
    assert signal["valid"] is True
    assert signal["tp_hit"] is True
    assert signal["sl_hit"] is False
    assert signal["targets"][0]["hit"] is True
    assert signal["targets"][1]["hit"] is True
    assert signal["closed_at"] == signal["targets"][0]["time"]
    assert record["closed"] == 1
    assert record["per_day"][0]["count"] == 1


def test_stop_before_the_target_counts_as_a_loss_and_a_repeat_is_one_signal():
    later = _report()
    later["timestamp"] = (START + timedelta(hours=1)).isoformat()
    later["recommendation"]["entry_zone"] = {"low": 3636.2, "high": 3639.0}
    record = track_record([_report(), later], [_bar(5, 3663, 3634)])
    assert record["win_rate"] == 0.0
    assert record["losses"] == 1
    assert len(record["signals"]) == 1
    assert record["signals"][0]["result"] == "stop"


def test_a_target_beyond_an_unfilled_zone_is_not_a_win():
    record = track_record([_report()], [_bar(5, 3700, 3660)])
    assert record["win_rate"] is None
    assert record["signals"][0]["result"] == "missed"
    assert record["invalid"] == 1
    assert record["signals"][0]["tp_hit"] is False


def test_a_target_inside_the_entry_zone_does_not_close_the_sell():
    report = _report()
    report["recommendation"]["entry_zone"] = {"low": 3568.84, "high": 3614.76}
    report["recommendation"]["stop_reference"] = 3622.96
    report["recommendation"]["targets"] = [
        {"name": "TP1", "price": 3574.69, "available": True},
        {"name": "TP2", "price": 3551.17, "available": True},
    ]
    wick = _bar(10, 3578.95, 3574.69)
    record = track_record([report], [_bar(5, 3605, 3594), wick])
    signal = record["signals"][0]
    assert signal["valid"] is True
    assert signal["result"] == "open"
    assert signal["targets"][0]["hit"] is False
    assert signal["closed_at"] is None


def test_a_bar_that_touches_both_is_left_out_of_the_rate():
    record = track_record([_report()], [_bar(5, 3663, 3610)])
    assert record["win_rate"] is None
    assert record["same_bar"] == 1
    assert record["signals"][0]["result"] == "same_bar"
