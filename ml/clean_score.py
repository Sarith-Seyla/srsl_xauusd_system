"""Score-only reader for the saved GC=F five-session model.

Loads artifacts/model.joblib, builds the seven causal features, scales the
latest daily row, and returns predict(). A score of 1 means the model expects
the GC=F close five sessions ahead to be higher. This module does not fit the
model, place orders, or change the rules scenario.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

FEATURE_NAMES = [
    "ret_1",
    "ret_5",
    "ret_20",
    "rsi_14",
    "dist_sma_20",
    "dist_sma_50",
    "vol_20",
]
DEFAULT_MODEL_PATH = Path("D:/XAUUSD Model/xauusd-clean/artifacts/model.joblib")
TICKER = "GC=F"
HORIZON = 5
HOLDOUT_NOTE = (
    "Holdout 22 Sep 2021–10 Dec 2026 was +22% after 2 bps versus buy-and-hold +108%. "
    "This score does not refit that window, does not change the scenario, and does not place orders."
)
_CACHE: dict = {"key": None, "at": None, "score": None}
_BUNDLE: dict = {"key": None, "bundle": None}


def latest_clean_score(model_path: str | Path | None = None, closes: pd.Series | None = None, *, force: bool = False) -> dict:
    """Score the latest GC=F session. Pass closes to skip the download."""
    path = Path(model_path or DEFAULT_MODEL_PATH)
    supplied = closes is not None
    if not supplied and not force:
        cached = _cached(path)
        if cached is not None:
            return cached
    try:
        bundle = _load_bundle(path)
        source = "caller"
        forming = None
        if not supplied:
            closes, source, forming = _closes_for_score(path)
        score = _score_closes(closes, bundle, source=source, model_path=path, forming_note=forming)
    except Exception as exc:
        logger.warning("clean model score unavailable: %s", exc)
        score = _unavailable(str(exc), path)
    if not supplied:
        _CACHE.update(key=_cache_key(path), at=datetime.now(timezone.utc), score=score)
    return score


def feature_frame(close: pd.Series) -> pd.DataFrame:
    """Features known at this close. Matches the clean project's formulas, without the future label."""
    close = _as_close(close)
    frame = pd.DataFrame(index=close.index)
    frame["close"] = close
    frame["ret_1"] = close.pct_change(1)
    frame["ret_5"] = close.pct_change(5)
    frame["ret_20"] = close.pct_change(20)
    frame["rsi_14"] = _rsi(close, 14)
    sma_20 = close.rolling(20, min_periods=20).mean()
    sma_50 = close.rolling(50, min_periods=50).mean()
    frame["dist_sma_20"] = close / sma_20 - 1.0
    frame["dist_sma_50"] = close / sma_50 - 1.0
    frame["vol_20"] = close.pct_change().rolling(20, min_periods=20).std()
    return frame.dropna(subset=FEATURE_NAMES).copy()


def _score_closes(closes: pd.Series, bundle: dict, *, source: str, model_path: Path, forming_note: str | None = None) -> dict:
    names = [str(name) for name in bundle["feature_names"]]
    if names != FEATURE_NAMES:
        raise RuntimeError(f"model feature_names are {names}")
    model = bundle["model"]
    scaler = bundle["scaler"]
    frame = feature_frame(closes)
    if frame.empty:
        raise RuntimeError("Need at least 50 daily GC=F closes before the seven features are defined.")
    raw = frame.iloc[[-1]][names]
    scaled = pd.DataFrame(scaler.transform(raw), columns=names)
    prediction = int(model.predict(scaled)[0])
    if prediction not in (0, 1):
        raise RuntimeError(f"model predict returned {prediction}")
    higher = prediction == 1
    session = pd.Timestamp(frame.index[-1])
    bar_time = session.tz_localize("UTC") if session.tzinfo is None else session.tz_convert("UTC")
    return {
        "id": "gc-f-five-session",
        "available": True,
        "score": prediction,
        "expects_higher": higher,
        "label": (
            "Expects the GC=F close five sessions ahead to be higher."
            if higher
            else "Does not expect the GC=F close five sessions ahead to be higher."
        ),
        "probability_up": _probability_up(model, scaled),
        "session": session.date().isoformat(),
        "bar_time": bar_time.isoformat(),
        "close": round(float(frame["close"].iloc[-1]), 2),
        "symbol": TICKER,
        "horizon_sessions": int(bundle.get("horizon") or HORIZON),
        "source": source,
        "forming_note": forming_note,
        "model_path": str(model_path),
        "features": {name: round(float(raw.iloc[0][name]), 6) for name in names},
        "affects_scenario": False,
        "places_orders": False,
        "note": HOLDOUT_NOTE,
    }


def _probability_up(model, scaled: pd.DataFrame) -> float | None:
    if not hasattr(model, "predict_proba"):
        return None
    classes = [int(label) for label in getattr(model, "classes_", [0, 1])]
    if 1 not in classes:
        return None
    probability = model.predict_proba(scaled)[0]
    return round(float(probability[classes.index(1)]), 4)


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder RSI from the clean project. Uses only closes up to the current row."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    values = 100.0 - (100.0 / (1.0 + rs))
    values = values.mask((avg_loss == 0.0) & (avg_gain > 0.0), 100.0)
    values = values.mask((avg_loss == 0.0) & (avg_gain == 0.0), 50.0)
    return values


