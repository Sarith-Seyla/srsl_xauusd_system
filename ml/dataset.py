from __future__ import annotations

import numpy as np

from core.features.indicators import atr, ema, macd, rsi

HORIZON = 4
WINDOW = 24


def supervised_matrix(candles, horizon: int = HORIZON) -> dict | None:
    """Features at each bar use only that bar and earlier bars. The label is the move after it."""
    if len(candles) < 260:
        return None
    close = np.asarray([candle.close for candle in candles], dtype=float)
    high = np.asarray([candle.high for candle in candles], dtype=float)
    low = np.asarray([candle.low for candle in candles], dtype=float)
    ema20 = ema(close, 20)
    ema50 = ema(close, 50)
    ema200 = ema(close, 200)
    rsi14 = rsi(close, 14)
    atr14 = atr(high, low, close, 14)
    _, _, histogram = macd(close)
    labeled = []
    labels = []
    live = None
    for index in range(220, len(close)):
        values = _row(close, high, low, ema20, ema50, ema200, rsi14, atr14, histogram, index)
        if values is None:
            continue
        live = values
        if index + horizon < len(close):
            labeled.append(values)
            labels.append(1 if close[index + horizon] > close[index] else 0)
    if live is None or len(labels) < 250:
        return None
    return {
        "features": np.asarray(labeled, dtype=float),
        "labels": np.asarray(labels, dtype=int),
        "live": np.asarray(live, dtype=float),
        "horizon_bars": horizon,
        "feature_names": FEATURE_NAMES,
    }


FEATURE_NAMES = [
    "return_1",
    "return_4",
    "return_12",
    "ema20_distance",
    "ema50_distance",
    "ema200_distance",
    "rsi14",
    "atr_percent",
    "macd_histogram",
    "range_percent",
]


def _row(close, high, low, ema20, ema50, ema200, rsi14, atr14, histogram, index) -> list[float] | None:
    price = close[index]
    if price == 0 or index < 12:
        return None
    values = [
        _change(close, index, 1),
        _change(close, index, 4),
        _change(close, index, 12),
        (price - ema20[index]) / price,
        (price - ema50[index]) / price,
        (price - ema200[index]) / price,
        rsi14[index] / 100.0,
        atr14[index] / price,
        histogram[index] / price,
        (high[index] - low[index]) / price,
    ]
    if not np.all(np.isfinite(values)):
        return None
    return values


def _change(close, index: int, lookback: int) -> float:
    previous = close[index - lookback]
    if previous == 0:
        return 0.0
    return (close[index] - previous) / previous
