from datetime import datetime, timedelta, timezone

import numpy as np

from core.data_quality.checks import assess
from core.features.indicators import rsi, sma
from core.market_data.mock import MockProvider
from core.market_data.types import Candle
from core.pipeline import _chart_read, _volume_read, analyze
from core.technical_analysis.trend import bias_from_indicators
from core.scenario_engine.generator import estimate_entry_match, risk_reward
from core.sessions.sessions import active_sessions
from ml.evaluation.metrics import chronological_split, walk_forward


def test_sma_matches_hand_calculation():
    values = sma([1, 2, 3, 4, 5], 3)
    assert np.isnan(values[0])
    assert values[2] == 2
    assert values[3] == 3
    assert values[4] == 4


def test_rsi_is_100_when_price_only_rises():
    values = rsi(list(range(1, 40)))
    assert values[-1] == 100


def _bars(closes, start):
    rows = []
    for index, close in enumerate(closes):
        stamp = start + timedelta(minutes=15 * index)
        rows.append(Candle(timestamp=stamp, open=close, high=close + 1, low=close - 1, close=close))
    return rows


def test_entry_match_time_follows_the_recent_pace():
    start = datetime(2026, 11, 24, 2, 0, tzinfo=timezone.utc)
    closes = [3680, 3676, 3672, 3668, 3664, 3660, 3656, 3652]
    zone = {"low": 3640.0, "high": 3644.0}
    now = start + timedelta(minutes=15 * 7)
    match = estimate_entry_match("bullish", 3652, zone, _bars(closes, start), now)
    assert match["status"] == "estimated"
    assert match["minutes"] == 30
    assert match["eta"] is not None


def test_entry_match_is_now_inside_the_zone_and_blank_when_price_moves_away():
    start = datetime(2026, 11, 24, 2, 0, tzinfo=timezone.utc)
    now = start + timedelta(minutes=45)
    bars = _bars([100, 101, 102, 103], start)
    inside = estimate_entry_match("bullish", 102, {"low": 101, "high": 103}, bars, now)
    away = estimate_entry_match("bullish", 110, {"low": 101, "high": 103}, bars, now)
    assert inside["status"] == "inside"
    assert away["status"] == "unavailable"


def test_chart_read_names_pattern_location_volume_and_confirmation():
    start = datetime(2026, 11, 24, 2, 0, tzinfo=timezone.utc)
    candles = []
    for index, close in enumerate([10, 12, 11, 13, 14, 13, 15]):
        candles.append(
            Candle(
                timestamp=start + timedelta(minutes=15 * index),
                open=close,
                high=close + 1,
                low=close - 1,
                close=close,
                volume=100 if index < 6 else 200,
            )
        )
    read = _chart_read(
        "neutral",
        {"structure_label": "mixed", "order_blocks": [], "fvgs": [{"label": "Bullish fair-value-gap candidate"}]},
        {"premium": {"zone": "discount", "position": 0.22}},
        candles,
        {},
    )
    assert read["pattern"].startswith("H1 trend is neutral, structure mixed")
    assert read["location"].startswith("H4 discount")
    assert "fair-value gap is close enough" in read["location"]
    assert "2.00x" in read["volume"]
    assert read["confirmation"].startswith("Off")
    assert _volume_read([]) == "No tick volume on the 15-minute candles."


def test_a_few_cents_through_ema50_does_not_erase_a_bearish_hour():
    bias = bias_from_indicators(3635.78, 3636.19, 3635.76, 3768.67, -0.2, "LH/LL")
    assert bias["bias"] == "bearish"
    still = bias_from_indicators(3639.98, 3636.30, 3635.82, 3767.36, 0.4, "LH/LL")
    assert still["bias"] == "bearish"
    mixed = bias_from_indicators(3639.98, 3636.30, 3635.82, 3767.36, 0.4, "mixed")
    assert mixed["bias"] == "neutral"