def _closes_for_score(model_path: Path) -> tuple[pd.Series, str, str | None]:
    try:
        series, forming = _fetch_gc_closes()
        return series, "Yahoo Finance GC=F daily", forming
    except Exception as exc:
        logger.warning("GC=F download failed (%s); reading the saved daily file", exc)
        series = _saved_closes(model_path)
        return series, f"saved daily file after live download failed ({exc})", None


def _fetch_gc_closes() -> tuple[pd.Series, str | None]:
    import httpx

    from core.market_data.yahoo import CHART_URL, parse_yahoo_chart

    with httpx.Client(timeout=20, headers={"User-Agent": "xauusd-ai-analyst/1.0"}) as client:
        response = client.get(CHART_URL.format(symbol=TICKER), params={"interval": "1d", "range": "5y"})
        response.raise_for_status()
        payload = response.json()
    _quote, candles = parse_yahoo_chart(payload, TICKER)
    if len(candles) < 50:
        raise RuntimeError(f"Yahoo Finance returned {len(candles)} GC=F daily bars.")
    index = pd.DatetimeIndex([pd.Timestamp(candle.timestamp) for candle in candles])
    if index.tz is None:
        index = index.tz_localize("UTC")
    index = index.tz_convert("UTC").tz_localize(None)
    series = pd.Series([candle.close for candle in candles], index=index, dtype=float)
    return _drop_forming_bar(_as_close(series))


def _drop_forming_bar(series: pd.Series) -> tuple[pd.Series, str | None]:
    """Leave out a daily bar that is still printing. Finished bars share a clock time."""
    if len(series) < 5:
        return series, None
    last = pd.Timestamp(series.index[-1])
    previous = pd.Timestamp(series.index[-2])
    if (last.hour, last.minute) == (previous.hour, previous.minute):
        return series, None
    note = (
        f"The {last.date().isoformat()} bar is still forming at {float(series.iloc[-1]):.2f} "
        f"and is not scored. The score uses the finished {previous.date().isoformat()} close."
    )
    return series.iloc[:-1], note


def _saved_closes(model_path: Path) -> pd.Series:
    path = model_path.resolve().parent.parent / "data" / "gc_f_daily.csv"
    if not path.exists():
        raise RuntimeError(f"saved GC=F file is missing at {path}")
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    if "Close" not in frame.columns:
        raise RuntimeError(f"{path} has no Close column")
    series = frame["Close"]
    series.index = pd.DatetimeIndex(pd.to_datetime(series.index, utc=True)).tz_convert(None)
    return _as_close(series)


def _as_close(close: pd.Series) -> pd.Series:
    series = pd.Series(close, dtype=float).copy()
    if not isinstance(series.index, pd.DatetimeIndex):
        series.index = pd.DatetimeIndex(pd.to_datetime(series.index, utc=True)).tz_convert(None)
    elif series.index.tz is not None:
        series.index = series.index.tz_convert("UTC").tz_localize(None)
    series = series.sort_index()
    series = series[~series.index.duplicated(keep="last")]
    series = series.dropna()
    series = series[series > 0]
    return series


def _load_bundle(path: Path) -> dict:
    resolved = path.expanduser()
    if not resolved.exists():
        raise RuntimeError(f"model file not found: {resolved}")
    key = (str(resolved.resolve()), resolved.stat().st_mtime)
    if _BUNDLE.get("key") == key and _BUNDLE.get("bundle") is not None:
        return _BUNDLE["bundle"]
    try:
        import joblib
    except ImportError as exc:
        raise RuntimeError("Install scikit-learn and xgboost to load the saved model.") from exc
    try:
        bundle = joblib.load(resolved)
    except ModuleNotFoundError as exc:
        raise RuntimeError("Install scikit-learn and xgboost to load the saved model.") from exc
    if not isinstance(bundle, dict) or not {"model", "scaler", "feature_names"} <= set(bundle):
        raise RuntimeError("model.joblib must contain model, scaler, and feature_names.")
    _BUNDLE.update(key=key, bundle=bundle)
    return bundle


def _cached(path: Path) -> dict | None:
    cached = _CACHE.get("score")
    stamp = _CACHE.get("at")
    if cached is None or stamp is None or _CACHE.get("key") != _cache_key(path):
        return None
    if datetime.now(timezone.utc) - stamp > timedelta(minutes=10):
        return None
    return cached


def _cache_key(path: Path) -> str:
    return str(path)


def _unavailable(reason: str, path: Path) -> dict:
    return {
        "id": "gc-f-five-session",
        "available": False,
        "score": None,
        "expects_higher": None,
        "label": "GC=F model score is unavailable.",
        "probability_up": None,
        "session": None,
        "bar_time": None,
        "close": None,
        "symbol": TICKER,
        "horizon_sessions": HORIZON,
        "source": None,
        "forming_note": None,
        "model_path": str(path),
        "features": None,
        "affects_scenario": False,
        "places_orders": False,
        "note": reason,
    }


def main() -> None:
    score = latest_clean_score(force=True)
    if not score["available"]:
        print(f"GC=F 5-session score unavailable. {score['note']}")
        return
    direction = "higher" if score["expects_higher"] else "not higher"
    print(
        f"GC=F 5-session score {score['score']} ({direction}) "
        f"session {score['session']} close {score['close']} source {score['source']}"
    )
    if score.get("forming_note"):
        print(score["forming_note"])
    print(score["label"])
    print(score["note"])


if __name__ == "__main__":
    main()
