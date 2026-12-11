from pathlib import Path

import numpy as np
import pandas as pd

from ml.clean_score import FEATURE_NAMES, _drop_open_bar, _score_closes, feature_frame, latest_clean_score

CLEAN_ROOT = Path(r"D:\XAUUSD Model\xauusd-clean")
MODEL_PATH = CLEAN_ROOT / "artifacts" / "model.joblib"


def _closes(rows: int = 120) -> pd.Series:
    rng = np.random.default_rng(7)
    values = 1800 + np.cumsum(rng.normal(0, 2, rows))
    return pd.Series(values, index=pd.bdate_range("2020-01-01", periods=rows))


def test_features_match_the_clean_project():
    import sys

    sys.path.insert(0, str(CLEAN_ROOT))
    from xauusd_clean.features import build_frame

    close = _closes()
    theirs = build_frame(pd.DataFrame({"Close": close}))
    ours = feature_frame(close)
    pd.testing.assert_index_equal(ours.index[:-5], theirs.index)
    for name in FEATURE_NAMES:
        np.testing.assert_allclose(ours.loc[theirs.index, name], theirs[name], rtol=0, atol=1e-12)


def test_score_scales_the_row_before_predict():
    class Scaler:
        def transform(self, row):
            self.raw = np.asarray(row, dtype=float).copy()
            return np.full(row.shape, 0.25)

        def fit(self, *_args, **_kwargs):
            raise AssertionError("scaler must not be fit")

    class Model:
        classes_ = np.array([0, 1])

        def predict(self, row):
            self.seen = np.asarray(row, dtype=float).copy()
            return np.array([1])

        def predict_proba(self, row):
            return np.array([[0.2, 0.8]])

        def fit(self, *_args, **_kwargs):
            raise AssertionError("model must not be fit")

    scaler = Scaler()
    model = Model()
    score = _score_closes(
        _closes(),
        {"model": model, "scaler": scaler, "feature_names": FEATURE_NAMES},
        source="test",
        model_path=MODEL_PATH,
    )
    assert score["score"] == 1
    assert score["expects_higher"] is True
    assert score["places_orders"] is False
    assert score["affects_scenario"] is False
    assert score["probability_up"] == 0.8
    assert not np.allclose(scaler.raw, 0.25)
    np.testing.assert_allclose(model.seen, np.full_like(model.seen, 0.25))
    assert "five sessions ahead to be higher" in score["label"]
    assert "Score only, no orders" in score["label"]
    assert score["trained_on"] == "GC=F"
    assert score["card_line"] == "Trained on GC=F. Analysis, not a promise of profit."


def test_zero_means_not_higher():
    class Scaler:
        def transform(self, row):
            return np.zeros(row.shape)

    class Model:
        def predict(self, _row):
            return np.array([0])

    score = _score_closes(
        _closes(),
        {"model": Model(), "scaler": Scaler(), "feature_names": list(FEATURE_NAMES)},
        source="test",
        model_path=MODEL_PATH,
    )
    assert score["score"] == 0
    assert score["expects_higher"] is False
    assert score["label"].startswith("Does not expect")


def test_open_daily_bar_is_left_out_even_when_the_clock_matches():
    now = pd.Timestamp("2026-12-11 04:16", tz="UTC")
    index = pd.date_range("2026-09-01", periods=80, freq="D")
    index = index[:-1].append(pd.DatetimeIndex(["2026-12-11"]))
    series = pd.Series(np.linspace(2300, 2700, len(index)), index=index)
    finished, note = _drop_open_bar(series, now=now)
    assert len(finished) == len(series) - 1
    assert "still open" in note
    assert pd.Timestamp(finished.index[-1]) == index[-2]


def test_missing_model_does_not_raise(tmp_path):
    score = latest_clean_score(tmp_path / "missing.joblib", closes=_closes())
    assert score["available"] is False
    assert score["places_orders"] is False
    assert score["score"] is None


def test_saved_model_scores_without_rewriting_the_file():
    assert MODEL_PATH.exists()
    before = MODEL_PATH.stat().st_mtime
    saved = pd.read_csv(CLEAN_ROOT / "data" / "gc_f_daily.csv", index_col=0, parse_dates=True)
    score = latest_clean_score(MODEL_PATH, closes=saved["Close"])
    assert MODEL_PATH.stat().st_mtime == before
    assert score["available"] is True
    assert score["score"] in (0, 1)
    assert score["expects_higher"] is (score["score"] == 1)
    assert score["symbol"] == "XAUUSD"
    assert score["trained_on"] == "GC=F"
    assert "Score only, no orders" in score["label"]
    assert score["places_orders"] is False
    assert score["affects_scenario"] is False
    assert list(score["features"]) == FEATURE_NAMES
