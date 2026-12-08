from datetime import datetime, timedelta, timezone

from core.market_data.types import Candle
from ml.dataset import supervised_matrix
from ml.ensemble import _balanced_accuracy, _baseline, _fit_model, _status, _vote


def _candles(count: int = 700) -> list[Candle]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    price = 3000.0
    rows = []
    for index in range(count):
        price += 1.2 if index % 17 < 9 else -1.0
        rows.append(
            Candle(
                timestamp=start + timedelta(hours=index),
                open=price - 0.5,
                high=price + 1,
                low=price - 1,
                close=price,
            )
        )
    return rows


def test_labels_use_a_later_close():
    dataset = supervised_matrix(_candles())
    assert dataset is not None
    assert len(dataset["features"]) == len(dataset["labels"])
    assert dataset["live"].shape == dataset["features"].shape[1:]
    assert dataset["horizon_bars"] == 4


def test_logistic_model_reports_a_chronological_score():
    dataset = supervised_matrix(_candles())
    labels = dataset["labels"]
    train = slice(0, int(len(labels) * 0.7))
    baseline = _baseline(labels[train], labels[train.stop :])
    row = _fit_model("logistic-regression", dataset["features"], labels, dataset["live"], train, slice(train.stop, len(labels)), baseline)
    assert row["status"] in {"voting", "marginal", "trained_below_baseline"}
    assert 0 <= row["balanced_accuracy"] <= 1
    assert _balanced_accuracy([0, 1, 1], [0, 1, 0]) == 0.75


def test_a_small_edge_cannot_publish_a_plan():
    assert _status(0.52, 0.50, "bullish") == "marginal"
    assert _status(0.58, 0.50, "neutral") == "marginal"
    assert _status(0.58, 0.50, "bullish") == "voting"
    weak = [
        {"direction": "bullish", "weight": 0.02, "status": "voting"},
        {"direction": "bullish", "weight": 0.02, "status": "voting"},
    ]
    assert _vote(weak)["strong"] is False
    strong = [{"direction": "bullish", "weight": 0.08, "status": "voting"} for _ in range(4)]
    assert _vote(strong)["strong"] is True
