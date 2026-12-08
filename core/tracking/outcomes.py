from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from core.utils import ensure_utc

ICT = ZoneInfo("Asia/Phnom_Penh")

NOTE = (
    "A result counts only after price trades inside the entry zone. "
    "A win is a target reached before the stop. Signals price never came back to are missed, and they are not in the win rate."
)


def track_record(reports: list[dict], candles: list, now: datetime | None = None) -> dict:
    signals = _signals(reports)
    resolved = [_resolve(signal, candles) for signal in signals]
    closed = [item for item in resolved if item["result"] in {"tp1", "tp2", "tp3", "stop"}]
    wins = [item for item in closed if item["result"].startswith("tp")]
    ambiguous = [item for item in resolved if item["result"] == "same_bar"]
    open_count = sum(1 for item in resolved if item["result"] == "open")
    rate = None if not closed else round(100 * len(wins) / len(closed), 1)
    valid = [item for item in resolved if item["valid"]]
    days: dict[str, int] = {}
    for item in resolved:
        days[item["day"]] = days.get(item["day"], 0) + 1
    return {
        "win_rate": rate,
        "closed": len(closed),
        "wins": len(wins),
        "losses": len(closed) - len(wins),
        "open": open_count,
        "same_bar": len(ambiguous),
        "valid": len(valid),
        "invalid": len(resolved) - len(valid),
        "per_day": [{"day": day, "count": count} for day, count in reversed(days.items())],
        "signals": list(reversed(resolved)),
        "note": NOTE,
        "as_of": None if now is None else ensure_utc(now).isoformat(),
    }


def _signals(reports: list[dict]) -> list[dict]:
    found = []
    seen = set()
    ordered = sorted(reports, key=_stamp)
    for report in ordered:
        plan = report.get("recommendation") or {}
        if plan.get("state") not in {"BUY_SCENARIO", "SELL_SCENARIO"}:
            continue
        zone = plan.get("entry_zone") or {}
        stop = plan.get("stop_reference")
        if zone.get("low") is None or zone.get("high") is None or stop is None:
            continue
        targets = [item for item in plan.get("targets") or [] if item.get("available") and item.get("price") is not None]
        if not targets:
            continue
        key = f"{plan.get('direction')}:{round(float(zone['low']))}:{round(float(stop))}"
        if key in seen:
            continue
        seen.add(key)
        named = {item["name"]: float(item["price"]) for item in targets}
        signal = {
            "key": key,
            "time": _stamp(report).isoformat(),
            "side": "BUY" if plan.get("direction") == "bullish" else "SELL",
            "direction": plan.get("direction"),
            "entry_low": float(zone["low"]),
            "entry_high": float(zone["high"]),
            "stop": float(stop),
            "tp1": named.get("TP1"),
            "tp2": named.get("TP2"),
            "tp3": named.get("TP3"),
            "score": plan.get("score"),
        }
        if any(_same_trade(prior, signal) for prior in found):
            continue
        found.append(signal)
    return found


def _same_trade(prior: dict, signal: dict) -> bool:
    if prior["direction"] != signal["direction"]:
        return False
    if abs(prior["entry_low"] - signal["entry_low"]) > 3:
        return False
    gap = abs((_when(signal) - _when(prior)).total_seconds())
    return gap <= 3 * 3600


def _resolve(signal: dict, candles: list) -> dict:
    start = ensure_utc(datetime.fromisoformat(signal["time"]))
    names = ("tp1", "tp2", "tp3", "stop")
    levels = [(name, signal[name]) for name in names]
    hit_at = {name: None for name in names}
    outcome = "missed"
    when = None
    filled = False
    for candle in candles:
        stamp = _candle_time(candle)
        if stamp < start:
            continue
        if not filled:
            if not _in_zone(candle, signal["entry_low"], signal["entry_high"]):
                continue
            filled = True
            outcome = "open"
        hit = _hits(signal["direction"], candle, levels, signal["entry_low"], signal["entry_high"])
        for name in hit:
            if hit_at[name] is None:
                hit_at[name] = stamp.isoformat()
        if when is None and hit:
            when = stamp.isoformat()
            targets = [name for name in hit if name.startswith("tp")]
            outcome = "same_bar" if "stop" in hit and targets else hit[0]
        if hit_at["stop"] is not None:
            break
    row = dict(signal)
    row["targets"] = [
        {"name": name.upper(), "price": signal[name], "hit": hit_at[name] is not None, "time": hit_at[name]}
        for name in ("tp1", "tp2", "tp3")
        if signal[name] is not None
    ]
    row["result"] = outcome
    row["result_time"] = when
    row["closed_at"] = None if outcome in {"missed", "open"} else when
    row["valid"] = filled
    row["tp_hit"] = any(item["hit"] for item in row["targets"])
    row["sl_hit"] = hit_at["stop"] is not None
    row["day"] = _when(signal).astimezone(ICT).strftime("%d %b")
    return row


def _in_zone(candle, low: float, high: float) -> bool:
    return _price(candle, "low") <= high and _price(candle, "high") >= low


def _hits(direction: str, candle, levels: list[tuple[str, float | None]], entry_low: float, entry_high: float) -> list[str]:
    high = _price(candle, "high")
    low = _price(candle, "low")
    found = []
    for name, level in levels:
        if level is None or not _beyond_zone(direction, name, level, entry_low, entry_high):
            continue
        if direction == "bullish":
            reached = high >= level if name.startswith("tp") else low <= level
        else:
            reached = low <= level if name.startswith("tp") else high >= level
        if reached:
            found.append(name)
    return found


def _beyond_zone(direction: str, name: str, level: float, entry_low: float, entry_high: float) -> bool:
    """A target inside the entry zone is still the entry, not a completed exit."""
    if not name.startswith("tp"):
        return True
    if direction == "bearish":
        return level < entry_low
    return level > entry_high


def _when(value: dict) -> datetime:
    raw = value.get("time") or value.get("timestamp") or value.get("created_at")
    if isinstance(raw, datetime):
        return ensure_utc(raw)
    return ensure_utc(datetime.fromisoformat(raw))


def _stamp(report: dict) -> datetime:
    return _when(report)


def _candle_time(candle) -> datetime:
    raw = candle.timestamp if hasattr(candle, "timestamp") else candle["timestamp"]
    if isinstance(raw, datetime):
        return ensure_utc(raw)
    return ensure_utc(datetime.fromisoformat(raw))


def _price(candle, name: str) -> float:
    return float(getattr(candle, name) if hasattr(candle, name) else candle[name])