def test_a_published_sell_keeps_its_prices_for_thirty_minutes():
    from types import SimpleNamespace

    from apps.api.app.services.runner import _hold_plan

    now = datetime(2026, 11, 24, 5, 20, tzinfo=timezone.utc)
    saved = {
        "timestamp": "2026-11-24T05:14:30+00:00",
        "recommendation": {
            "state": "SELL_SCENARIO",
            "direction": "bearish",
            "entry_zone": {"low": 3635.41, "high": 3638.59},
            "entry_reference": 3637.0,
            "stop_reference": 3662.12,
            "stop_rationale": "M15 stop",
            "targets": [{"name": "TP2", "price": 3600.56, "risk_reward": 2.4, "available": True}],
            "risk_reward": [{"target": "TP2", "ratio": 2.4}],
            "trigger": "M15 close below the zone",
            "confirmation": ["An M15 close finished below the zone low."],
            "invalidation": ["stop"],
        },
        "scenarios": {
            "bearish": {
                "entry_basis": "h4_supply",
                "entry_zone": {"low": 3635.41, "high": 3638.59},
                "stop": 3662.12,
                "targets": [],
                "confirmation": True,
            }
        },
    }
    row = SimpleNamespace(created_at=datetime(2026, 11, 24, 5, 14, 30, tzinfo=timezone.utc), report=saved)

    class FakeQuery:
        def order_by(self, *_args):
            return self

        def limit(self, _count):
            return self

        def all(self):
            return [row]

    class FakeDb:
        def query(self, _model):
            return FakeQuery()

    report = {
        "data_status": "valid",
        "quote": {"last": 3634.0},
        "timeframes": {"M15": {"indicators": {"atr14": 10}}},
        "recommendation": {
            "state": "WAIT",
            "direction": "bearish",
            "score": 79,
            "entry_zone": {"low": 3635.45, "high": 3638.55},
            "stop_reference": 3662.05,
            "targets": [{"name": "TP2", "price": 3611.85, "risk_reward": 0.99, "available": True}],
        },
        "scenarios": {"bearish": {}},
    }
    _hold_plan(FakeDb(), report, [], now)
    assert report["recommendation"]["state"] == "SELL_SCENARIO"
    assert report["recommendation"]["targets"][0]["price"] == 3600.56
    assert report["scenarios"]["bearish"]["stop"] == 3662.12
    assert report["recommendation"]["held_until"] == "2026-11-24T05:44:30+00:00"
    later = dict(report)
    later["quote"] = {"last": 3636.2}
    later["recommendation"] = dict(report["recommendation"])
    later["recommendation"]["targets"] = [{"name": "TP2", "price": 3611.85, "risk_reward": 0.99, "available": True}]
    saved["timestamp"] = "2026-11-24T05:20:00+00:00"
    saved["recommendation"] = dict(report["recommendation"])
    row.created_at = datetime(2026, 11, 24, 5, 20, tzinfo=timezone.utc)
    _hold_plan(FakeDb(), later, [], now + timedelta(minutes=5))
    assert later["recommendation"]["held_until"] == "2026-11-24T05:44:30+00:00"
    assert later["recommendation"]["targets"][0]["price"] == 3600.56
    expired = dict(later)
    expired["recommendation"] = {
        "state": "WAIT",
        "direction": "bearish",
        "score": 79,
        "targets": [{"name": "TP2", "price": 3611.85, "risk_reward": 0.99, "available": True}],
    }
    _hold_plan(FakeDb(), expired, [], now + timedelta(minutes=40))
    assert expired["recommendation"]["state"] == "WAIT"
    assert expired["recommendation"]["targets"][0]["price"] == 3611.85


def test_risk_reward_uses_displayed_prices_and_spread():
    assert risk_reward("bullish", 100, 90, 120, None) == 2.0
    assert risk_reward("bearish", 100, 110, 80, None) == 2.0
    with_cost = risk_reward("bullish", 100, 90, 120, 0.5)
    assert with_cost == round((20 - 0.5) / (10 + 0.5), 2)


def test_london_and_new_york_follow_daylight_saving():
    winter = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
    _, winter_active = active_sessions(winter)
    _, summer_active = active_sessions(summer)
    assert winter_active == ["london"]
    assert "london" in summer_active and "new_york" in summer_active


def test_conflicting_candles_are_incomplete():
    now = datetime(2026, 11, 18, 15, 0, tzinfo=timezone.utc)
    first = Candle(timestamp=now, open=1, high=2, low=0.5, close=1.5)
    second = Candle(timestamp=now, open=1, high=3, low=0.4, close=2.2)
    result = assess([first, second], "M15", now)
    assert result["status"] == "incomplete"


def test_open_market_report_is_explainable_and_xauusd_only():
    now = datetime(2026, 11, 18, 15, 0, tzinfo=timezone.utc)
    payload = MockProvider().fetch(now)
    report = analyze(
        {
            "now": now,
            "quote": payload.quote,
            "candles": payload.candles,
            "sources": payload.sources,
            "warnings": payload.warnings,
            "events": [],
            "calendar_status": "unavailable",
            "display_timezone": "Asia/Phnom_Penh",
        }
    )
    recommendation = report["recommendation"]
    assert report["instrument"] == "XAUUSD"
    assert report["data_status"] == "valid"
    assert recommendation["score"] == sum(item["score"] for item in recommendation["components"])
    assert recommendation["state"] in {"BUY_SCENARIO", "SELL_SCENARIO", "WAIT", "NO_CLEAR_SETUP", "EVENT_CAUTION"}
    assert "not a win probability" in recommendation["disclaimer"]
    assert report["summary"]
    assert report["alternative"]["direction"] in {"bullish", "bearish", "neutral"}
    for target in recommendation["targets"]:
        if target["available"]:
            assert target["risk_reward"] == risk_reward(
                recommendation["direction"],
                recommendation["entry_reference"],
                recommendation["stop_reference"],
                target["price"],
                report["quote"]["spread"],
            )


