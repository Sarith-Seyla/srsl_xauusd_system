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


def timeframe_conflict(direction: str, d1: str, h4: str) -> tuple[bool, str]:
    """A daily or 4-hour bias opposes the 1-hour trade. Neutral does not oppose."""
    if direction not in ("bullish", "bearish"):
        return False, ""
    opposed = [(name, bias) for name, bias in (("D1", d1), ("H4", h4)) if bias not in (direction, "neutral", None, "")]
    if not opposed:
        return False, ""
    detail = " and ".join(f"{name} is {bias}" for name, bias in opposed)
    return True, f"{detail}, which opposes the {direction} 1-hour trade."


def higher_timeframe(h1: str, d1: str, h4: str) -> dict:
    context = f"H1 is {h1}. D1 is {d1}. H4 is {h4}."
    if h1 not in ("bullish", "bearish"):
        return component("higher_timeframe", "1-hour bias", 20, 4, f"{context} H1 has no direction, so there is no 15-minute trade.")
    conflict, reason = timeframe_conflict(h1, d1, h4)
    if conflict:
        return component("higher_timeframe", "1-hour bias", 20, 6, f"{context} {reason}")
    if d1 == h1 and h4 == h1:
        return component("higher_timeframe", "1-hour bias", 20, 20, f"{context} D1 and H4 agree with the 1-hour trade.")
    return component("higher_timeframe", "1-hour bias", 20, 14, f"{context} Neither D1 nor H4 opposes the 1-hour trade.")


def structure_component(primary: str, structure: str) -> dict:
    aligned = (primary == "bullish" and structure == "HH/HL") or (primary == "bearish" and structure == "LH/LL")
    if aligned:
        return component("structure", "Market structure", 20, 20, f"H1 swing structure {structure} agrees with the 15-minute direction.")
    if structure == "mixed":
        return component("structure", "Market structure", 20, 8, "H1 swings are mixed.")
    if structure == "insufficient":
        return component("structure", "Market structure", 20, 4, "H1 does not have enough swings.")
    return component("structure", "Market structure", 20, 4, f"H1 structure is {structure}, which does not confirm {primary}.")


def liquidity_component(basis: str, location_supports: bool, confluence: bool) -> dict:
    score = 3
    evidence = "No 4-hour demand, supply, or fair-value gap is close enough for an entry."
    h4_names = {
        "h4_demand": "4-hour demand",
        "h4_supply": "4-hour supply",
        "h4_fvg": "4-hour fair-value gap",
        "h4_discount": "4-hour discount array",
        "h4_premium": "4-hour premium array",
    }
    if basis in h4_names:
        score = 12
        evidence = f"The entry zone comes from the {h4_names[basis]}."
    elif basis in ("support_cluster", "resistance_cluster"):
        score = 9
        evidence = "The entry zone is a 15-minute swing cluster."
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
        return component(
            "confirmation",
            "Entry confirmation",
            15,
            6,
            "Price is inside the zone. The M15 candle has not closed back out of it.",
        )
    return component("confirmation", "Entry confirmation", 15, 2, "The M15 reclaim has not happened.")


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


MIN_PUBLISHED_REWARD = 2.0


def scored_reward(targets) -> float | None:
    """The TP2 ratio. The desk card and the confluence score both use this number."""
    for target in targets or []:
        if target.get("name") == "TP2":
            ratio = target.get("risk_reward")
            return None if ratio is None else float(ratio)
    return None


def target_component(rr_tp2: float | None) -> dict:
    if rr_tp2 is None:
        return component("targets", "Target and risk quality", 10, 1, "TP2 reward is unavailable, so the plan is not published.")
    if rr_tp2 >= MIN_PUBLISHED_REWARD:
        return component(
            "targets",
            "Target and risk quality",
            10,
            10,
            f"TP2 reward is 1:{rr_tp2:.2f} from the same target the score uses.",
        )
    earned = 4 if rr_tp2 >= 1 else 1
    return component(
        "targets",
        "Target and risk quality",
        10,
        earned,
        f"TP2 reward is 1:{rr_tp2:.2f}, under 1:2, so this is not a published signal.",
    )


def apply_scored_reward(recommendation: dict) -> float | None:
    """Point the confluence score at the TP2 ratio the desk card shows."""
    ratio = scored_reward(recommendation.get("targets"))
    components = recommendation.get("components") or []
    for index, item in enumerate(components):
        if item.get("key") != "targets":
            continue
        components[index] = target_component(ratio)
        recommendation["score"] = sum(part["score"] for part in components)
        recommendation["score_label"] = score_label(recommendation["score"])
        break
    recommendation["reward_ratio"] = ratio
    return ratio


def hide_unpublished_plan(recommendation: dict) -> None:
    """A reward under 1:2 is not shown on the desk and is not a signal."""
    ratio = recommendation.get("reward_ratio")
    if ratio is None:
        ratio = scored_reward(recommendation.get("targets"))
        recommendation["reward_ratio"] = ratio
    if ratio is not None and ratio >= MIN_PUBLISHED_REWARD:
        return
    recommendation["entry_zone"] = None
    recommendation["entry_reference"] = None
    recommendation["stop_reference"] = None
    recommendation["targets"] = []
    recommendation["risk_reward"] = []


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
    conflict_reason: str | None = None,
) -> tuple[str, str]:
    if data_status != "valid":
        return "NO_CLEAR_SETUP", "Market data is stale or incomplete, so the report is not actionable."
    if conflict:
        return "WAIT", conflict_reason or "D1 or H4 opposes the 1-hour direction. The scenario stays on wait."
    if direction not in ("bullish", "bearish"):
        return "NO_CLEAR_SETUP", "H1 has no direction, so there is no 15-minute trade."
    if rr_tp2 is not None and rr_tp2 < MIN_PUBLISHED_REWARD:
        return "WAIT", f"TP2 reward is 1:{rr_tp2:.2f}, under 1:2, so no entry is published."
    if score < 60:
        return "NO_CLEAR_SETUP", "Confluence is below 60."
    if event_soon:
        return "EVENT_CAUTION", "A high-impact event is inside the caution window. The scenario is not treated as active."
    if zone_status == "beyond_invalidation":
        return "WAIT", "Price has moved through the zone boundary that invalidates this scenario."
    if distance_atr is not None and distance_atr > 1.5 and not confirmed:
        return "WAIT", "Price is more than 1.5 ATR away from the entry zone, so it is not currently actionable."
    if zone_status == "inside":
        return "WAIT", "Price is inside the entry zone. A buy or sell is published only after an M15 candle closes back out of the zone."
    if not confirmed:
        return "WAIT", "The M15 reclaim has not happened. Price must enter the zone and close back out before a buy or sell is published."
    if direction == "bullish":
        return "BUY_SCENARIO", "Bullish scenario: M15 confirmation is present and the hard downgrade gates are clear."
    return "SELL_SCENARIO", "Bearish scenario: M15 confirmation is present and the hard downgrade gates are clear."
