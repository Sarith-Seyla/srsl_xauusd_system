from __future__ import annotations

import numpy as np

from core.utils import num


def _clean(values) -> np.ndarray:
    return np.asarray([float(v) for v in values], dtype=float)


def sma(values, period: int) -> np.ndarray:
    data = _clean(values)
    out = np.full(len(data), np.nan)
    if period <= 0 or len(data) < period:
        return out
    window = np.cumsum(data)
    out[period - 1] = window[period - 1] / period
    for index in range(period, len(data)):
        out[index] = (window[index] - window[index - period]) / period
    return out


def ema(values, period: int) -> np.ndarray:
    """EMA seeded with the SMA of the first `period` observations."""
    data = _clean(values)
    out = np.full(len(data), np.nan)
    if period <= 0 or len(data) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    prev = float(np.mean(data[:period]))
    out[period - 1] = prev
    for index in range(period, len(data)):
        prev = alpha * float(data[index]) + (1.0 - alpha) * prev
        out[index] = prev
    return out


def rsi(values, period: int = 14) -> np.ndarray:
    """Wilder RSI. The first value sits at index `period`."""
    data = _clean(values)
    out = np.full(len(data), np.nan)
    if len(data) <= period:
        return out
    deltas = np.diff(data)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    def _rsi(gain: float, loss: float) -> float:
        if loss == 0:
            return 100.0
        rs = gain / loss
        return 100.0 - (100.0 / (1.0 + rs))

    out[period] = _rsi(avg_gain, avg_loss)
    for index in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + float(gains[index])) / period
        avg_loss = (avg_loss * (period - 1) + float(losses[index])) / period
        out[index + 1] = _rsi(avg_gain, avg_loss)
    return out


def macd(values, fast: int = 12, slow: int = 26, signal: int = 9):
    data = _clean(values)
    line = ema(data, fast) - ema(data, slow)
    signal_line = np.full(len(data), np.nan)
    valid = np.where(~np.isnan(line))[0]
    if len(valid):
        start = int(valid[0])
        signal_line[start:] = ema(line[start:], signal)
    hist = line - signal_line
    return line, signal_line, hist


def true_range(high, low, close) -> np.ndarray:
    high_a = _clean(high)
    low_a = _clean(low)
    close_a = _clean(close)
    out = np.zeros(len(close_a))
    out[0] = high_a[0] - low_a[0]
    for index in range(1, len(close_a)):
        out[index] = max(
            high_a[index] - low_a[index],
            abs(high_a[index] - close_a[index - 1]),
            abs(low_a[index] - close_a[index - 1]),
        )
    return out


def atr(high, low, close, period: int = 14) -> np.ndarray:
    """Wilder ATR."""
    tr = true_range(high, low, close)
    out = np.full(len(tr), np.nan)
    if len(tr) < period:
        return out
    prev = float(np.mean(tr[:period]))
    out[period - 1] = prev
    for index in range(period, len(tr)):
        prev = (prev * (period - 1) + float(tr[index])) / period
        out[index] = prev
    return out


def _wilder_sum(values: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(values), np.nan)
    if len(values) <= period:
        return out
    prev = float(np.sum(values[1 : period + 1]))
    out[period] = prev
    for index in range(period + 1, len(values)):
        prev = prev - (prev / period) + float(values[index])
        out[index] = prev
    return out


def adx(high, low, close, period: int = 14):
    """Wilder ADX with +DI and -DI. Returns (adx, plus_di, minus_di)."""
    high_a = _clean(high)
    low_a = _clean(low)
    close_a = _clean(close)
    size = len(close_a)
    plus_dm = np.zeros(size)
    minus_dm = np.zeros(size)
    tr = np.zeros(size)
    for index in range(1, size):
        up = high_a[index] - high_a[index - 1]
        down = low_a[index - 1] - low_a[index]
        plus_dm[index] = up if up > down and up > 0 else 0.0
        minus_dm[index] = down if down > up and down > 0 else 0.0
        tr[index] = max(
            high_a[index] - low_a[index],
            abs(high_a[index] - close_a[index - 1]),
            abs(low_a[index] - close_a[index - 1]),
        )
    smooth_tr = _wilder_sum(tr, period)
    smooth_plus = _wilder_sum(plus_dm, period)
    smooth_minus = _wilder_sum(minus_dm, period)
    plus_di = np.full(size, np.nan)
    minus_di = np.full(size, np.nan)
    dx = np.full(size, np.nan)
    for index in range(size):
        if np.isnan(smooth_tr[index]) or smooth_tr[index] == 0:
            continue
        plus_di[index] = 100.0 * smooth_plus[index] / smooth_tr[index]
        minus_di[index] = 100.0 * smooth_minus[index] / smooth_tr[index]
        denom = plus_di[index] + minus_di[index]
        dx[index] = 0.0 if denom == 0 else 100.0 * abs(plus_di[index] - minus_di[index]) / denom
    adx_out = np.full(size, np.nan)
    collected: list[float] = []
    anchor = None
    for index in range(size):
        if np.isnan(dx[index]):
            continue
        collected.append(float(dx[index]))
        if len(collected) == period:
            anchor = index
            break
    if anchor is not None:
        prev = float(np.mean(collected))
        adx_out[anchor] = prev
        for index in range(anchor + 1, size):
            if np.isnan(dx[index]):
                continue
            prev = (prev * (period - 1) + float(dx[index])) / period
            adx_out[index] = prev
    return adx_out, plus_di, minus_di


def bollinger(values, period: int = 20, mult: float = 2.0):
    data = _clean(values)
    mid = sma(data, period)
    upper = np.full(len(data), np.nan)
    lower = np.full(len(data), np.nan)
    for index in range(period - 1, len(data)):
        window = data[index - period + 1 : index + 1]
        sd = float(np.std(window, ddof=0))
        upper[index] = mid[index] + mult * sd
        lower[index] = mid[index] - mult * sd
    return mid, upper, lower


def last(series) -> float | None:
    if series is None or len(series) == 0:
        return None
    return num(series[-1])


def slope(series, lookback: int = 5) -> float | None:
    current = last(series)
    if current is None or len(series) <= lookback:
        return None
    previous = num(series[-1 - lookback])
    if previous is None:
        return None
    return current - previous