def test_a_two_hour_broker_clock_is_brought_back_to_the_machine():
    from core.market_data.mt5_feed import clock_offset

    machine = datetime(2026, 11, 26, 4, 56, tzinfo=timezone.utc)
    server = machine + timedelta(hours=2)
    assert clock_offset(server, machine, timedelta(0)) == timedelta(hours=2)
    assert clock_offset(server, machine, timedelta(hours=3)) == timedelta(hours=3)
    assert clock_offset(machine + timedelta(seconds=20), machine, timedelta(0)) == timedelta(0)


def test_ticks_become_one_second_bars():
    from datetime import timedelta

    from core.market_data.mt5_feed import _second_bars

    raw = [
        {"time": 100, "bid": 10},
        {"time": 100, "bid": 12},
        {"time": 100, "bid": 11},
        {"time": 101, "bid": 9},
    ]
    bars = _second_bars(raw, timedelta(0))
    assert bars[0] == {"time": 100, "open": 10, "high": 12, "low": 10, "close": 11}
    assert bars[1]["close"] == 9


def test_daily_or_four_hour_opposition_blocks_a_qualified_trade():
    from core.scoring.score import decide_state, higher_timeframe, timeframe_conflict

    blocked, reason = timeframe_conflict("bearish", "bearish", "bullish")
    assert blocked
    assert "H4 is bullish" in reason
    state, text = decide_state(
        data_status="valid",
        conflict=True,
        conflict_reason=reason,
        direction="bearish",
        score=85,
        event_soon=False,
        zone_status="inside",
        distance_atr=0.2,
        confirmed=True,
        rr_tp2=2.0,
    )
    assert state == "WAIT"
    assert "opposes the bearish 1-hour trade" in text
    clear, _ = timeframe_conflict("bearish", "bearish", "neutral")
    assert not clear
    agreed, _ = timeframe_conflict("bullish", "bullish", "bullish")
    assert not agreed
    assert timeframe_conflict("neutral", "bullish", "bearish") == (False, "")
    assert higher_timeframe("bullish", "bullish", "bullish")["score"] == 20
    assert higher_timeframe("bullish", "bullish", "neutral")["score"] == 14
    assert higher_timeframe("bearish", "bearish", "bullish")["score"] == 6
    inside, inside_text = decide_state(
        data_status="valid",
        conflict=False,
        direction="bullish",
        score=85,
        event_soon=False,
        zone_status="inside",
        distance_atr=0.0,
        confirmed=False,
        rr_tp2=2.0,
    )
    assert inside == "WAIT"
    assert "closes back out" in inside_text
    thin, thin_text = decide_state(
        data_status="valid",
        conflict=False,
        direction="bullish",
        score=85,
        event_soon=False,
        zone_status="approaching",
        distance_atr=0.4,
        confirmed=True,
        rr_tp2=1.33,
    )
    assert thin == "WAIT"
    assert "under 1:2" in thin_text
    open_trade, open_text = decide_state(
        data_status="valid",
        conflict=False,
        direction="bullish",
        score=85,
        event_soon=False,
        zone_status="approaching",
        distance_atr=0.2,
        confirmed=True,
        rr_tp2=2.0,
    )
    assert open_trade == "BUY_SCENARIO"
    assert "M15 confirmation" in open_text


