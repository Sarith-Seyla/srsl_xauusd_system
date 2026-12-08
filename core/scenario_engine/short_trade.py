from __future__ import annotations

from core.market_data.types import Candle
from core.price_action.structure import fair_value_gaps, order_blocks, swings
from core.scenario_engine.generator import _targets
from core.scoring.score import MIN_PUBLISHED_REWARD, target_component
from core.utils import price


def build_short_trade(last_price: float, atr: float | None, m15: list[Candle], m5: list[Candle]) -> dict:
    """A short-trade location is a nearby 15-minute zone. The 5-minute chart must reclaim it.

    The 1-minute chart is only for watching the approach and the trigger candle.
    It never creates the zone.
    """
    empty = _empty("No nearby 15-minute demand, supply, or fair value gap.")
    if atr is None or atr <= 0 or not m15:
        return empty
    zone, others = _nearby_zone(m15, last_price, float(atr))
    demand = _demand_under(m15, last_price, float(atr), m5)
    if zone is None and demand is None:
        return empty
    plan = _plan(zone, others, m5, last_price, float(atr)) if zone is not None else dict(empty)
    plan["demand"] = demand
    return plan


def _nearby_zone(candles: list[Candle], last_price: float, atr: float) -> tuple[dict | None, list[dict]]:
    points = swings(candles)
    blocks = order_blocks(candles, points, limit=4)
    gaps = fair_value_gaps(candles, limit=12)
    ranked = []
    for item in blocks + gaps:
        low = item.get("price_low")
        high = item.get("price_high")
        if low is None or high is None:
            continue
        low, high = float(min(low, high)), float(max(low, high))
        if high - low < 0.5:
            continue
        if low <= last_price <= high:
            distance = 0.0
        elif last_price > high:
            distance = last_price - high
        else:
            distance = low - last_price
        if distance > atr * 2:
            continue
        kind = item.get("type") or ""
        if kind == "bullish_order_block":
            name, basis, direction, rank = "M15 demand", "m15_demand", "bullish", 0
        elif kind == "bearish_order_block":
            name, basis, direction, rank = "M15 supply", "m15_supply", "bearish", 0
        elif kind == "bullish_fvg":
            name, basis, direction, rank = "M15 fair value gap", "m15_fvg", "bullish", 1
        elif kind == "bearish_fvg":
            name, basis, direction, rank = "M15 fair value gap", "m15_fvg", "bearish", 1
        else:
            continue
        ranked.append((distance, rank, {"name": name, "basis": basis, "direction": direction, "low": price(low), "high": price(high)}))
    if not ranked:
        return None, []
    ranked.sort(key=lambda item: (item[0], item[1]))
    chosen = ranked[0][2]
    others = []
    for _, _, item in ranked[1:]:
        level = item["high"] if chosen["direction"] == "bullish" else item["low"]
        others.append({"price": level, "label": item["name"]})
    return chosen, others


def _plan(zone: dict, others: list[dict], m5: list[Candle], last_price: float, atr: float) -> dict:
    """Score the 5-minute reclaim. One-minute candles are not an input and cannot publish a buy."""
    low, high = zone["low"], zone["high"]
    direction = zone["direction"]
    reclaimed, reclaim_time = _m5_reclaim(direction, m5, low, high)
    entry = price((low + high) / 2) or last_price
    buffer = round(max(atr * 0.35, 0.8), 2)
    stop = price(low - buffer) if direction == "bullish" else price(high + buffer)
    targets = []
    ratio = None
    if stop is not None:
        targets = _targets(direction, entry, stop, atr * 0.5, others, None, low, high)
        raw = next((item.get("risk_reward") for item in targets if item.get("name") == "TP2"), None)
        ratio = None if raw is None else float(raw)
    published = bool(reclaimed and ratio is not None and ratio >= MIN_PUBLISHED_REWARD)
    signal = ("BUY" if direction == "bullish" else "SELL") if published else "WAIT"
    if last_price < low:
        place = "below"
    elif last_price > high:
        place = "above"
    else:
        place = "inside"
    if not published and ratio is not None and ratio < MIN_PUBLISHED_REWARD:
        hide_reason = f"Plan hidden: reward is 1:{ratio:.2f}, under 1:2."
    elif not published and not reclaimed:
        hide_reason = "Plan hidden until a 5-minute candle closes back out of the 15-minute zone."
    elif not published:
        hide_reason = "Plan hidden: reward is unavailable."
    else:
        hide_reason = None
    return {
        "name": zone["name"],
        "basis": zone["basis"],
        "direction": direction,
        "zone": {"low": low, "high": high},
        "place": place,
        "reclaim": reclaimed,
        "reclaim_time": reclaim_time,
        "signal": signal,
        "reward_ratio": ratio,
        "score_note": target_component(ratio)["evidence"],
        "stop": stop if published else None,
        "targets": [item for item in targets if item.get("available")] if published else [],
        "hide_reason": hide_reason,
    }


def _demand_under(candles: list[Candle], last_price: float, atr: float, m5: list[Candle]) -> dict | None:
    """Nearest 15-minute demand, or bullish fair value gap, sitting under the current price."""
    ranked = []
    for item in _demand_candidates(candles):
        low, high = item["low"], item["high"]
        if high > last_price:
            continue
        distance = last_price - high
        if distance > atr * 3:
            continue
        ranked.append((distance, 0 if item["basis"] == "m15_demand" else 1, item))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1]))
    zone = ranked[0][2]
    others = [{"price": item[2]["high"], "label": item[2]["name"]} for item in ranked[1:]]
    plan = _plan(zone, others, m5, last_price, atr)
    plan["name"] = "M15 demand"
    return plan


def _demand_candidates(candles: list[Candle]) -> list[dict]:
    found = []
    for gap in fair_value_gaps(candles, limit=24):
        if gap.get("type") != "bullish_fvg":
            continue
        low, high = gap.get("price_low"), gap.get("price_high")
        if low is None or high is None or float(high) - float(low) < 0.5:
            continue
        found.append({"name": "M15 demand", "basis": "m15_fvg", "direction": "bullish", "low": price(low), "high": price(high)})
    recent = candles[-80:]
    for index, candle in enumerate(recent[:-1]):
        if candle.close >= candle.open:
            continue
        for later in recent[index + 1 : index + 8]:
            if later.close > candle.high and candle.high - candle.low >= 0.5:
                found.append({
                    "name": "M15 demand",
                    "basis": "m15_demand",
                    "direction": "bullish",
                    "low": price(candle.low),
                    "high": price(candle.high),
                })
                break
    return found


def _m5_reclaim(direction: str, candles: list[Candle], low: float, high: float) -> tuple[bool, int | None]:
    tagged = False
    for candle in candles[-12:]:
        if candle.low <= high and candle.high >= low:
            tagged = True
        if not tagged:
            continue
        stamp = int(candle.timestamp.timestamp())
        if direction == "bullish" and candle.close > high:
            return True, stamp
        if direction == "bearish" and candle.close < low:
            return True, stamp
    return False, None


def _empty(reason: str) -> dict:
    return {
        "name": None,
        "basis": None,
        "direction": None,
        "zone": None,
        "place": None,
        "reclaim": False,
        "reclaim_time": None,
        "signal": "WAIT",
        "reward_ratio": None,
        "score_note": reason,
        "stop": None,
        "targets": [],
        "hide_reason": reason,
        "demand": None,
    }
