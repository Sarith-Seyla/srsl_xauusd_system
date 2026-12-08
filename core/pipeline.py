from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta

from core.data_quality.checks import assess
from core.features.indicators import adx, atr, bollinger, ema, last, macd, rsi, slope
from core.levels.zones import cluster_levels, equal_extremes, prior_levels, psychological, rank_zones
from core.market_data.types import Candle, Quote
from core.price_action.structure import breaks, fair_value_gaps, order_blocks, premium_discount, structure_label, swings
from core.regime_detection import classify_regime
from core.scenario_engine.generator import build_scenario, estimate_entry_match, neutral_scenario, risk_reward
from core.scenario_engine.short_trade import build_short_trade
from core.scoring.score import (
    confirmation_component,
    decide_state,
    higher_timeframe,
    timeframe_conflict,
    liquidity_component,
    macro_component,
    score_label,
    structure_component,
    apply_scored_reward,
    hide_unpublished_plan,
    target_component,
    volatility_component,
)
from core.sessions.sessions import session_context
from core.technical_analysis.trend import bias_from_indicators
from core.utils import ensure_utc, iso, num, price
from core.version import DISCLAIMER, FEATURE_VERSION, RULES_MODEL_ID, SCENARIO_VERSION, SCORE_DISCLAIMER, SCORE_VERSION

logger = logging.getLogger(__name__)

REQUIRED = ("D1", "H4", "H1", "M15")