def test_h4_demand_is_preferred_and_a_fifteen_minute_cluster_only_refines_it():
    from core.scenario_engine.generator import build_scenario

    h4 = {
        "order_blocks": [{"type": "bullish_order_block", "price_low": 90, "price_high": 96}],
        "fvgs": [{"type": "bullish_fvg", "price_low": 97, "price_high": 98}],
        "premium": {"zone": "premium", "position": 0.8, "range_low": 80, "range_high": 120},
    }
    scenario = build_scenario(
        direction="bullish",
        last_price=100,
        atr=4,
        zones=[{"price": 94, "price_low": 93, "price_high": 95}],
        opposite_zones=[{"price": 110, "label": "M15 high"}],
        swings=[{"kind": "low", "price": 88}],
        ema50=None,
        candles=[],
        spread=None,
        location="premium",
        h4=h4,
    )
    assert scenario["entry_basis"] == "h4_demand"
    assert scenario["entry_refined"] is True
    assert scenario["h4_zone"] == {"low": 90.0, "high": 96.0}
    assert scenario["refined_edge"] == 95.0
    assert scenario["entry_zone"]["low"] == 90.0
    assert scenario["entry_zone"]["high"] == 95.0

    untouched = build_scenario(
        direction="bullish",
        last_price=100,
        atr=4,
        zones=[{"price": 99, "price_low": 98, "price_high": 100}],
        opposite_zones=[],
        swings=[{"kind": "low", "price": 88}],
        ema50=None,
        candles=[],
        spread=None,
        location="premium",
        h4=h4,
    )
    assert untouched["entry_basis"] == "h4_demand"
    assert untouched["entry_refined"] is False
    assert untouched["h4_zone"] == {"low": 90.0, "high": 96.0}
    assert untouched["refined_edge"] is None
    assert untouched["entry_zone"] == {"low": 90.0, "high": 96.0}


def test_a_fifteen_minute_cluster_alone_is_not_an_entry():
    from core.scenario_engine.generator import build_scenario

    h4 = {
        "order_blocks": [],
        "fvgs": [],
        "premium": {"zone": "premium", "position": 0.7, "range_low": 80, "range_high": 120},
    }
    scenario = build_scenario(
        direction="bullish",
        last_price=105,
        atr=10,
        zones=[
            {"price": 104, "price_low": 103, "price_high": 105},
            {"price": 90, "price_low": 88, "price_high": 92},
        ],
        opposite_zones=[],
        swings=[{"kind": "low", "price": 90}],
        ema50=100,
        candles=[],
        spread=None,
        location="premium",
        h4=h4,
    )
    assert scenario["entry_zone"] is None
    assert scenario["entry_basis"] is None


def test_m15_stop_stays_by_the_nearest_swing():
    from core.scenario_engine.generator import build_scenario

    scenario = build_scenario(
        direction="bearish",
        last_price=100,
        atr=2,
        zones=[{"price": 102, "price_low": 101, "price_high": 103, "label": "M15 high"}],
        opposite_zones=[{"price": 96, "label": "M15 low"}],
        swings=[{"kind": "high", "price": 104}, {"kind": "high", "price": 180}],
        ema50=None,
        candles=[],
        spread=0.1,
        location="premium",
        h4={"order_blocks": [{"type": "bearish_order_block", "price_low": 101, "price_high": 103}], "fvgs": []},
    )
    assert scenario["stop"] < 110
    assert all(target["price"] is None or target["price"] > 90 for target in scenario["targets"])


def _minute(index, open_, high, low, close):
    return Candle(
        timestamp=datetime(2026, 12, 8, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=index),
        open=open_,
        high=high,
        low=low,
        close=close,
    )


def test_short_trade_uses_the_nearby_m15_zone_and_waits_for_an_m5_reclaim():
    from core.scenario_engine.short_trade import build_short_trade

    m15 = [
        _minute(0, 100, 101, 99, 100),
        _minute(15, 100, 108, 100, 107),
        _minute(30, 107, 112, 106, 111),
        _minute(45, 130, 132, 129, 131),
        _minute(60, 131, 134, 130, 133),
        _minute(75, 133, 136, 132, 135),
    ]
    inside = [
        _minute(80, 134, 135, 120, 128),
    ]
    waiting = build_short_trade(135, 8, m15, inside)
    assert waiting["zone"] is not None
    assert 135 - waiting["zone"]["high"] <= 16
    assert waiting["reclaim"] is False
    assert waiting["signal"] == "WAIT"
    assert waiting["stop"] is None

    reclaimed = [
        _minute(80, 134, 136, 120, 136),
    ]
    done = build_short_trade(136, 8, m15, reclaimed)
    assert done["reclaim"] is True
    assert done["reward_ratio"] == done["targets"][1]["risk_reward"] if done["signal"] != "WAIT" else done["reward_ratio"]
    if done["reward_ratio"] is not None and done["reward_ratio"] < 2:
        assert done["signal"] == "WAIT"
        assert "under 1:2" in done["hide_reason"]
        assert done["stop"] is None
        assert done["targets"] == []


def test_chronological_split_does_not_shuffle():
    splits = chronological_split(100)
    assert splits["train"][0] == 0
    assert splits["train"][1] <= splits["validation"][0]
    assert splits["validation"][1] <= splits["test"][0]
    assert splits["test"][1] == 100
    folds = walk_forward(100, 40, 10)
    assert folds
    assert folds[0][1].start == folds[0][0].stop
