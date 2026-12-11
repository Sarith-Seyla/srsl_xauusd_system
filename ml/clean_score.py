"""Score-only reader for the saved five-session model.

The saved file was trained on GC=F. This module does not refit it. It builds the
seven features from the desk's own daily bars, scales that row, and returns
predict(). A score of 1 means the model expects that series' close five
sessions ahead to be higher. It does not place orders or change the scenario.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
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
TRAINED_ON = "GC=F"
HORIZON = 5
CARD_LINE = "Trained on GC=F. Analysis, not a promise of profit."
HOLDOUT_NOTE = (
    "Holdout 22 Sep 2021–10 Dec 2026 was +22% after 2 bps versus buy-and-hold +108%. "
    "This score does not refit that window. It is analysis, not a promise of profit, and it does not place orders."
)
_BUNDLE: dict = {"key": None, "bundle": None}


def latest_clean_score(
    model_path: str | Path | None = None,
    closes: pd.Series | None = None,
    *,
    symbol: str = "XAUUSD",
    source: str = "desk daily bars",
    display_timezone: str = "Asia/Phnom_Penh",
) -> dict:
    """Score the latest finished daily bar. Pass the desk's closes; nothing is downloaded here."""
    path = Path(model_path or DEFAULT_MODEL_PATH)
    try:
        if closes is None or len(closes) == 0:
            raise RuntimeError("No daily bars were passed from the desk.")
        bundle = _load_bundle(path)
        finished, forming = _drop_open_bar(_as_close(closes), display_timezone=display_timezone)
        return _score_closes(
            finished,
            bundle,
            source=source,
            model_path=path,
            symbol=symbol,
            forming_note=forming,
            display_timezone=display_timezone,
        )
    except Exception as exc:
        logger.warning("clean model score unavailable: %s", exc)
        return _unavailable(str(exc), path, symbol)


def closes_from_candles(candles) -> pd.Series:
    """Daily closes from the desk's candle objects or dicts, in time order."""
    index = []
    values = []
    for candle in candles:
        stamp = candle.timestamp if hasattr(candle, "timestamp") else candle["timestamp"]
        close = candle.close if hasattr(candle, "close") else candle["close"]
        index.append(pd.Timestamp(stamp))
        values.append(float(close))
    if not index:
        return pd.Series(dtype=float)
    return _as_close(pd.Series(values, index=pd.DatetimeIndex(index), dtype=float))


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


def desk_daily():
    """Read daily bars from the same provider the desk is configured to use.

    MetaTrader is opened only for quotes and candles. This does not send an order.
    """
    from apps.api.app.config import Settings
    from core.market_data.factory import build_provider

    settings = Settings()
    payload = build_provider(settings.market_provider, settings).fetch()
    candles = payload.candles.get("D1") or []
    if len(candles) < 50:
        raise RuntimeError(f"The desk returned {len(candles)} daily bars for {payload.quote.symbol}.")
    source = f"{payload.quote.provider} {payload.quote.symbol} daily"
    return closes_from_candles(candles), payload.quote.symbol, source, payload.quote.last, settings.display_timezone


