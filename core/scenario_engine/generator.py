from __future__ import annotations

from datetime import timedelta

from core.market_data.types import Candle
from core.utils import ensure_utc, iso, price


def risk_reward(direction: str, entry: float, stop: float, target: float, spread: float | None = None) -> float | None:
    """Reward/risk from the displayed prices. Spread, when known, widens risk and reduces reward."""
    cost = spread or 0.0
    if direction == "bullish":
        risk = (entry - stop) + cost
        reward = (target - entry) - cost
    elif direction == "bearish":
        risk = (stop - entry) + cost
        reward = (entry - target) - cost
    else:
        return None
    if risk <= 0 or reward <= 0:
        return None
    return round(reward / risk, 2)


def build_scenario(
    *,
    direction: str,
    last_price: float,
    atr: float | None,
    zones: list[dict],
    opposite_zones: list[dict],
    swings: list[dict],
    ema50: float | None,
    candles: list[Candle],
    spread: float | None,
    location: str,
    h4: dict | None = None,
) -> dict:
    if atr is None or atr <= 0:
        return _empty(direction, "ATR is unavailable, so no stop distance is proposed.")
    zone, basis, refined = select_entry_zone(direction, last_price, atr, zones, swings, ema50, h4)
    if zone is None:
        return _empty(direction, "No entry zone could be calculated.")
    low = price(min(zone["low"], zone["high"]))
    high = price(max(zone["low"], zone["high"]))
    entry = price((low + high) / 2)
    buffer = round(max(atr * 0.6, 0.5), 2)
    if direction == "bullish":
        beyond = [point["price"] for point in swings if point["kind"] == "low" and point["price"] <= low]
        swing_stop = max(beyond) if beyond else low
        stop = price(min(low - buffer, swing_stop - round(atr * 0.25, 2)))
    else:
        beyond = [point["price"] for point in swings if point["kind"] == "high" and point["price"] >= high]
        swing_stop = min(beyond) if beyond else high
        stop = price(max(high + buffer, swing_stop + round(atr * 0.25, 2)))
    if entry is None or stop is None:
        return _empty(direction, "Entry or stop could not be rounded.")
    if direction == "bullish" and stop >= low:
        stop = price(low - buffer)
    if direction == "bearish" and stop <= high:
        stop = price(high + buffer)
    targets = _targets(direction, entry, stop, atr, opposite_zones, spread, low, high)
    zone_status, distance, distance_atr = _placement(direction, last_price, low, high, stop, atr)
    confirmed, confirmation_detail, confirmation_time = _confirmation(direction, candles, low, high)
    trigger = (
        f"M15 candle trades into {low:,.2f}–{high:,.2f} and closes back "
        + ("above the zone high." if direction == "bullish" else "below the zone low.")
    )
    invalidation = (
        f"The scenario is invalid if price trades through the stop reference {stop:,.2f}, "
        "which sits beyond the zone and an ATR buffer."
    )
    assumptions = [
        "The 1-hour chart sets the direction. A daily or 4-hour bias that opposes it keeps the scenario on wait.",
        "The entry zone prefers a 4-hour supply, demand, gap, or premium/discount array. The 15-minute chart refines that zone, or supplies the zone when none is close.",
        "The stop and the reclaim confirmation use the 15-minute chart.",
        "The entry reference is the midpoint of the zone, not a required fill price.",
        "The stop is an analytical invalidation reference, not a broker order.",
        "Targets are conditional on the scenario remaining valid.",
    ]
    if spread is None:
        assumptions.append("Spread is unavailable, so risk/reward does not include transaction costs.")
    else:
        assumptions.append(f"A spread of {spread:.2f} is included in risk and reward.")
    return {
        "direction": direction,
        "entry_zone": {"low": low, "high": high},
        "entry_reference": entry,
        "entry_basis": basis,
        "entry_refined": refined,
        "stop": stop,
        "stop_rationale": (
            f"M15 stop. ATR is {atr:.2f}. It sits 0.6 ATR beyond the zone and beyond the nearest M15 swing, "
            "so the distance matches a 15-minute trade."
        ),
        "targets": targets,
        "trigger": trigger,
        "confirmation": confirmed,
        "confirmation_detail": confirmation_detail,
        "confirmation_time": confirmation_time,
        "invalidation": invalidation,
        "distance_from_price": distance,
        "distance_atr": distance_atr,
        "zone_status": zone_status,
        "price_vs_zone": zone_status,
        "location_supports": location == ("discount" if direction == "bullish" else "premium"),
        "assumptions": assumptions,
        "active_claim": False,
    }


