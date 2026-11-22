from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.market_data.types import Candle
from core.utils import ensure_utc, price


def cluster_levels(points: list[dict], tolerance: float, kind: str) -> list[dict]:
    selected = [point for point in points if point["kind"] == kind]
    if not selected:
        return []
    ordered = sorted(selected, key=lambda point: point["price"])
    groups: list[list[dict]] = [[ordered[0]]]
    for point in ordered[1:]:
        mean = sum(item["price"] for item in groups[-1]) / len(groups[-1])
        if abs(point["price"] - mean) <= tolerance:
            groups[-1].append(point)
        else:
            groups.append([point])
    zones = []
    for group in groups:
        low = min(item["price"] for item in group)
        high = max(item["price"] for item in group)
        zones.append(
            {
                "type": "support" if kind == "low" else "resistance",
                "price": price(sum(item["price"] for item in group) / len(group)),
                "price_low": price(low),
                "price_high": price(high),
                "touches": len(group),
                "strength": len(group),
                "label": f"{'Support' if kind == 'low' else 'Resistance'} cluster, {len(group)} swing touch(es)",
                "method": f"Swing {kind}s within {tolerance:.2f} of each other are one zone.",
                "quality": "rule",
                "source_timestamps": [item["timestamp"] for item in group[-3:]],
                "timeframe": None,
            }
        )
    zones.sort(key=lambda zone: zone["strength"], reverse=True)
    return zones


def equal_extremes(points: list[dict], tolerance: float) -> list[dict]:
    levels = []
    for kind, label in (("high", "Equal highs"), ("low", "Equal lows")):
        selected = [point for point in points if point["kind"] == kind]
        used = set()
        for left in range(len(selected)):
            if left in used:
                continue
            matches = [selected[left]]
            for right in range(left + 1, len(selected)):
                if abs(selected[right]["price"] - selected[left]["price"]) <= tolerance:
                    matches.append(selected[right])
                    used.add(right)
            if len(matches) >= 2:
                levels.append(
                    {
                        "type": "equal_highs" if kind == "high" else "equal_lows",
                        "price": price(sum(item["price"] for item in matches) / len(matches)),
                        "label": f"{label} ({len(matches)} swings)",
                        "method": f"Two or more swing {kind}s within {tolerance:.2f}. Liquidity-pool candidate, not a confirmed order.",
                        "quality": "candidate",
                        "touches": len(matches),
                        "source_timestamps": [item["timestamp"] for item in matches[:4]],
                        "timeframe": None,
                    }
                )
    return levels[:6]


def prior_levels(daily: list[Candle]) -> list[dict]:
    levels = []
    if len(daily) >= 2:
        previous = daily[-2]
        levels.append(_prior("pdh", previous.high, "Previous day high", previous.timestamp, "High of the prior completed daily candle."))
        levels.append(_prior("pdl", previous.low, "Previous day low", previous.timestamp, "Low of the prior completed daily candle."))
    weeks: dict[tuple, list[Candle]] = {}
    for candle in daily:
        stamp = ensure_utc(candle.timestamp)
        weeks.setdefault((stamp.isocalendar().year, stamp.isocalendar().week), []).append(candle)
    keys = sorted(weeks)
    if len(keys) >= 2:
        week = weeks[keys[-2]]
        levels.append(_prior("pwh", max(item.high for item in week), "Previous week high", week[-1].timestamp, "Highest high of the prior ISO week."))
        levels.append(_prior("pwl", min(item.low for item in week), "Previous week low", week[-1].timestamp, "Lowest low of the prior ISO week."))
    return levels


def _prior(kind: str, value: float, label: str, timestamp: datetime, method: str) -> dict:
    return {
        "type": kind,
        "price": price(value),
        "label": label,
        "method": method,
        "quality": "rule",
        "timeframe": "D1",
        "source_timestamps": [ensure_utc(timestamp).isoformat()],
    }


def psychological(last_price: float) -> list[dict]:
    base = int(last_price // 10) * 10
    levels = []
    for level in (base - 10, base, base + 10, int(last_price // 50) * 50, int(last_price // 50) * 50 + 50):
        levels.append(
            {
                "type": "psychological",
                "price": float(level),
                "label": f"Round number {level:,.0f}",
                "method": "Nearest multiples of 10 and 50.",
                "quality": "rule",
                "timeframe": None,
                "source_timestamps": [],
            }
        )
    unique = []
    seen = set()
    for level in levels:
        if level["price"] in seen:
            continue
        seen.add(level["price"])
        unique.append(level)
    return unique


def rank_zones(zones: list[dict], last_price: float, side: str, limit: int = 4) -> list[dict]:
    picked = []
    for zone in zones:
        midpoint = zone.get("price")
        if midpoint is None:
            continue
        if side == "support" and midpoint <= last_price:
            picked.append(zone)
        if side == "resistance" and midpoint >= last_price:
            picked.append(zone)
    picked.sort(key=lambda zone: (abs(zone["price"] - last_price), -zone.get("strength", 1)))
    return picked[:limit]