def _score_closes(
    closes: pd.Series,
    bundle: dict,
    *,
    source: str,
    model_path: Path,
    symbol: str = "XAUUSD",
    forming_note: str | None = None,
    display_timezone: str = "Asia/Phnom_Penh",
) -> dict:
    names = [str(name) for name in bundle["feature_names"]]
    if names != FEATURE_NAMES:
        raise RuntimeError(f"model feature_names are {names}")
    model = bundle["model"]
    scaler = bundle["scaler"]
    frame = feature_frame(closes)
    if frame.empty:
        raise RuntimeError(f"Need at least 50 finished daily {symbol} closes before the seven features are defined.")
    raw = frame.iloc[[-1]][names]
    scaled = pd.DataFrame(scaler.transform(raw), columns=names)
    prediction = int(model.predict(scaled)[0])
    if prediction not in (0, 1):
        raise RuntimeError(f"model predict returned {prediction}")
    higher = prediction == 1
    session = pd.Timestamp(frame.index[-1])
    bar_time = session.tz_localize("UTC") if session.tzinfo is None else session.tz_convert("UTC")
    session_day = _local_date(session, display_timezone)
    name = symbol or "XAUUSD"
    return {
        "id": "xauusd-five-session",
        "available": True,
        "score": prediction,
        "expects_higher": higher,
        "label": (
            f"Expects the {name} close five sessions ahead to be higher. Score only, no orders."
            if higher
            else f"Does not expect the {name} close five sessions ahead to be higher. Score only, no orders."
        ),
        "probability_up": _probability_up(model, scaled),
        "session": session_day,
        "bar_time": bar_time.isoformat(),
        "close": round(float(frame["close"].iloc[-1]), 2),
        "symbol": name,
        "trained_on": TRAINED_ON,
        "card_line": CARD_LINE,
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


def _local_date(stamp: pd.Timestamp, display_timezone: str) -> str:
    """Calendar date in the desk timezone. Naive stamps are UTC, matching stored candle times."""
    moment = pd.Timestamp(stamp)
    if moment.tzinfo is None:
        moment = moment.tz_localize("UTC")
    try:
        local = moment.tz_convert(display_timezone)
    except Exception:
        local = moment.tz_convert("Asia/Phnom_Penh")
    return local.date().isoformat()


def _drop_open_bar(
    series: pd.Series,
    now: datetime | pd.Timestamp | None = None,
    display_timezone: str = "Asia/Phnom_Penh",
) -> tuple[pd.Series, str | None]:
    """Leave out a daily bar that opened less than one day ago. Finished bars stay."""
    if len(series) < 5:
        return series, None
    moment = pd.Timestamp(now or datetime.now(timezone.utc))
    if moment.tzinfo is None:
        moment = moment.tz_localize("UTC")
    moment = moment.tz_convert("UTC").tz_localize(None)
    last = pd.Timestamp(series.index[-1])
    if last.tzinfo is not None:
        last = last.tz_convert("UTC").tz_localize(None)
    if moment >= last + pd.Timedelta(days=1):
        return series, None
    previous = pd.Timestamp(series.index[-2])
    note = (
        f"The {_local_date(last, display_timezone)} bar is still open at {float(series.iloc[-1]):.2f} "
        f"and is not scored. The score uses the finished {_local_date(previous, display_timezone)} close."
    )
    return series.iloc[:-1], note


def _as_close(close: pd.Series) -> pd.Series:
    series = pd.Series(close, dtype=float).copy()
    if len(series) == 0:
        return series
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


def _unavailable(reason: str, path: Path, symbol: str = "XAUUSD") -> dict:
    return {
        "id": "xauusd-five-session",
        "available": False,
        "score": None,
        "expects_higher": None,
        "label": f"{symbol} five-session score is unavailable.",
        "probability_up": None,
        "session": None,
        "bar_time": None,
        "close": None,
        "symbol": symbol,
        "trained_on": TRAINED_ON,
        "card_line": CARD_LINE,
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
    try:
        closes, symbol, source, last, display_timezone = desk_daily()
    except Exception as exc:
        print(f"XAUUSD 5-session score unavailable. {exc}")
        return
    score = latest_clean_score(closes=closes, symbol=symbol, source=source, display_timezone=display_timezone)
    if not score["available"]:
        print(f"XAUUSD 5-session score unavailable. {score['note']}")
        return
    direction = "higher" if score["expects_higher"] else "not higher"
    print(
        f"{symbol} 5-session score {score['score']} ({direction}) "
        f"finished bar {score['session']} close {score['close']} "
        f"desk last {last} source {source}"
    )
    if score.get("forming_note"):
        print(score["forming_note"])
    print(score["label"])
    print(score["card_line"])


if __name__ == "__main__":
    main()
