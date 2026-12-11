"""Held-out check of the desk's conditions on MetaTrader XAUUSD bars.

Rules and the saved five-session model are used as they are. Nothing is refit,
nothing is shuffled, and no threshold is chosen from the test window.
The 55% hit-rate bar is the one already written in ml/ensemble.py.
A condition predicts well only when its hit rate is at least that bar,
it has at least 30 signals, and following it does not lose to buy-and-hold
on the same window. The whole system predicts well only when the published
desk book and the published five-session book both do.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from ml.clean_score import FEATURE_NAMES, DEFAULT_MODEL_PATH, feature_frame
from ml.ensemble import MIN_ACCURACY

HORIZON = 5
MIN_SIGNALS = 30
# Bands already named in core.scoring.score.score_label. Not fit on this window.
BANDS = (
    ("90-100", 90, 100),
    ("80-89", 80, 89),
    ("70-79", 70, 79),
    ("60-69", 60, 69),
    ("0-59", 0, 59),
)


def compound_return(step_returns: np.ndarray) -> float:
    if len(step_returns) == 0:
        return 0.0
    return float(np.prod(1.0 + step_returns) - 1.0)


def max_drawdown(step_returns: np.ndarray) -> float:
    if len(step_returns) == 0:
        return 0.0
    curve = np.cumprod(1.0 + step_returns)
    curve = np.concatenate([[1.0], curve])
    peak = np.maximum.accumulate(curve)
    return float((curve / peak - 1.0).min())


def buy_hold(closes: np.ndarray) -> tuple[float, float]:
    if len(closes) < 2 or closes[0] == 0:
        return 0.0, 0.0
    equity = closes / closes[0]
    return float(equity[-1] - 1.0), max_drawdown(np.diff(closes) / closes[:-1])


def _naive_utc(stamp: pd.Timestamp) -> pd.Timestamp:
    if stamp.tzinfo is not None:
        return stamp.tz_convert("UTC").tz_localize(None)
    return stamp


def _naive_close(closes: pd.Series) -> pd.Series:
    series = closes.astype(float).copy()
    if getattr(series.index, "tz", None) is not None:
        series.index = series.index.tz_convert("UTC").tz_localize(None)
    return series


def band_name(score: int) -> str:
    for name, low, high in BANDS:
        if low <= score <= high:
            return name
    return "0-59"


def five_session_rows(closes: pd.Series, bundle: dict) -> list[dict]:
    """Score finished daily bars on and after the saved test start. Weights stay frozen."""
    test_start = _naive_utc(pd.Timestamp(bundle["test_start"]))
    train_end = _naive_utc(pd.Timestamp(bundle["train_end"]))
    if train_end >= test_start:
        raise RuntimeError("saved split overlaps")
    closes = _naive_close(closes)
    frame = feature_frame(closes)
    names = [str(name) for name in bundle["feature_names"]]
    if names != FEATURE_NAMES:
        raise RuntimeError(f"feature_names are {names}")
    raw = frame.loc[frame.index >= test_start, names]
    if raw.empty:
        raise RuntimeError("no holdout rows")
    scaled = pd.DataFrame(bundle["scaler"].transform(raw), columns=names, index=raw.index)
    pred = bundle["model"].predict(scaled).astype(int)
    close = closes.astype(float)
    locations = {ts: i for i, ts in enumerate(close.index)}
    rows = []
    for ts, score in zip(raw.index, pred):
        i = locations[ts]
        if i + HORIZON >= len(close):
            continue
        entry = float(close.iloc[i])
        future = float(close.iloc[i + HORIZON])
        rows.append(
            {
                "i": i,
                "score": int(score),
                "up": future > entry,
                "entry": entry,
                "future": future,
                "ret": future / entry - 1.0,
            }
        )
    return rows


def five_session_table(closes: pd.Series, rows: list[dict]) -> tuple[list[dict], dict]:
    """Published book is long when the score is 1 and flat when it is 0. Trades do not overlap."""
    close = closes.astype(float).to_numpy()
    n = len(close)
    position = np.zeros(n)
    trades = []
    cursor = 0
    by_index = {row["i"]: row for row in rows}
    ordered = sorted(rows, key=lambda row: row["i"])
    if not ordered:
        raise RuntimeError("no five-session outcomes")
    cursor = ordered[0]["i"]
    last = ordered[-1]["i"]
    while cursor <= last:
        row = by_index.get(cursor)
        if row and row["score"] == 1 and cursor + HORIZON < n:
            position[cursor + 1 : cursor + HORIZON + 1] = 1.0
            trades.append(row)
            cursor += HORIZON
            continue
        cursor += 1
    daily = np.zeros(n)
    daily[1:] = close[1:] / close[:-1] - 1.0
    first = ordered[0]["i"]
    end = min(n - 1, max(row["i"] + HORIZON for row in ordered))
    path = daily[first + 1 : end + 1] * position[first + 1 : end + 1]
    model_return = compound_return(path)
    model_dd = max_drawdown(path)
    bh_return, bh_dd = buy_hold(close[first : end + 1])
    window = {
        "return": model_return,
        "max_drawdown": model_dd,
        "buy_hold_return": bh_return,
        "buy_hold_max_drawdown": bh_dd,
        "trades": len(trades),
        "trade_hit_rate": None if not trades else sum(1 for row in trades if row["up"]) / len(trades),
    }
    table = []
    for score, side in ((1, "long"), (0, "flat")):
        group = [row for row in rows if row["score"] == score]
        hits = [row["up"] if score == 1 else (not row["up"]) for row in group]
        if side == "long":
            taken = [row for row in trades]
            step = np.array([row["ret"] for row in taken])
            ret = compound_return(step)
            dd = max_drawdown(step)
            trade_count = len(taken)
        else:
            ret = 0.0
            dd = 0.0
            trade_count = 0
        table.append(
            {
                "condition": f"five-session score {score}",
                "action": "long 5 sessions" if score == 1 else "flat",
                "signals": len(group),
                "trades": trade_count,
                "hit_rate": None if not hits else sum(hits) / len(hits),
                "return": ret,
                "max_drawdown": dd,
                "buy_hold_return": bh_return,
                "buy_hold_max_drawdown": bh_dd,
            }
        )
    return table, window


def desk_table(records: list[dict], next_returns: np.ndarray, closes: np.ndarray) -> list[dict]:
    """Each row follows a condition the desk already names. Next return is the next H1 bar."""
    bh_return, bh_dd = buy_hold(closes)
    rows = []

    def add(condition: str, mask: np.ndarray, side: np.ndarray, hit: np.ndarray | None):
        step = np.where(mask, side * next_returns, 0.0)
        active = mask & (side != 0)
        rows.append(
            {
                "condition": condition,
                "action": "see side",
                "signals": int(mask.sum()),
                "trades": int(active.sum()),
                "hit_rate": None if hit is None or not hit.size else float(hit.mean()) if len(hit) else None,
                "return": compound_return(step),
                "max_drawdown": max_drawdown(step),
                "buy_hold_return": bh_return,
                "buy_hold_max_drawdown": bh_dd,
            }
        )

    direction = np.array([row["direction"] for row in records])
    state = np.array([row["state"] for row in records])
    score = np.array([row["score"] for row in records])
    bull = direction == "bullish"
    bear = direction == "bearish"
    up = next_returns > 0
    down = next_returns < 0
    add("bullish", bull, np.ones(len(records)), up[bull])
    add("bearish", bear, -np.ones(len(records)), down[bear])
    add("WAIT", state == "WAIT", np.zeros(len(records)), None)
    add("BUY_SCENARIO", state == "BUY_SCENARIO", np.ones(len(records)), up[state == "BUY_SCENARIO"])
    add("SELL_SCENARIO", state == "SELL_SCENARIO", -np.ones(len(records)), down[state == "SELL_SCENARIO"])
    for name, low, high in BANDS:
        mask = (score >= low) & (score <= high)
        side = np.where(bull, 1.0, np.where(bear, -1.0, 0.0))
        directional = mask & (bull | bear)
        correct = np.where(bull[directional], up[directional], down[directional])
        add(f"confluence {name}", mask, side, correct)
    published = np.where(state == "BUY_SCENARIO", 1.0, np.where(state == "SELL_SCENARIO", -1.0, 0.0))
    published_hit_mask = published != 0
    published_correct = np.where(published[published_hit_mask] > 0, up[published_hit_mask], down[published_hit_mask])
    add("desk published buy or sell", published != 0, published, published_correct)
    return rows


def predicts_well(hit_rate: float | None, signals: int, strategy_return: float, buy_hold_return: float) -> bool:
    if hit_rate is None or signals < MIN_SIGNALS:
        return False
    return hit_rate >= MIN_ACCURACY and strategy_return >= buy_hold_return


def _pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _load_mt5_frames():
    """Read-only candles from the same terminal the desk uses. No order is sent."""
    import MetaTrader5 as mt5

    from apps.api.app.config import Settings
    from core.market_data.mt5_feed import MetaTraderProvider

    settings = Settings()
    provider = MetaTraderProvider(
        settings.mt5_symbol,
        settings.mt5_terminal_path,
        settings.mt5_server_utc_offset_hours,
    )
    terminal = provider._open()
    provider._ensure_symbol(terminal)
    provider._match_machine_clock(terminal)
    offset = provider.offset
    specs = {
        "D1": (mt5.TIMEFRAME_D1, 10000),
        "H4": (mt5.TIMEFRAME_H4, 20000),
        "H1": (mt5.TIMEFRAME_H1, 50000),
        "M15": (mt5.TIMEFRAME_M15, 50000),
    }
    frames = {}
    for name, (timeframe, count) in specs.items():
        rates = mt5.copy_rates_from_pos(settings.mt5_symbol, timeframe, 0, count)
        if rates is None or len(rates) == 0:
            raise RuntimeError(f"No {name} bars for {settings.mt5_symbol}.")
        index = pd.to_datetime(rates["time"], unit="s", utc=True) - offset
        frame = pd.DataFrame(
            {
                "open": rates["open"].astype(float),
                "high": rates["high"].astype(float),
                "low": rates["low"].astype(float),
                "close": rates["close"].astype(float),
                "volume": rates["tick_volume"].astype(float),
            },
            index=pd.DatetimeIndex(index),
        )
        frame = frame.sort_index()
        frame = frame[~frame.index.duplicated(keep="last")]
        frames[name] = frame
    return frames, settings.mt5_symbol


def _candles(frame: pd.DataFrame):
    from core.market_data.types import Candle

    stamps = frame.index
    opens = frame["open"].to_numpy()
    highs = frame["high"].to_numpy()
    lows = frame["low"].to_numpy()
    closes = frame["close"].to_numpy()
    volumes = frame["volume"].to_numpy()
    rows = []
    for i in range(len(frame)):
        rows.append(
            Candle(
                timestamp=stamps[i].to_pydatetime(),
                open=float(opens[i]),
                high=float(highs[i]),
                low=float(lows[i]),
                close=float(closes[i]),
                volume=float(volumes[i]),
            )
        )
    return rows


def _closed(frame: pd.DataFrame, decision: pd.Timestamp, bar: pd.Timedelta, keep: int) -> pd.DataFrame:
    ready = frame.index + bar <= decision
    return frame.loc[ready].tail(keep)


def _with_forming(closed: pd.DataFrame, h1: pd.DataFrame, bar: pd.Timedelta) -> pd.DataFrame:
    start = None if closed.empty else closed.index[-1] + bar
    chunk = h1 if start is None else h1.loc[h1.index >= start]
    if chunk.empty:
        return closed
    row = pd.DataFrame(
        {
            "open": [float(chunk["open"].iloc[0])],
            "high": [float(chunk["high"].max())],
            "low": [float(chunk["low"].min())],
            "close": [float(chunk["close"].iloc[-1])],
            "volume": [float(chunk["volume"].sum())],
        },
        index=pd.DatetimeIndex([chunk.index[0]]),
    )
    if closed.empty:
        return row
    return pd.concat([closed, row])


def replay_desk(
    frames: dict,
    symbol: str,
    test_start: pd.Timestamp,
    limit: int | None = None,
) -> tuple[list[dict], np.ndarray, np.ndarray, dict]:
    """What the rules desk would have shown at each finished H1 close, using only bars closed by then."""
    import logging

    from core.market_data.types import Quote
    from core.pipeline import analyze

    logging.disable(logging.INFO)
    h1 = frames["H1"]
    m15 = frames["M15"]
    if test_start.tzinfo is None:
        test_start = test_start.tz_localize("UTC")
    now_real = pd.Timestamp.now(tz="UTC")
    close_times = h1.index + pd.Timedelta(hours=1)
    m15_ready = m15.index + pd.Timedelta(minutes=15)
    first_m15 = m15_ready[120] if len(m15_ready) > 120 else m15_ready[-1]
    candidates = np.flatnonzero((close_times >= test_start) & (close_times <= now_real) & (close_times >= first_m15))
    if limit is not None:
        candidates = candidates[: limit + 1]
    records = []
    next_returns = []
    used_closes = []
    skipped = 0
    for nth, pos in enumerate(candidates[:-1]):
        decision = close_times[pos]
        nxt = h1.iloc[pos + 1]
        current = h1.iloc[pos]
        h1_hist = _closed(h1, decision, pd.Timedelta(hours=1), 220)
        m15_hist = _closed(m15, decision, pd.Timedelta(minutes=15), 220)
        h4_hist = _with_forming(_closed(frames["H4"], decision, pd.Timedelta(hours=4), 220), h1_hist, pd.Timedelta(hours=4))
        d1_hist = _with_forming(_closed(frames["D1"], decision, pd.Timedelta(days=1), 260), h1_hist, pd.Timedelta(days=1))
        if min(len(h1_hist), len(m15_hist), len(h4_hist), len(d1_hist)) < 80 or len(d1_hist) < 120:
            skipped += 1
            continue
        quote = Quote(
            last=float(current["close"]),
            bid=float(current["close"]),
            timestamp=decision.to_pydatetime(),
            provider="MetaTrader 5",
            symbol=symbol,
        )
        report = analyze(
            {
                "now": decision.to_pydatetime(),
                "quote": quote,
                "candles": {
                    "D1": _candles(d1_hist),
                    "H4": _candles(h4_hist),
                    "H1": _candles(h1_hist),
                    "M15": _candles(m15_hist),
                },
                "events": [],
                "calendar_status": "unavailable",
                "warnings": [],
                "sources": [],
                "display_timezone": "Asia/Phnom_Penh",
            }
        )
        plan = report["recommendation"]
        valid = report["data_status"] == "valid"
        if not valid:
            skipped += 1
        if not used_closes:
            used_closes.append(float(current["close"]))
        used_closes.append(float(nxt["close"]))
        records.append(
            {
                "time": decision.isoformat(),
                "direction": plan["direction"] if valid else "unavailable",
                "state": plan["state"],
                "score": int(plan["score"]) if valid else -1,
            }
        )
        next_returns.append(float(nxt["close"]) / float(current["close"]) - 1.0)
        if nth == 0 or (nth + 1) % 400 == 0:
            print(f"desk snapshots {nth + 1}/{len(candidates) - 1} kept {len(records)}", flush=True)
    meta = {
        "candidates": int(len(candidates) - 1),
        "kept": len(records),
        "invalid": skipped,
        "first": records[0]["time"] if records else None,
        "last": records[-1]["time"] if records else None,
    }
    return records, np.array(next_returns), np.array(used_closes), meta


def run() -> None:
    import joblib

    frames, symbol = _load_mt5_frames()
    bundle = joblib.load(DEFAULT_MODEL_PATH)
    daily = frames["D1"]["close"]
    # The bar that is still open is not a finished close.
    now_real = pd.Timestamp.now(tz="UTC")
    finished = daily.loc[daily.index + pd.Timedelta(days=1) <= now_real]
    rows = five_session_rows(finished, bundle)
    table, book = five_session_table(finished, rows)
    print("FIVE-SESSION MODEL  holdout from", bundle["test_start"], "train ended", bundle["train_end"])
    print(
        f"finished daily bars {finished.index[0].date()} to {finished.index[-1].date()} "
        f"({len(finished)} bars). Scored holdout rows {len(rows)}."
    )
    print(
        f"published long/flat book return {_pct(book['return'])} max DD {_pct(book['max_drawdown'])} "
        f"trades {book['trades']} trade hit {_pct(book['trade_hit_rate'])} "
        f"buy&hold {_pct(book['buy_hold_return'])} B&H DD {_pct(book['buy_hold_max_drawdown'])}"
    )
    print(format_table(table))
    print()
    test_start = pd.Timestamp(bundle["test_start"])
    records, nxt, closes, meta = replay_desk(frames, symbol, test_start)
    print(
        f"DESK  H1 snapshots after {bundle['test_start']} where M15 exists. "
        f"Kept {meta['kept']} of {meta['candidates']} ({meta['invalid']} had data that was not valid). "
        f"{meta['first']} to {meta['last']}."
    )
    print("M15 history", frames["M15"].index[0].isoformat(), "to", frames["M15"].index[-1].isoformat(), f"({len(frames['M15'])} bars).")
    print("No historical calendar, so EVENT_CAUTION is not in this replay.")
    if records:
        desk_rows = desk_table(records, nxt, closes)
        print(format_table(desk_rows))
        published = next(row for row in desk_rows if row["condition"] == "desk published buy or sell")
        score_hits = [row["up"] if row["score"] == 1 else (not row["up"]) for row in rows]
        model_hit = sum(score_hits) / len(score_hits)
        model_ok = predicts_well(book["trade_hit_rate"], book["trades"], book["return"], book["buy_hold_return"])
        desk_ok = predicts_well(published["hit_rate"], published["trades"], published["return"], published["buy_hold_return"])
        print()
        ups = sum(1 for row in rows if row["up"])
        print(
            f"all-bar five-session direction hit rate {_pct(model_hit)} on {len(score_hits)} rows. "
            f"Unconditional up rate {_pct(ups / len(rows))}."
        )
        print("model book clears the bar:" , model_ok)
        print("desk published book clears the bar:", desk_ok)
        print("VERDICT:", "predicts well" if model_ok and desk_ok else "does not")
    else:
        print("VERDICT: does not")


def format_table(rows: list[dict]) -> str:
    header = f"{'Condition':<32} {'Signals':>8} {'Trades':>8} {'Hit':>8} {'Return':>10} {'Max DD':>10} {'Buy&hold':>10} {'B&H DD':>10}"
    lines = [header]
    for row in rows:
        lines.append(
            f"{row['condition']:<32} {row['signals']:>8} {row['trades']:>8} {_pct(row['hit_rate']):>8} "
            f"{_pct(row['return']):>10} {_pct(row['max_drawdown']):>10} {_pct(row['buy_hold_return']):>10} "
            f"{_pct(row['buy_hold_max_drawdown']):>10}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    run()