def analyze(bundle: dict) -> dict:
    now: datetime = bundle["now"]
    quote: Quote = bundle["quote"]
    raw = bundle["candles"]
    checked = {}
    for timeframe in ("D1", "H4", "H1", "M15", "M5"):
        if timeframe not in raw and timeframe == "M5":
            continue
        checked[timeframe] = assess(raw.get(timeframe, []), timeframe, now)
    hard = [checked[tf] for tf in REQUIRED]
    if any(item["status"] == "incomplete" for item in hard):
        data_status = "incomplete"
    elif any(item["status"] == "stale" for item in hard):
        data_status = "stale"
    else:
        data_status = "valid"
    notes = [note for item in checked.values() for note in item["notes"]]
    issues = [issue for item in checked.values() for issue in item["issues"]]
    if bundle.get("warnings"):
        notes.extend(bundle["warnings"])

    views = {}
    computed = {}
    for timeframe, item in checked.items():
        if timeframe == "M5" and item["bars"] < 50:
            continue
        snapshot = _timeframe_snapshot(timeframe, item["candles"])
        computed[timeframe] = snapshot
        views[timeframe] = {
            "bias": snapshot["bias"],
            "strength": snapshot["strength"],
            "structure": snapshot["structure_label"],
            "evidence": snapshot["evidence"],
            "indicators": snapshot["indicators"],
        }

    h1 = computed.get("H1", {})
    h4 = computed.get("H4", {})
    m15 = computed.get("M15", {})
    d1 = computed.get("D1", {})
    atr_value = h1.get("atr") or m15.get("atr")
    last_price = price(quote.last)
    d1_bias = d1.get("bias", "neutral")
    h4_bias = h4.get("bias", "neutral")
    h1_bias = h1.get("bias", "neutral")
    # The 1-hour chart sets the trade. Daily and 4-hour block it when they oppose that direction.
    primary = h1_bias if h1_bias in ("bullish", "bearish") else "neutral"
    conflict, conflict_reason = timeframe_conflict(primary, d1_bias, h4_bias)

    session = session_context(checked.get("M15", {}).get("candles", []), now)
    h1_swings = h1.get("swings", [])
    trade_atr = m15.get("atr") or atr_value
    trade_swings = m15.get("swings") or h1_swings
    trade_tolerance = (trade_atr or 1) * 0.25
    trade_supports = cluster_levels(trade_swings, trade_tolerance, "low")
    trade_resistances = cluster_levels(trade_swings, trade_tolerance, "high")
    tolerance = (atr_value or 1) * 0.25
    supports = cluster_levels(h1_swings, tolerance, "low")
    resistances = cluster_levels(h1_swings, tolerance, "high")
    levels = []
    for zone in rank_zones(supports, last_price, "support") + rank_zones(resistances, last_price, "resistance"):
        zone = dict(zone)
        zone["timeframe"] = "H1"
        levels.append(zone)
    levels.extend(prior_levels(checked.get("D1", {}).get("candles", [])))
    levels.extend(session["levels"])
    levels.extend(equal_extremes(h1_swings, tolerance))
    levels.extend(psychological(last_price))
    for pattern in h1.get("fvgs", []) + h1.get("order_blocks", []):
        pattern = dict(pattern)
        pattern["timeframe"] = "H1"
        levels.append(pattern)
    for pattern in h4.get("fvgs", []) + h4.get("order_blocks", []):
        pattern = dict(pattern)
        pattern["timeframe"] = "H4"
        levels.append(pattern)

    events = bundle.get("events") or []
    blackout = int(bundle.get("blackout_minutes") or 60)
    event_soon, upcoming, macro = _macro(events, now, blackout, checked.get("M15", {}).get("candles", []), bundle)
    regime = classify_regime(h1, h1.get("atr_history"), event_soon)
    location = (h4.get("premium") or {}).get("zone", "unknown")
    bullish = build_scenario(
        direction="bullish",
        last_price=last_price,
        atr=trade_atr,
        zones=trade_supports,
        opposite_zones=trade_resistances,
        swings=trade_swings,
        ema50=m15.get("ema50"),
        candles=checked.get("M15", {}).get("candles", []),
        spread=quote.spread,
        location=location,
        h4=h4,
    )
    bearish = build_scenario(
        direction="bearish",
        last_price=last_price,
        atr=trade_atr,
        zones=trade_resistances,
        opposite_zones=trade_supports,
        swings=trade_swings,
        ema50=m15.get("ema50"),
        candles=checked.get("M15", {}).get("candles", []),
        spread=quote.spread,
        location=location,
        h4=h4,
    )
    chosen = bullish if primary == "bullish" else bearish if primary == "bearish" else bullish
    alternative = bearish if primary == "bullish" else bullish if primary == "bearish" else bearish
    tp2 = next((target for target in chosen["targets"] if target["name"] == "TP2"), None)
    rr_tp2 = None if not tp2 else tp2.get("risk_reward")
    near_level = _near_confluence(chosen, levels, atr_value or 1)
    components = [
        higher_timeframe(h1_bias, d1_bias, h4_bias),
        structure_component(primary, h1.get("structure_label", "insufficient")),
        liquidity_component(chosen.get("entry_basis") or "", bool(chosen.get("location_supports")), near_level),
        confirmation_component(bool(chosen.get("confirmation")), chosen.get("zone_status") == "inside"),
        macro_component(macro["status"], event_soon),
        volatility_component(regime["label"]),
        target_component(rr_tp2),
    ]
    total = sum(item["score"] for item in components)
    state, state_reason = decide_state(
        data_status=data_status,
        conflict=conflict,
        direction=primary,
        score=total,
        event_soon=event_soon,
        zone_status=chosen.get("zone_status") or "unavailable",
        distance_atr=chosen.get("distance_atr"),
        confirmed=bool(chosen.get("confirmation")),
        rr_tp2=rr_tp2,
        conflict_reason=conflict_reason,
    )
    if primary == "neutral":
        direction = "neutral"
    else:
        direction = primary
    support_evidence, counter = _evidence(
        primary, views, regime, chosen, event_soon, quote.spread, conflict, data_status, conflict_reason
    )
    recommendation = {
        "state": state,
        "state_reason": state_reason,
        "direction": direction,
        "h1_bias": h1_bias,
        "zone_status": chosen.get("zone_status"),
        "score": total,
        "score_label": score_label(total),
        "components": components,
        "disclaimer": SCORE_DISCLAIMER,
        "entry_zone": chosen["entry_zone"] if direction in ("bullish", "bearish") else None,
        "entry_reference": chosen["entry_reference"] if direction in ("bullish", "bearish") else None,
        "stop_reference": chosen["stop"] if direction in ("bullish", "bearish") else None,
        "stop_rationale": chosen["stop_rationale"],
        "targets": chosen["targets"] if direction in ("bullish", "bearish") else [],
        "risk_reward": [
            {"target": target["name"], "ratio": target["risk_reward"]}
            for target in chosen["targets"]
            if direction in ("bullish", "bearish")
        ],
        "confirmation": [chosen["confirmation_detail"]] if direction in ("bullish", "bearish") else [],
        "supporting_evidence": support_evidence,
        "counter_evidence": counter,
        "invalidation": [chosen["invalidation"]] if direction in ("bullish", "bearish") else [],
        "uncertainty": _uncertainty(data_status, quote.spread, macro["status"], regime["label"]),
        "trigger": chosen["trigger"] if direction in ("bullish", "bearish") else "No primary trigger while direction is neutral.",
        "htf_conflict": conflict,
        "htf_conflict_reason": conflict_reason,
        "entry_match": estimate_entry_match(
            direction,
            last_price,
            chosen["entry_zone"] if direction in ("bullish", "bearish") else None,
            checked.get("M15", {}).get("candles", []),
            quote.timestamp,
        ),
    }
    apply_scored_reward(recommendation)
    state, state_reason = decide_state(
        data_status=data_status,
        conflict=conflict,
        direction=primary,
        score=recommendation["score"],
        event_soon=event_soon,
        zone_status=chosen.get("zone_status") or "unavailable",
        distance_atr=chosen.get("distance_atr"),
        confirmed=bool(chosen.get("confirmation")),
        rr_tp2=recommendation.get("reward_ratio"),
        conflict_reason=conflict_reason,
    )
    recommendation["state"] = state
    recommendation["state_reason"] = state_reason
    hide_unpublished_plan(recommendation)
    fingerprint = _fingerprint(checked, quote)
    report = {
        "instrument": "XAUUSD",
        "timestamp": iso(now),
        "display_timezone": bundle.get("display_timezone", "Asia/Phnom_Penh"),
        "data_status": data_status,
        "data_notes": notes,
        "data_issues": issues,
        "sources": bundle.get("sources") or [],
        "quote": _quote_view(quote),
        "session": {key: value for key, value in session.items() if key != "levels"},
        "regime": regime,
        "timeframes": views,
        "levels": levels,
        "macro": macro,
        "scenarios": {"bullish": bullish, "bearish": bearish, "neutral": neutral_scenario(regime["label"])},
        "recommendation": recommendation,
        "alternative": {
            "direction": alternative["direction"],
            "trigger": alternative["trigger"],
            "entry_zone": alternative["entry_zone"],
            "stop": alternative["stop"],
            "targets": alternative["targets"],
            "invalidation": alternative["invalidation"],
        },
        "assumptions": chosen.get("assumptions", []),
        "chart_read": _chart_read(direction, h1, h4, checked.get("M15", {}).get("candles", []), chosen, conflict),
        "short_trade": build_short_trade(
            last_price,
            trade_atr,
            checked.get("M15", {}).get("candles", []),
            checked.get("M5", {}).get("candles", []) or raw.get("M5", []),
        ),
        "versions": {
            "features": FEATURE_VERSION,
            "score": SCORE_VERSION,
            "scenario": SCENARIO_VERSION,
            "rules_model": RULES_MODEL_ID,
            "input_fingerprint": fingerprint,
        },
        "disclaimer": DISCLAIMER,
        "explanation_source": "template",
        "summary": "",
        "snapshot_id": None,
    }
    from core.ai_orchestrator.explainer import explain

    report["summary"] = explain(report, bundle.get("llm"))
    _validate(report)
    logger.info("analysis state=%s score=%s status=%s", state, total, data_status)
    return report


