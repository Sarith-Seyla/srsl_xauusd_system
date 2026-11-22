from __future__ import annotations


def component(key: str, label: str, weight: int, score: int, evidence: str) -> dict:
    bounded = max(0, min(weight, int(score)))
    return {"key": key, "label": label, "weight": weight, "score": bounded, "evidence": evidence}


def score_label(score: int) -> str:
    if score >= 90:
        return "Very strong confluence — still uncertain"
    if score >= 80:
        return "Strong setup candidate"
    if score >= 70:
        return "Moderate setup candidate"
    if score >= 60:
        return "Weak or incomplete"
    return "No clear setup"


def higher_timeframe(d1: str, h4: str) -> dict:
    if d1 == h4 and d1 in ("bullish", "bearish"):
        return component("higher_timeframe", "Higher-timeframe trend", 20, 20, f"D1 and H4 are both {d1}.")
    if d1 in ("bullish", "bearish") and h4 == "neutral":
        return component("higher_timeframe", "Higher-timeframe trend", 20, 10, f"D1 is {d1} and H4 is neutral.")
    if h4 in ("bullish", "bearish") and d1 == "neutral":
        return component("higher_timeframe", "Higher-timeframe trend", 20, 10, f"H4 is {h4} and D1 is neutral.")
    if d1 in ("bullish", "bearish") and h4 in ("bullish", "bearish") and d1 != h4:
        return component("higher_timeframe", "Higher-timeframe trend", 20, 0, "D1 and H4 point in opposite directions.")
    return component("higher_timeframe", "Higher-timeframe trend", 20, 4, "D1 and H4 are neutral.")


def structure_component(primary: str, h4_structure: str) -> dict:
    aligned = (primary == "bullish" and h4_structure == "HH/HL") or (primary == "bearish" and h4_structure == "LH/LL")
    if aligned:
        return component("structure", "Market structure", 20, 20, f"H4 swing structure {h4_structure} agrees with the primary direction.")
    if h4_structure == "mixed":
        return component("structure", "Market structure", 20, 8, "H4 swings are mixed.")
    if h4_structure == "insufficient":
        return component("structure", "Market structure", 20, 4, "H4 does not have enough swings.")
    return component("structure", "Market structure", 20, 4, f"H4 structure is {h4_structure}, which does not confirm {primary}.")


def liquidity_component(basis: str, location_supports: bool, confluence: bool) -> dict:
    score = 3
    evidence = "The entry reference is a volatility fallback because no clustered level was close enough."
    if basis in ("support_cluster", "resistance_cluster"):
        score = 9
        evidence = "The entry zone is a clustered swing level."
    elif basis in ("swing", "session", "prior"):
        score = 7
        evidence = "The entry zone uses a prior swing or session level."
    if location_supports:
        score += 3
        evidence += " Price is on the discount side for a bullish idea, or the premium side for a bearish idea."
    if confluence:
        score += 3
        evidence += " A session extreme or previous day/week level sits near the zone."
    return component("liquidity", "Liquidity and levels", 15, score, evidence)


def confirmation_component(confirmed: bool, inside: bool) -> dict:
    if confirmed:
        return component("confirmation", "Entry confirmation", 15, 15, "The M15 reclaim rule has triggered.")
    if inside:
        return component("confirmation", "Entry confirmation", 15, 6, "Price is inside the zone, but the M15 close has not confirmed it.")
    return component("confirmation", "Entry confirmation", 15, 2, "The M15 trigger has not occurred.")


def macro_component(calendar_status: str, event_soon: bool) -> dict:
    if calendar_status != "available":
        return component("macro", "Macro and news", 10, 5, "The economic calendar is unavailable, so macro context is incomplete.")
    if event_soon:
        return component("macro", "Macro and news", 10, 2, "A high-impact USD event is inside the caution window.")
    return component("macro", "Macro and news", 10, 8, "No high-impact USD event is inside the caution window.")


def volatility_component(regime: str) -> dict:
    if regime == "trending":
        return component("volatility", "Volatility and regime", 10, 10, "The rule-based regime is trending and not an ATR extreme.")
    if regime == "ranging":
        return component("volatility", "Volatility and regime", 10, 6, "The regime is ranging, so breakout assumptions are weaker.")
    if regime == "volatile":
        return component("volatility", "Volatility and regime", 10, 3, "ATR is elevated. Levels can fail faster than usual.")
    if regime == "event_driven":
        return component("volatility", "Volatility and regime", 10, 3, "Event regime. Technical levels are easier to invalidate.")
    return component("volatility", "Volatility and regime", 10, 5, "The regime is uncertain.")


def target_component(rr_tp2: float | None) -> dict:
    if rr_tp2 is None:
        return component("targets", "Target and risk quality", 10, 1, "TP2 risk/reward is unavailable.")
    if rr_tp2 >= 2:
        return component("targets", "Target and risk quality", 10, 10, f"TP2 risk/reward is 1:{rr_tp2:.2f} from the displayed entry reference.")
    if rr_tp2 >= 1.5:
        return component("targets", "Target and risk quality", 10, 7, f"TP2 risk/reward is 1:{rr_tp2:.2f}.")
    if rr_tp2 >= 1:
        return component("targets", "Target and risk quality", 10, 4, f"TP2 risk/reward is only 1:{rr_tp2:.2f}.")
    return component("targets", "Target and risk quality", 10, 1, f"TP2 risk/reward is 1:{rr_tp2:.2f}, below 1.")


def decide_state(
    *,
    data_status: str,
    conflict: bool,
    direction: str,
    score: int,
    event_soon: bool,
    zone_status: str,
    distance_atr: float | None,
    confirmed: bool,
    rr_tp2: float | None,
) -> tuple[str, str]:
    if data_status != "valid":
        return "NO_CLEAR_SETUP", "Market data is stale or incomplete, so the report is not actionable."
    if conflict:
        return "WAIT", "D1 and H4 biases conflict. Both scenarios stay visible and neither is promoted."
    if direction not in ("bullish", "bearish") or score < 60:
        return "NO_CLEAR_SETUP", "Confluence is below 60 or there is no directional higher-timeframe bias."
    if event_soon:
        return "EVENT_CAUTION", "A high-impact event is inside the caution window. The scenario is not treated as active."
    if zone_status == "beyond_invalidation":
        return "WAIT", "Price has moved through the zone boundary that invalidates this scenario."
    if distance_atr is not None and distance_atr > 1.5 and not confirmed:
        return "WAIT", "Price is more than 1.5 ATR away from the entry zone, so it is not currently actionable."
    if rr_tp2 is not None and rr_tp2 < 1:
        return "WAIT", "The space to TP2 does not compensate the stop reference."
    if not confirmed:
        return "WAIT", "The higher-timeframe context exists, but the M15 confirmation rule has not triggered."
    if direction == "bullish":
        return "BUY_SCENARIO", "Bullish scenario: M15 confirmation is present and the hard downgrade gates are clear."
    return "SELL_SCENARIO", "Bearish scenario: M15 confirmation is present and the hard downgrade gates are clear."