def select_entry_zone(direction, last_price, atr, zones, swings, ema50, h4):
    """Prefer a 4-hour supply, demand, gap, or premium/discount array. Otherwise use the 15-minute cluster."""
    pattern = _pattern_zone(direction, last_price, atr, h4 or {})
    if pattern:
        zone, basis = pattern
        refined = _refine_with_m15(direction, last_price, atr, zone, zones)
        if refined:
            return refined, basis, True
        return zone, basis, False
    array = _array_entry(direction, last_price, atr, h4 or {}, zones, swings)
    if array:
        return array[0], array[1], True
    zone, basis = _select_zone(direction, last_price, atr, zones, swings, ema50)
    return zone, basis, False


def _pattern_zone(direction, last_price, atr, h4):
    if direction == "bullish":
        kinds = (("order_blocks", "bullish_order_block", "h4_demand"), ("fvgs", "bullish_fvg", "h4_fvg"))
    else:
        kinds = (("order_blocks", "bearish_order_block", "h4_supply"), ("fvgs", "bearish_fvg", "h4_fvg"))
    best = None
    for key, kind, basis in kinds:
        for item in h4.get(key) or []:
            if item.get("type") != kind:
                continue
            low, high = item.get("price_low"), item.get("price_high")
            if low is None or high is None:
                continue
            zone = {"low": min(low, high), "high": max(low, high)}
            if not _on_pullback_side(direction, last_price, atr, zone):
                continue
            distance = _zone_distance(last_price, zone)
            if distance > atr * 3:
                continue
            if best is None or distance < best[0]:
                best = (distance, zone, basis)
        if best is not None and key == "order_blocks":
            break
    if best is None:
        return None
    return best[1], best[2]


def _array_entry(direction, last_price, atr, h4, zones, swings):
    place = h4.get("premium") or {}
    range_low, range_high = place.get("range_low"), place.get("range_high")
    if range_low is None or range_high is None or range_high <= range_low:
        return None
    equilibrium = (range_low + range_high) / 2
    if direction == "bullish":
        array = {"low": range_low, "high": equilibrium}
        basis = "h4_discount"
    else:
        array = {"low": equilibrium, "high": range_high}
        basis = "h4_premium"
    inside = [zone for zone in zones if _inside_array(direction, last_price, atr, array, zone.get("price"))]
    if inside:
        zone, inner = _select_zone(direction, last_price, atr, inside, [], None)
        if inner != "atr_fallback":
            return zone, basis
    kind = "low" if direction == "bullish" else "high"
    points = [
        point for point in swings
        if point.get("kind") == kind and _inside_array(direction, last_price, atr, array, point.get("price"))
    ]
    if not points:
        return None
    point = sorted(points, key=lambda item: abs(item["price"] - last_price))[0]
    pad = atr * 0.15
    return {"low": point["price"] - pad, "high": point["price"] + pad}, basis


def _inside_array(direction, last_price, atr, array, level) -> bool:
    if level is None or not (array["low"] <= level <= array["high"]):
        return False
    if direction == "bullish":
        return level <= last_price + atr * 0.15
    return level >= last_price - atr * 0.15


def _refine_with_m15(direction, last_price, atr, h4_zone, zones):
    overlaps = []
    for zone in zones:
        point = zone.get("price")
        low = zone.get("price_low", point)
        high = zone.get("price_high", point)
        if low is None or high is None:
            continue
        low, high = min(low, high), max(low, high)
        overlap_low = max(low, h4_zone["low"])
        overlap_high = min(high, h4_zone["high"])
        if overlap_high - overlap_low <= 0:
            continue
        mid = (overlap_low + overlap_high) / 2
        if direction == "bullish" and mid > last_price + atr * 0.15:
            continue
        if direction == "bearish" and mid < last_price - atr * 0.15:
            continue
        overlaps.append({"low": overlap_low, "high": overlap_high, "mid": mid})
    if not overlaps:
        return None
    chosen = sorted(overlaps, key=lambda item: abs(item["mid"] - last_price))[0]
    if chosen["high"] - chosen["low"] < atr * 0.1:
        pad = atr * 0.15
        return {"low": chosen["mid"] - pad, "high": chosen["mid"] + pad}
    return {"low": chosen["low"], "high": chosen["high"]}


def _on_pullback_side(direction, last_price, atr, zone) -> bool:
    slack = atr * 0.15
    if zone["low"] <= last_price <= zone["high"]:
        return True
    if direction == "bullish":
        return zone["high"] <= last_price + slack
    return zone["low"] >= last_price - slack