def _timeframe_snapshot(timeframe: str, candles: list[Candle]) -> dict:
    if not candles:
        return {
            "bias": "neutral",
            "strength": "unknown",
            "structure_label": "insufficient",
            "evidence": [f"{timeframe} has no candles."],
            "indicators": {},
            "swings": [],
            "atr": None,
            "atr_history": [],
            "ema50": None,
            "adx": None,
            "plus_di": None,
            "minus_di": None,
            "fvgs": [],
            "order_blocks": [],
            "premium": {},
        }
    closes = [candle.close for candle in candles]
    highs = [candle.high for candle in candles]
    lows = [candle.low for candle in candles]
    ema20_s = ema(closes, 20)
    ema50_s = ema(closes, 50)
    ema100_s = ema(closes, 100)
    ema200_s = ema(closes, 200)
    rsi_s = rsi(closes)
    macd_line, macd_signal, macd_hist = macd(closes)
    atr_s = atr(highs, lows, closes)
    adx_s, plus_s, minus_s = adx(highs, lows, closes)
    bb_mid, bb_upper, bb_lower = bollinger(closes)
    points = swings(candles)
    structure = structure_label(points)
    bias = bias_from_indicators(closes[-1], last(ema20_s), last(ema50_s), last(ema200_s), slope(ema20_s), structure["label"])
    break_info = breaks(candles, points, structure)
    indicators = {
        "close": price(closes[-1]),
        "ema20": price(last(ema20_s)),
        "ema50": price(last(ema50_s)),
        "ema100": price(last(ema100_s)),
        "ema200": price(last(ema200_s)),
        "rsi14": _round(last(rsi_s), 2),
        "macd": _round(last(macd_line), 3),
        "macd_signal": _round(last(macd_signal), 3),
        "macd_histogram": _round(last(macd_hist), 3),
        "atr14": _round(last(atr_s), 3),
        "adx14": _round(last(adx_s), 2),
        "plus_di": _round(last(plus_s), 2),
        "minus_di": _round(last(minus_s), 2),
        "bb_mid": price(last(bb_mid)),
        "bb_upper": price(last(bb_upper)),
        "bb_lower": price(last(bb_lower)),
    }
    evidence = list(bias["evidence"])
    if break_info.get("bos"):
        evidence.append(f"Latest BOS candidate: {break_info['bos']['kind']} at {break_info['bos']['timestamp']}.")
    if break_info.get("choch"):
        evidence.append(f"Latest CHoCH candidate: {break_info['choch']['kind']} at {break_info['choch']['timestamp']}.")
    return {
        "bias": bias["bias"],
        "strength": bias["strength"],
        "structure_label": structure["label"],
        "evidence": evidence + structure["evidence"],
        "indicators": indicators,
        "swings": points[-12:],
        "structure": structure,
        "breaks": break_info,
        "atr": last(atr_s),
        "atr_history": [num(value) for value in atr_s[-120:] if num(value) is not None],
        "ema50": last(ema50_s),
        "adx": last(adx_s),
        "plus_di": last(plus_s),
        "minus_di": last(minus_s),
        "fvgs": fair_value_gaps(candles),
        "order_blocks": order_blocks(candles, points),
        "premium": premium_discount(points, closes[-1]),
    }


