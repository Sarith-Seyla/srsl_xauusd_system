from __future__ import annotations

from core.market_data.types import Candle
from core.utils import ensure_utc, price


def swings(candles: list[Candle], left: int = 3, right: int = 3) -> list[dict]:
    """A swing high is the highest high in a left/right window. Swing lows mirror that rule.

    This is a pivot rule, not a claim about real resting orders.
    """
    found: list[dict] = []
    if len(candles) < left + right + 1:
        return found
    for index in range(left, len(candles) - right):
        high_window = [candles[pos].high for pos in range(index - left, index + right + 1)]
        low_window = [candles[pos].low for pos in range(index - left, index + right + 1)]
        if candles[index].high == max(high_window) and high_window.count(candles[index].high) == 1:
            found.append(_point(candles, index, "high"))
        if candles[index].low == min(low_window) and low_window.count(candles[index].low) == 1:
            found.append(_point(candles, index, "low"))
    return found


def _point(candles: list[Candle], index: int, kind: str) -> dict:
    candle = candles[index]
    return {
        "index": index,
        "kind": kind,
        "price": price(candle.high if kind == "high" else candle.low),
        "timestamp": ensure_utc(candle.timestamp).isoformat(),
        "method": f"Fractal pivot with 3 candles on each side ({kind}).",
        "quality": "candidate",
    }


def structure_label(points: list[dict]) -> dict:
    highs = [point for point in points if point["kind"] == "high"]
    lows = [point for point in points if point["kind"] == "low"]
    evidence = []
    if len(highs) < 2 or len(lows) < 2:
        return {"label": "insufficient", "evidence": ["Fewer than two swing highs and two swing lows."]}
    hh = highs[-1]["price"] > highs[-2]["price"]
    hl = lows[-1]["price"] > lows[-2]["price"]
    lh = highs[-1]["price"] < highs[-2]["price"]
    ll = lows[-1]["price"] < lows[-2]["price"]
    if hh and hl:
        label = "HH/HL"
        evidence.append("The last two swing highs and swing lows are both rising.")
    elif lh and ll:
        label = "LH/LL"
        evidence.append("The last two swing highs and swing lows are both falling.")
    else:
        label = "mixed"
        evidence.append("Swing highs and swing lows do not agree on direction.")
    evidence.append(
        f"Last swing high {highs[-1]['price']:,.2f} at {highs[-1]['timestamp']}; "
        f"previous {highs[-2]['price']:,.2f}."
    )
    evidence.append(
        f"Last swing low {lows[-1]['price']:,.2f} at {lows[-1]['timestamp']}; "
        f"previous {lows[-2]['price']:,.2f}."
    )
    return {"label": label, "evidence": evidence, "last_high": highs[-1], "last_low": lows[-1], "prev_high": highs[-2], "prev_low": lows[-2]}


def breaks(candles: list[Candle], points: list[dict], structure: dict) -> dict:
    """BOS and CHoCH are close-through-swing candidates.

    Bullish BOS: close above the latest swing high.
    Bullish CHoCH: close below the latest swing low while the swing structure is HH/HL.
    Bearish rules are mirrored. The source candle is included so the label can be audited.
    """
    result = {"bos": None, "choch": None, "definition": "Close beyond the latest relevant swing. Candidate only."}
    if "last_high" not in structure or "last_low" not in structure:
        return result
    last_high = structure["last_high"]
    last_low = structure["last_low"]
    label = structure["label"]
    for candle in reversed(candles[max(last_high["index"], last_low["index"]) + 1 :]):
        if label == "HH/HL" and candle.close > last_high["price"] and result["bos"] is None:
            result["bos"] = _break("bullish_bos", candle, last_high, "Close above the latest swing high.")
        if label == "LH/LL" and candle.close < last_low["price"] and result["bos"] is None:
            result["bos"] = _break("bearish_bos", candle, last_low, "Close below the latest swing low.")
        if label == "HH/HL" and candle.close < last_low["price"] and result["choch"] is None:
            result["choch"] = _break("bearish_choch", candle, last_low, "Close below the latest higher low. Character-change candidate.")
        if label == "LH/LL" and candle.close > last_high["price"] and result["choch"] is None:
            result["choch"] = _break("bullish_choch", candle, last_high, "Close above the latest lower high. Character-change candidate.")
        if result["bos"] and result["choch"]:
            break
    return result


