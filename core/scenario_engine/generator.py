from __future__ import annotations

from core.market_data.types import Candle
from core.utils import price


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
) -> dict:
    if atr is None or atr <= 0:
        return _empty(direction, "ATR is unavailable, so no stop distance is proposed.")
    zone, basis = _select_zone(direction, last_price, atr, zones, swings, ema50)
    if zone is None:
        return _empty(direction, "No entry zone could be calculated.")
    low = price(min(zone["low"], zone["high"]))
    high = price(max(zone["low"], zone["high"]))
    entry = price((low + high) / 2)
    buffer = round(max(atr * 0.6, 0.5), 2)
    if direction == "bullish":
        swing_stop = min((point["price"] for point in swings if point["kind"] == "low" and point["price"] <= low), default=low)
        stop = price(min(low - buffer, swing_stop - round(atr * 0.25, 2)))
    else:
        swing_stop = max((point["price"] for point in swings if point["kind"] == "high" and point["price"] >= high), default=high)
        stop = price(max(high + buffer, swing_stop + round(atr * 0.25, 2)))
    if entry is None or stop is None:
        return _empty(direction, "Entry or stop could not be rounded.")
    if direction == "bullish" and stop >= low:
        stop = price(low - buffer)
    if direction == "bearish" and stop <= high:
        stop = price(high + buffer)
    targets = _targets(direction, entry, stop, atr, opposite_zones, spread)
    zone_status, distance, distance_atr = _placement(direction, last_price, low, high, stop, atr)
    confirmed, confirmation_detail = _confirmation(direction, candles, low, high)
    trigger = (
        f"M15 candle trades into {low:,.2f}–{high:,.2f} and closes back "
        + ("above the zone high." if direction == "bullish" else "below the zone low.")
    )
    invalidation = (
        f"The scenario is invalid if price trades through the stop reference {stop:,.2f}, "
        "which sits beyond the zone and an ATR buffer."
    )
    assumptions = [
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
        "stop": stop,
        "stop_rationale": (
            f"Beyond the {'support' if direction == 'bullish' else 'resistance'} zone by at least 0.6 ATR "
            f"({atr:.2f} ATR on the setup timeframe) and beyond the nearest swing used in the zone."
        ),
        "targets": targets,
        "trigger": trigger,
        "confirmation": confirmed,
        "confirmation_detail": confirmation_detail,
        "invalidation": invalidation,
        "distance_from_price": distance,
        "distance_atr": distance_atr,
        "zone_status": zone_status,
        "price_vs_zone": zone_status,
        "location_supports": location == ("discount" if direction == "bullish" else "premium"),
        "assumptions": assumptions,
        "active_claim": False,
    }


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


def _targets(direction, entry, stop, atr, opposite_zones, spread):
    risk = abs(entry - stop)
    minimum = max(atr * 0.3, risk * 0.4)
    levels = []
    for zone in opposite_zones:
        level = zone.get("price")
        if level is None:
            continue
        distance = level - entry if direction == "bullish" else entry - level
        if distance >= minimum:
            levels.append((level, zone.get("label", "Opposing level")))
    levels = sorted(levels, key=lambda item: item[0], reverse=direction == "bearish")
    unique = []
    for level, label in levels:
        if any(abs(level - existing) < atr * 0.2 for existing, _ in unique):
            continue
        unique.append((level, label))
    extensions = [1.5, 2.5, 4.0]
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
    return targets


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


def _confirmation(direction, candles: list[Candle], low: float, high: float) -> tuple[bool, str]:
    recent = candles[-8:]
    tagged = False
    for candle in recent:
        overlaps = candle.low <= high and candle.high >= low
        if overlaps:
            tagged = True
        if not tagged:
            continue
        if direction == "bullish" and candle.close > high:
            return True, "An M15 candle traded into the zone and a later M15 close finished above the zone high."
        if direction == "bearish" and candle.close < low:
            return True, "An M15 candle traded into the zone and a later M15 close finished below the zone low."
    return False, "No M15 reclaim close has completed after price traded into the zone."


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