def _macro(events: list[dict], now: datetime, blackout: int, m15: list[Candle], bundle: dict) -> tuple[bool, list, dict]:
    status = bundle.get("calendar_status", "unavailable")
    soon = False
    prepared = []
    for event in events:
        when = event.get("time")
        if isinstance(when, str):
            when = datetime.fromisoformat(when)
        if when is None:
            continue
        when = ensure_utc(when)
        delta = when - ensure_utc(now)
        high = event.get("impact") == "high" and event.get("currency") in {"USD", "ALL"}
        if high and timedelta(0) <= delta <= timedelta(minutes=blackout):
            soon = True
        observed = None
        if when <= ensure_utc(now):
            observed = _observed_move(m15, when)
        prepared.append(
            {
                "name": event.get("name"),
                "currency": event.get("currency"),
                "impact": event.get("impact"),
                "time": when.isoformat(),
                "forecast": event.get("forecast"),
                "previous": event.get("previous"),
                "actual": event.get("actual"),
                "countdown_minutes": int(delta.total_seconds() // 60),
                "observed_price_change": observed,
                "source": event.get("source"),
                "url": event.get("url"),
            }
        )
    prepared.sort(key=lambda item: item["time"])
    relevant = [item for item in prepared if item["impact"] == "high" or item["currency"] == "USD"]
    summary_bits = []
    for item in relevant[:6]:
        summary_bits.append(
            f"{item['name']} ({item['currency']}, {item['impact']}) at {item['time']}. "
            f"Forecast {item['forecast'] or 'n/a'}, previous {item['previous'] or 'n/a'}, actual {item['actual'] or 'n/a'}."
        )
    if not summary_bits:
        summary_bits.append("No USD high-impact events were returned by the calendar source.")
    return soon, relevant, {
        "status": status,
        "summary": " ".join(summary_bits),
        "events": relevant[:12],
        "risk": "high" if soon else "unknown" if status != "available" else "low",
        "sources": bundle.get("calendar_sources") or [],
        "interpretation": "Event scenarios are conditional. The report does not claim a price reaction before it is observed in the candles.",
    }


def _observed_move(candles: list[Candle], when: datetime) -> dict | None:
    future = [candle for candle in candles if ensure_utc(candle.timestamp) >= when]
    if len(future) < 2:
        return None
    horizon = when + timedelta(hours=1)
    window = [candle for candle in future if ensure_utc(candle.timestamp) <= horizon]
    if len(window) < 2:
        return None
    start = window[0].open
    end = window[-1].close
    return {
        "from": price(start),
        "to": price(end),
        "change": price(end - start),
        "window": "event time to +60 minutes",
        "note": "Observed change on the tracked candles. Not a causal claim.",
    }


def _near_confluence(scenario: dict, levels: list[dict], atr_value: float) -> bool:
    zone = scenario.get("entry_zone")
    if not zone:
        return False
    mid = (zone["low"] + zone["high"]) / 2
    interesting = {"pdh", "pdl", "pwh", "pwl", "session_high", "session_low", "equal_highs", "equal_lows"}
    return any(
        level.get("type") in interesting and level.get("price") is not None and abs(level["price"] - mid) <= atr_value * 0.5
        for level in levels
    )


def _evidence(primary, views, regime, chosen, event_soon, spread, conflict, data_status, conflict_reason=""):
    support = []
    counter = []
    if primary in ("bullish", "bearish"):
        support.append(f"Primary direction is {primary} from the 1-hour trend.")
        if not conflict:
            support.append("D1 and H4 do not oppose that direction.")
    if chosen.get("confirmation"):
        support.append(chosen["confirmation_detail"])
    if chosen.get("entry_basis") in ("h4_demand", "h4_supply", "h4_fvg", "h4_discount", "h4_premium"):
        support.append("Entry zone comes from the 4-hour supply, demand, or premium/discount array.")
    elif chosen.get("entry_basis") in ("support_cluster", "resistance_cluster"):
        support.append("Entry zone comes from a 15-minute swing cluster.")
    h1_bias = views.get("H1", {}).get("bias")
    m15_bias = views.get("M15", {}).get("bias")
    if h1_bias and primary in ("bullish", "bearish") and h1_bias not in (primary, "neutral"):
        counter.append(f"H1 bias is {h1_bias}, which opposes the primary direction.")
    if m15_bias and primary in ("bullish", "bearish") and m15_bias not in (primary, "neutral"):
        counter.append(f"M15 bias is {m15_bias}.")
    if conflict:
        counter.append(conflict_reason or "D1 or H4 opposes the 1-hour direction.")
    if event_soon:
        counter.append("High-impact calendar risk is inside the caution window.")
    if spread is None:
        counter.append("Spread is not in the feed, so costs are not in the risk/reward ratio.")
    if regime["label"] in ("volatile", "event_driven"):
        counter.append(f"Regime is {regime['label']}.")
    if data_status != "valid":
        counter.append(f"Data status is {data_status}.")
    if not chosen.get("confirmation") and primary in ("bullish", "bearish"):
        counter.append("M15 confirmation is still missing.")
    if not support:
        support.append("No aligned higher-timeframe evidence was strong enough to promote a scenario.")
    return support, counter


def _chart_read(direction: str, h1: dict, h4: dict, m15: list[Candle], chosen: dict, conflict: bool = False) -> dict:
    """Pattern is the 1-hour trend. Location is the 4-hour zone. Confirmation is the 15-minute reclaim."""
    structure = h1.get("structure_label") or "insufficient"
    bias = h1.get("bias") or "neutral"
    pattern = f"H1 trend is {bias}, structure {structure}."
    place = h4.get("premium") or {}
    zone_name = place.get("zone") or "unknown"
    position = place.get("position")
    basis = chosen.get("entry_basis") or ""
    entry = chosen.get("entry_zone") or {}
    labels = {
        "h4_demand": "H4 demand",
        "h4_supply": "H4 supply",
        "h4_fvg": "H4 fair-value gap",
        "h4_discount": "H4 discount array",
        "h4_premium": "H4 premium array",
    }
    if basis in labels and entry.get("low") is not None and entry.get("high") is not None:
        location = f"{labels[basis]} {entry['low']:,.2f}-{entry['high']:,.2f}"
        if chosen.get("entry_refined"):
            location += ", refined on the 15-minute chart"
        if position is not None:
            location += f". Price is {round(float(position) * 100)}% of the H4 swing range."
    elif position is None:
        location = "H4 location is unknown. There are not enough swings."
    else:
        location = (
            f"H4 {zone_name}. Price is {round(float(position) * 100)}% of the latest swing range. "
            "No 4-hour demand, supply, or fair-value gap is close enough to publish an entry."
        )
    if direction not in ("bullish", "bearish"):
        confirmation = "Off — the 1-hour chart has no direction, so there is no 15-minute confirmation."
    elif conflict:
        confirmation = "Off — D1 or H4 opposes the 1-hour direction, so the 15-minute reclaim is not a buy or sell."
    else:
        confirmation = chosen.get("confirmation_detail") or "The M15 trigger has not occurred."
    return {
        "pattern": pattern,
        "location": location,
        "volume": _volume_read(m15),
        "confirmation": confirmation,
    }


def _volume_read(candles: list[Candle]) -> str:
    volumes = [candle.volume for candle in candles[-21:] if candle.volume is not None]
    if len(volumes) < 6:
        return "No tick volume on the 15-minute candles."
    latest = volumes[-1]
    average = sum(volumes[:-1]) / len(volumes[:-1])
    if average <= 0:
        return "Tick volume is present, but the recent average is zero."
    ratio = latest / average
    if ratio >= 1.3:
        tone = "above"
    elif ratio <= 0.7:
        tone = "below"
    else:
        tone = "near"
    return f"M15 tick volume is {tone} its prior average, {ratio:.2f}x. This is broker tick volume, not exchange volume."


def _uncertainty(data_status, spread, calendar_status, regime) -> str:
    parts = ["Levels can be invalidated by the next candles."]
    if data_status != "valid":
        parts.append(f"Data status is {data_status}.")
    if spread is None:
        parts.append("Execution cost is unknown.")
    if calendar_status != "available":
        parts.append("Calendar coverage is incomplete.")
    if regime in ("volatile", "event_driven", "uncertain"):
        parts.append(f"Regime is {regime}.")
    return " ".join(parts)


def _quote_view(quote: Quote) -> dict:
    return {
        "last": price(quote.last),
        "bid": price(quote.bid),
        "ask": price(quote.ask),
        "spread": price(quote.spread) if quote.spread is not None else None,
        "previous_close": price(quote.previous_close) if quote.previous_close is not None else None,
        "daily_change": price(quote.daily_change) if quote.daily_change is not None else None,
        "daily_change_pct": None if quote.daily_change_pct is None else round(quote.daily_change_pct, 3),
        "timestamp": iso(quote.timestamp),
        "provider": quote.provider,
        "symbol": quote.symbol,
    }


def _fingerprint(checked: dict, quote: Quote) -> str:
    parts = [f"quote:{quote.symbol}:{price(quote.last)}:{iso(quote.timestamp)}"]
    for timeframe, item in sorted(checked.items()):
        candles = item["candles"]
        if not candles:
            parts.append(f"{timeframe}:0")
            continue
        last_candle = candles[-1]
        parts.append(f"{timeframe}:{len(candles)}:{iso(last_candle.timestamp)}:{price(last_candle.close)}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def _round(value, digits):
    parsed = num(value)
    if parsed is None:
        return None
    return round(parsed, digits)


def _validate(report: dict) -> None:
    recommendation = report["recommendation"]
    total = sum(item["score"] for item in recommendation["components"])
    if total != recommendation["score"]:
        raise ValueError("Score does not equal the sum of its components.")
    for item in recommendation["components"]:
        if item["score"] < 0 or item["score"] > item["weight"]:
            raise ValueError("A score component is outside its weight.")
    direction = recommendation["direction"]
    zone = recommendation["entry_zone"]
    stop = recommendation["stop_reference"]
    entry = recommendation["entry_reference"]
    if direction == "bullish" and zone and stop is not None and stop >= zone["low"]:
        raise ValueError("Bullish stop reference is not below the entry zone.")
    if direction == "bearish" and zone and stop is not None and stop <= zone["high"]:
        raise ValueError("Bearish stop reference is not above the entry zone.")
    if direction in ("bullish", "bearish") and entry is not None and stop is not None:
        spread = report["quote"].get("spread")
        for target in recommendation["targets"]:
            if not target["available"]:
                continue
            expected = risk_reward(direction, entry, stop, target["price"], spread)
            if expected != target["risk_reward"]:
                raise ValueError(f"{target['name']} risk/reward does not match the displayed prices.")
    if report["instrument"] != "XAUUSD":
        raise ValueError("Instrument must stay XAUUSD.")