def _break(kind: str, candle: Candle, swing: dict, method: str) -> dict:
    return {
        "kind": kind,
        "price": price(candle.close),
        "reference": swing["price"],
        "timestamp": ensure_utc(candle.timestamp).isoformat(),
        "method": method,
        "quality": "candidate",
        "source_swing_timestamp": swing["timestamp"],
    }


def fair_value_gaps(candles: list[Candle], limit: int = 3) -> list[dict]:
    """Three-candle gap. Bullish: candle 1 high < candle 3 low. Bearish is the mirror.

    These are price-delivery gaps from the candle rule, not confirmed institutional orders.
    """
    found = []
    for index in range(2, len(candles)):
        first, third = candles[index - 2], candles[index]
        if first.high < third.low:
            found.append(_gap("bullish_fvg", first, third, first.high, third.low))
        elif first.low > third.high:
            found.append(_gap("bearish_fvg", first, third, third.high, first.low))
    return found[-limit:]


def _gap(kind: str, first: Candle, third: Candle, low: float, high: float) -> dict:
    return {
        "type": kind,
        "price_low": price(min(low, high)),
        "price_high": price(max(low, high)),
        "timeframe": None,
        "label": "Bullish fair-value-gap candidate" if kind.startswith("bullish") else "Bearish fair-value-gap candidate",
        "method": "Three-candle imbalance: the first and third candle ranges do not overlap.",
        "quality": "candidate",
        "source_timestamps": [ensure_utc(first.timestamp).isoformat(), ensure_utc(third.timestamp).isoformat()],
    }


def order_blocks(candles: list[Candle], points: list[dict], limit: int = 2) -> list[dict]:
    """Last opposite candle before a close breaks the latest swing.

    Documented candidate rule only. It is not treated as a known resting order.
    """
    found = []
    structure = structure_label(points)
    if "last_high" not in structure:
        return found
    for kind, reference, bullish in (
        ("bullish_order_block", structure["last_high"]["price"], True),
        ("bearish_order_block", structure["last_low"]["price"], False),
    ):
        for index in range(len(candles) - 1, 1, -1):
            candle = candles[index]
            broke = candle.close > reference if bullish else candle.close < reference
            if not broke:
                continue
            for back in range(index - 1, max(0, index - 8), -1):
                previous = candles[back]
                opposite = previous.close < previous.open if bullish else previous.close > previous.open
                if opposite:
                    found.append(
                        {
                            "type": kind,
                            "price_low": price(previous.low),
                            "price_high": price(previous.high),
                            "label": "Bullish order-block candidate" if bullish else "Bearish order-block candidate",
                            "method": "Last opposite candle in the eight candles before a close through the latest swing.",
                            "quality": "candidate",
                            "source_timestamps": [ensure_utc(previous.timestamp).isoformat(), ensure_utc(candle.timestamp).isoformat()],
                        }
                    )
                    break
            break
        if len(found) >= limit:
            break
    return found[:limit]


def premium_discount(points: list[dict], last_price: float) -> dict:
    structure = structure_label(points)
    if "last_high" not in structure:
        return {"zone": "unknown", "position": None, "range_high": None, "range_low": None, "method": "Not enough swings."}
    high = structure["last_high"]["price"]
    low = structure["last_low"]["price"]
    if high == low:
        return {"zone": "equilibrium", "position": 0.5, "range_high": high, "range_low": low, "method": "Latest swing high equals swing low."}
    # Use the outer range of the latest swing pair regardless of which came first.
    range_high = max(high, low, structure["prev_high"]["price"], structure["prev_low"]["price"])
    range_low = min(high, low, structure["prev_high"]["price"], structure["prev_low"]["price"])
    if range_high == range_low:
        position = 0.5
    else:
        position = (last_price - range_low) / (range_high - range_low)
    if position > 0.62:
        zone = "premium"
    elif position < 0.38:
        zone = "discount"
    else:
        zone = "equilibrium"
    return {
        "zone": zone,
        "position": round(position, 3),
        "range_high": price(range_high),
        "range_low": price(range_low),
        "method": "Position of price inside the range of the last two swing highs and swing lows. 50% is equilibrium.",
    }
