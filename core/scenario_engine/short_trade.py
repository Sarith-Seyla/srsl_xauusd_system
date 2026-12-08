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
    demand_zone = _nearest(_demand_candidates(m15), last_price, float(atr), under=True)
    supply_zone = _nearest(_supply_candidates(m15), last_price, float(atr), under=False)
    if demand_zone and supply_zone and _overlaps_most(demand_zone, supply_zone):
        supply_zone = _nearest(_supply_candidates(m15), last_price, float(atr), under=False, blocked=demand_zone)
    if demand_zone is None and supply_zone is None:
        return empty
    if supply_zone is not None:
        plan = _plan(supply_zone, [], m5, last_price, float(atr))
    else:
        plan = dict(empty)
        plan["hide_reason"] = "No 15-minute supply above price."
        plan["name"] = None
        plan["zone"] = None
    plan["demand"] = _plan(demand_zone, [], m5, last_price, float(atr)) if demand_zone else None
    if plan["demand"] is not None:
        plan["demand"]["name"] = "M15 demand"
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


def _overlaps_most(left: dict, right: dict) -> bool:
    """True when the shared prices cover most of the smaller zone."""
    low = max(left["low"], right["low"])
    high = min(left["high"], right["high"])
    if high <= low:
        return False
    shared = high - low
    smaller = min(left["high"] - left["low"], right["high"] - right["low"])
    return smaller > 0 and shared / smaller >= 0.5


def _nearest(candidates: list[dict], last_price: float, atr: float, under: bool, blocked: dict | None = None) -> dict | None:
    ranked = []
    for item in candidates:
        low, high = item["low"], item["high"]
        if under and high > last_price:
            continue
        if not under and low < last_price:
            continue
        if blocked and _overlaps_most(item, blocked):
            continue
        distance = (last_price - high) if under else (low - last_price)
        if distance > atr * 3:
            continue
        ranked.append((distance, 0 if item["basis"] in {"m15_demand", "m15_supply"} else 1, item))
    if not ranked:
        return None
    ranked.sort(key=lambda row: (row[0], row[1]))
    return ranked[0][2]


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


def _supply_candidates(candles: list[Candle]) -> list[dict]:
    found = []
    for gap in fair_value_gaps(candles, limit=24):
        if gap.get("type") != "bearish_fvg":
            continue
        low, high = gap.get("price_low"), gap.get("price_high")
        if low is None or high is None or float(high) - float(low) < 0.5:
            continue
        found.append({"name": "M15 supply", "basis": "m15_supply", "direction": "bearish", "low": price(low), "high": price(high)})
    recent = candles[-80:]
    for index, candle in enumerate(recent[:-1]):
        if candle.close <= candle.open:
            continue
        for later in recent[index + 1 : index + 8]:
            if later.close < candle.low and candle.high - candle.low >= 0.5:
                found.append({
                    "name": "M15 supply",
                    "basis": "m15_supply",
                    "direction": "bearish",
                    "low": price(candle.low),
                    "high": price(candle.high),
                })
                break
    for block in order_blocks(candles, swings(candles), limit=4):
        if block.get("type") != "bearish_order_block":
            continue
        low, high = block.get("price_low"), block.get("price_high")
        if low is None or high is None:
            continue
        found.append({"name": "M15 supply", "basis": "m15_supply", "direction": "bearish", "low": price(low), "high": price(high)})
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
