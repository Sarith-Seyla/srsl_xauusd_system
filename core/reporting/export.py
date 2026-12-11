from __future__ import annotations

from html import escape

from core.utils import format_ict


def to_text(report: dict) -> str:
    quote = report.get("quote") or {}
    recommendation = report.get("recommendation") or {}
    zone = recommendation.get("entry_zone") or {}
    lines = [
        "XAUUSD AI MARKET ANALYSIS",
        f"Timestamp: {_ict(report)}",
        f"Provider / freshness: {quote.get('provider')} {quote.get('symbol')} | data {report.get('data_status')}",
        f"Source time: {quote.get('timestamp')}",
        "",
        "CURRENT MARKET",
        f"Price: {_px(quote.get('last'))}",
        f"Daily change: {_px(quote.get('daily_change'))} ({quote.get('daily_change_pct')}%)",
        f"Spread: {_px(quote.get('spread')) if quote.get('spread') is not None else 'unavailable'}",
        f"Session: {(report.get('session') or {}).get('label')}",
        f"Market regime: {(report.get('regime') or {}).get('label')}",
        "",
        "MULTI-TIMEFRAME",
    ]
    for name in ("D1", "H4", "H1", "M15", "M5"):
        view = (report.get("timeframes") or {}).get(name)
        if not view:
            continue
        indicators = view.get("indicators") or {}
        lines.append(
            f"{name}: {view.get('bias')} | structure {view.get('structure')} | "
            f"RSI {indicators.get('rsi14')} | ADX {indicators.get('adx14')} | ATR {indicators.get('atr14')}"
        )
    lines.extend(["", "PRIMARY SCENARIO", f"Direction: {recommendation.get('direction')}", f"State: {recommendation.get('state')}"])
    lines.append(recommendation.get("state_reason") or "")
    if zone:
        lines.append(f"Entry zone: {zone.get('low')} – {zone.get('high')}")
    lines.append(f"Trigger: {recommendation.get('trigger')}")
    lines.append(f"Stop reference: {_px(recommendation.get('stop_reference'))}")
    lines.append(recommendation.get("stop_rationale") or "")
    for target in recommendation.get("targets") or []:
        lines.append(
            f"{target.get('name')}: {_px(target.get('price'))} | R:R {target.get('risk_reward')} | {target.get('rationale')}"
        )
    lines.append(f"Score: {recommendation.get('score')}/100 — {recommendation.get('score_label')}")
    clean = report.get("clean_model") or {}
    if clean:
        lines.append(
            f"{clean.get('symbol') or 'XAUUSD'} 5-session score: "
            f"{clean.get('score') if clean.get('score') is not None else 'unavailable'}"
            f" — {clean.get('label')} Finished close {clean.get('close') if clean.get('close') is not None else 'n/a'}"
            f" on {clean.get('session') or 'n/a'}."
        )
        if clean.get("card_line"):
            lines.append(clean["card_line"])
        if clean.get("forming_note"):
            lines.append(clean["forming_note"])
    lines.append(recommendation.get("disclaimer") or "")
    lines.extend(["", "Supporting evidence:"])
    lines.extend(f"- {item}" for item in recommendation.get("supporting_evidence") or [])
    lines.extend(["", "Counter-evidence:"])
    lines.extend(f"- {item}" for item in recommendation.get("counter_evidence") or [])
    lines.extend(["", "Invalidation:"])
    lines.extend(f"- {item}" for item in recommendation.get("invalidation") or [])
    alternative = report.get("alternative") or {}
    lines.extend(
        [
            "",
            "ALTERNATIVE SCENARIO",
            f"Direction: {alternative.get('direction')}",
            f"Trigger: {alternative.get('trigger')}",
            f"Invalidation: {alternative.get('invalidation')}",
            "",
            "MACRO / NEWS",
            (report.get("macro") or {}).get("summary") or "",
            f"Risk: {(report.get('macro') or {}).get('risk')}",
            "",
            "AI SUMMARY",
            report.get("summary") or "",
            "",
            report.get("disclaimer") or "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def to_html(report: dict) -> str:
    body = escape(to_text(report)).replace("\n", "<br>\n")
    return (
        "<!doctype html><html><head><meta charset='utf-8'><title>XAUUSD analysis</title>"
        "<style>body{font:15px/1.5 Georgia,serif;max-width:820px;margin:32px auto;color:#1c1915;}"
        "h1{font-size:22px}</style></head><body>"
        f"<h1>XAUUSD analysis</h1><p>{body}</p></body></html>"
    )


def _ict(report: dict) -> str:
    from datetime import datetime

    raw = report.get("timestamp")
    if not raw:
        return ""
    return format_ict(datetime.fromisoformat(raw), report.get("display_timezone") or "Asia/Phnom_Penh")


def _px(value) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):,.2f}"
