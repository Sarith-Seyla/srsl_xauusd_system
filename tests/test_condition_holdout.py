import numpy as np
import pandas as pd

from ml.condition_holdout import (
    FEATURE_NAMES,
    band_name,
    buy_hold,
    compound_return,
    desk_table,
    five_session_rows,
    max_drawdown,
    predicts_well,
)
from ml.ensemble import MIN_ACCURACY


def test_drawdown_and_buy_hold_use_time_order():
    step = np.array([0.10, -0.05, 0.0])
    assert compound_return(step) == (1.1 * 0.95) - 1
    assert max_drawdown(step) < 0
    ret, dd = buy_hold(np.array([100.0, 110.0, 90.0]))
    assert abs(ret - (-0.10)) < 1e-12
    assert dd < 0


def test_bands_are_the_existing_score_labels():
    assert band_name(90) == "90-100"
    assert band_name(80) == "80-89"
    assert band_name(70) == "70-79"
    assert band_name(60) == "60-69"
    assert band_name(59) == "0-59"


def test_holdout_starts_at_the_saved_test_date():
    class Model:
        def predict(self, rows):
            return np.zeros(len(rows), dtype=int)

    class Scaler:
        def transform(self, rows):
            return np.asarray(rows, dtype=float)

    index = pd.date_range("2020-01-01", periods=800, freq="B")
    closes = pd.Series(np.linspace(1500, 1900, len(index)), index=index)
    bundle = {
        "model": Model(),
        "scaler": Scaler(),
        "feature_names": FEATURE_NAMES,
        "test_start": "2021-09-22",
        "train_end": "2021-09-21",
    }
    rows = five_session_rows(closes, bundle)
    assert rows
    assert all(closes.index[row["i"]] >= pd.Timestamp("2021-09-22") for row in rows)
    assert all(row["score"] == 0 for row in rows)


def test_wait_earns_nothing_and_the_bar_is_not_searched():
    records = [
        {"direction": "bullish", "state": "WAIT", "score": 75},
        {"direction": "bearish", "state": "SELL_SCENARIO", "score": 82},
    ]
    nxt = np.array([0.01, -0.02])
    closes = np.array([100.0, 101.0, 98.98])
    rows = desk_table(records, nxt, closes)
    wait = next(row for row in rows if row["condition"] == "WAIT")
    assert wait["return"] == 0.0
    assert wait["hit_rate"] is None
    assert predicts_well(0.50, 100, 0.10, 0.05) is False
    assert MIN_ACCURACY == 0.55