def _zone_distance(last_price, zone) -> float:
    if zone["low"] <= last_price <= zone["high"]:
        return 0.0
    if last_price > zone["high"]:
        return last_price - zone["high"]
    return zone["low"] - last_price


def _select_zone(direction, last_price, atr, zones, swings, ema50):
    bound_ok = (lambda zone: zone.get("price", 0) <= last_price + atr * 0.15) if direction == "bullish" else (
        lambda zone: zone.get("price", 0) >= last_price - atr * 0.15
    )
    candidates = [zone for zone in zones if bound_ok(zone)]
    if candidates:
        chosen = sorted(candidates, key=lambda zone: abs(zone["price"] - last_price))[0]
        low = chosen.get("price_low", chosen["price"])
        high = chosen.get("price_high", chosen["price"])
        if abs(high - low) < atr * 0.1:
            pad = atr * 0.15
            low, high = chosen["price"] - pad, chosen["price"] + pad
        basis = "support_cluster" if direction == "bullish" else "resistance_cluster"
        return {"low": low, "high": high}, basis
    kind = "low" if direction == "bullish" else "high"
    swings_ok = [
        point for point in swings
        if point["kind"] == kind and ((point["price"] <= last_price) if direction == "bullish" else point["price"] >= last_price)
    ]
    if swings_ok:
        point = sorted(swings_ok, key=lambda item: abs(item["price"] - last_price))[0]
        pad = atr * 0.15
        return {"low": point["price"] - pad, "high": point["price"] + pad}, "swing"
    if ema50 is not None and ((ema50 <= last_price) if direction == "bullish" else ema50 >= last_price):
        pad = atr * 0.15
        return {"low": ema50 - pad, "high": ema50 + pad}, "ema"
    anchor = last_price - atr * 0.8 if direction == "bullish" else last_price + atr * 0.8
    pad = atr * 0.15
    return {"low": anchor - pad, "high": anchor + pad}, "atr_fallback"


def _targets(direction, entry, stop, atr, opposite_zones, spread, zone_low, zone_high):
    risk = abs(entry - stop)
    minimum = max(atr * 0.3, risk * 0.4)
    maximum = max(atr * 4, risk * 2)
    levels = []
    for zone in opposite_zones:
        level = zone.get("price")
        if level is None:
            continue
        if direction == "bullish" and level <= zone_high:
            continue
        if direction == "bearish" and level >= zone_low:
            continue
        distance = level - entry if direction == "bullish" else entry - level
        if minimum <= distance <= maximum:
            levels.append((level, zone.get("label", "Opposing level")))
    levels = sorted(levels, key=lambda item: item[0], reverse=direction == "bearish")
    unique = []
    for level, label in levels:
        if any(abs(level - existing) < atr * 0.2 for existing, _ in unique):
            continue
        unique.append((level, label))
    extensions = [1.0, 1.5, 2.0]
    names = ("TP1", "TP2", "TP3")
    targets = []
    for index, name in enumerate(names):
        if index < len(unique):
            level, label = unique[index]
            rationale = f"Nearest remaining opposing level: {label}."
            method = "structure"
        else:
            multiple = extensions[index]
            level = entry + risk * multiple if direction == "bullish" else entry - risk * multiple
            if direction == "bullish" and level <= zone_high:
                level = zone_high + atr * 0.3
            if direction == "bearish" and level >= zone_low:
                level = zone_low - atr * 0.3
            rationale = f"No further opposing level. {multiple:.1f}R ATR/structure extension from the entry reference."
            method = "extension"
        level = price(level)
        rr = None if level is None else risk_reward(direction, entry, stop, level, spread)
        available = level is not None and rr is not None
        targets.append(
            {
                "name": name,
                "price": level if available else None,
                "rationale": rationale if available else "Target omitted because reward does not exceed cost.",
                "risk_reward": rr if available else None,
                "distance": None if not available else round(abs(level - entry), 2),
                "available": available,
                "method": method if available else "unavailable",
            }
        )
    ready = [target for target in targets if target["available"] and target["distance"] is not None]
    ready.sort(key=lambda target: target["distance"])
    for index, target in enumerate(ready):
        target["name"] = names[index]
    return ready + [target for target in targets if target not in ready]


