from datetime import datetime, timezone

import numpy as np

from core.data_quality.checks import assess
from core.features.indicators import rsi, sma
from core.market_data.mock import MockProvider
from core.market_data.types import Candle
from core.pipeline import analyze
from core.scenario_engine.generator import risk_reward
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


def test_chronological_split_does_not_shuffle():
    splits = chronological_split(100)
    assert splits["train"][0] == 0
    assert splits["train"][1] <= splits["validation"][0]
    assert splits["validation"][1] <= splits["test"][0]
    assert splits["test"][1] == 100
    folds = walk_forward(100, 40, 10)
    assert folds
    assert folds[0][1].start == folds[0][0].stop
