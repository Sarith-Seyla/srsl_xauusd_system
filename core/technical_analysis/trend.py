from __future__ import annotations

from core.features.indicators import last


def classify_regime(h1: dict, atr_history: list[float] | None, event_within_window: bool) -> dict:
    evidence = []
    adx = h1.get("adx")
    bias = h1.get("bias", "neutral")
    percentile = _percentile(h1.get("atr"), atr_history or [])
    if event_within_window:
        label = "event_driven"
        evidence.append("A high-impact USD event is inside the caution window, so the regime is event-driven.")
    elif percentile is not None and percentile >= 0.80:
        label = "volatile"
        evidence.append(f"Current ATR is in the {percentile:.0%} of recent H1 ATR readings.")
    elif adx is not None and adx >= 25 and bias in ("bullish", "bearish"):
        label = "trending"
        evidence.append(f"H1 ADX is {adx:.1f} and the H1 bias is {bias}.")
    elif adx is not None and adx < 20:
        label = "ranging"
        evidence.append(f"H1 ADX is {adx:.1f}, below the ranging threshold of 20.")
    else:
        label = "uncertain"
        evidence.append("Trend strength and volatility do not meet a single regime rule.")
    if percentile is not None and percentile >= 0.95:
        evidence.append("ATR is extreme versus its recent history.")
    if adx is not None:
        evidence.append(f"ADX {adx:.1f}; +DI {h1.get('plus_di')}, -DI {h1.get('minus_di')}.")
    return {
        "label": label,
        "evidence": evidence,
        "adx": adx,
        "atr": h1.get("atr"),
        "atr_percentile": None if percentile is None else round(percentile, 3),
        "method": "Rules on H1 ADX, H1 bias, ATR percentile, and the calendar window. This is not a hidden Markov model.",
    }


def _percentile(current, history: list[float]) -> float | None:
    if current is None or len(history) < 20:
        return None
    cleaner = [value for value in history if value is not None]
    if len(cleaner) < 20:
        return None
    below = sum(1 for value in cleaner if value <= current)
    return below / len(cleaner)


def bias_from_indicators(close: float | None, ema20, ema50, ema200, ema20_slope, structure: str) -> dict:
    evidence = []
    if close is None or ema20 is None or ema50 is None:
        return {"bias": "neutral", "strength": "unknown", "evidence": ["EMA20 or EMA50 is unavailable."]}
    bullish_ema = close > ema20 > ema50 and (ema200 is None or ema50 > ema200) and (ema20_slope or 0) > 0
    bearish_ema = close < ema20 < ema50 and (ema200 is None or ema50 < ema200) and (ema20_slope or 0) < 0
    if ema200 is None:
        evidence.append("EMA200 is unavailable, so the long average is not part of this bias.")
    if bullish_ema and structure == "HH/HL":
        bias, strength = "bullish", "strong"
        evidence.append("Close is above rising EMA20 and EMA50, and swing structure is HH/HL.")
    elif bearish_ema and structure == "LH/LL":
        bias, strength = "bearish", "strong"
        evidence.append("Close is below falling EMA20 and EMA50, and swing structure is LH/LL.")
    elif bullish_ema:
        bias, strength = "bullish", "moderate"
        evidence.append("EMA stack is bullish, but swing structure is not a clean HH/HL.")
    elif bearish_ema:
        bias, strength = "bearish", "moderate"
        evidence.append("EMA stack is bearish, but swing structure is not a clean LH/LL.")
    elif structure == "HH/HL":
        bias, strength = "bullish", "weak"
        if close > ema20:
            evidence.append("Structure is HH/HL and price is above EMA20, with incomplete EMA alignment.")
        else:
            evidence.append("Structure is HH/HL. Price is below EMA20, but the swings are still rising.")
    elif structure == "LH/LL":
        bias, strength = "bearish", "weak"
        if close < ema20:
            evidence.append("Structure is LH/LL and price is below EMA20, with incomplete EMA alignment.")
        else:
            evidence.append("Structure is LH/LL. Price is above EMA20, but the swings are still falling.")
    else:
        bias, strength = "neutral", "weak"
        evidence.append("EMA location and swing structure do not agree on a direction.")
    evidence.append(
        f"Close {close:,.2f}; EMA20 {ema20:,.2f}; EMA50 {ema50:,.2f}; EMA200 "
        + ("unavailable" if ema200 is None else f"{ema200:,.2f}")
        + f"; structure {structure}."
    )
    return {"bias": bias, "strength": strength, "evidence": evidence}