def estimate_entry_match(direction: str, last_price: float, zone: dict | None, candles: list[Candle], now) -> dict:
    """Clock time for a zone touch if the last 15-minute closes keep the same pace.

    The pace is not a forecast. A flat or opposite pace has no match time.
    """
    empty = {"status": "unavailable", "eta": None, "minutes": None, "detail": "No entry zone, so there is no match time."}
    if direction not in ("bullish", "bearish") or not zone:
        return empty
    low, high = float(zone["low"]), float(zone["high"])
    if low <= last_price <= high:
        return {
            "status": "inside",
            "eta": iso(now),
            "minutes": 0,
            "detail": "Price is inside the entry zone.",
        }
    if last_price > high:
        gap = last_price - high
        toward = -1.0
    else:
        gap = low - last_price
        toward = 1.0
    window = list(candles)[-8:]
    if len(window) < 4:
        return {**empty, "detail": "Not enough 15-minute closes to estimate a match time."}
    start, end = window[0], window[-1]
    span = (ensure_utc(end.timestamp) - ensure_utc(start.timestamp)).total_seconds() / 60
    if span <= 0:
        return {**empty, "detail": "The 15-minute clock is not usable, so there is no match time."}
    pace = (end.close - start.close) / span
    toward_pace = pace * toward
    if toward_pace <= 0:
        return {
            **empty,
            "detail": "The last 15-minute closes are not moving toward the entry zone, so there is no match time.",
        }
    minutes = gap / toward_pace
    if minutes > 360:
        return {
            **empty,
            "detail": "At the recent 15-minute pace the zone is more than 6 hours away, so no clock time is shown.",
        }
    eta = ensure_utc(now) + timedelta(minutes=minutes)
    rounded = max(1, int(round(minutes)))
    return {
        "status": "estimated",
        "eta": iso(eta),
        "minutes": rounded,
        "detail": f"About {rounded} minutes if the last 15-minute pace continues. This is not a forecast.",
    }


def _placement(direction, last_price, low, high, stop, atr):
    if direction == "bullish" and last_price < stop:
        return "beyond_invalidation", round(stop - last_price, 2), round((stop - last_price) / atr, 2)
    if direction == "bearish" and last_price > stop:
        return "beyond_invalidation", round(last_price - stop, 2), round((last_price - stop) / atr, 2)
    if low <= last_price <= high:
        return "inside", 0.0, 0.0
    if direction == "bullish":
        if last_price > high:
            distance = last_price - high
            status = "extended" if distance > 1.5 * atr else "approaching"
            return status, round(distance, 2), round(distance / atr, 2)
        return "beyond_invalidation", round(low - last_price, 2), round((low - last_price) / atr, 2)
    if last_price < low:
        distance = low - last_price
        status = "extended" if distance > 1.5 * atr else "approaching"
        return status, round(distance, 2), round(distance / atr, 2)
    return "beyond_invalidation", round(last_price - high, 2), round((last_price - high) / atr, 2)


def _confirmation(direction, candles: list[Candle], low: float, high: float) -> tuple[bool, str, int | None]:
    recent = candles[-8:]
    tagged = False
    for candle in recent:
        overlaps = candle.low <= high and candle.high >= low
        if overlaps:
            tagged = True
        if not tagged:
            continue
        stamp = int(candle.timestamp.timestamp())
        if direction == "bullish" and candle.close > high:
            return True, "An M15 candle traded into the zone and a later M15 close finished above the zone high.", stamp
        if direction == "bearish" and candle.close < low:
            return True, "An M15 candle traded into the zone and a later M15 close finished below the zone low.", stamp
    return False, "No M15 reclaim close has completed after price traded into the zone.", None


def _empty(direction: str, reason: str) -> dict:
    return {
        "direction": direction,
        "entry_zone": None,
        "entry_reference": None,
        "entry_basis": None,
        "stop": None,
        "stop_rationale": reason,
        "targets": [
            {"name": name, "price": None, "rationale": reason, "risk_reward": None, "distance": None, "available": False, "method": "unavailable"}
            for name in ("TP1", "TP2", "TP3")
        ],
        "trigger": reason,
        "confirmation": False,
        "confirmation_detail": reason,
        "confirmation_time": None,
        "invalidation": reason,
        "distance_from_price": None,
        "distance_atr": None,
        "zone_status": "unavailable",
        "price_vs_zone": "unavailable",
        "location_supports": False,
        "assumptions": [reason],
        "active_claim": False,
    }


def neutral_scenario(regime: str) -> dict:
    return {
        "direction": "neutral",
        "conditions": (
            "Neutral while higher timeframes disagree, structure is mixed, or the regime is ranging. "
            f"Current regime label: {regime}."
        )
    }
