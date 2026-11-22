from __future__ import annotations

import json
import re

import httpx

from core.utils import format_ict


def explain(report: dict, llm: dict | None) -> str:
    template = template_summary(report)
    if not llm or not llm.get("api_key"):
        report["explanation_source"] = "template"
        return template
    try:
        text = _llm_summary(report, llm)
    except Exception:
        report["explanation_source"] = "template"
        return template
    if not _numbers_allowed(text, report):
        report["explanation_source"] = "template"
        return template
    report["explanation_source"] = "llm"
    return text


def template_summary(report: dict) -> str:
    quote = report["quote"]
    frames = report["timeframes"]
    recommendation = report["recommendation"]
    when = format_ict(_parse(report["timestamp"]), report.get("display_timezone") or "Asia/Phnom_Penh")
    parts = [
        f"As of {when}, the tracked XAUUSD price is {quote['last']:,.2f} from {quote['provider']} ({quote['symbol']}).",
        _frame_sentence(frames),
        f"The rule-based regime is {report['regime']['label']}. Session context: {report['session']['label']}.",
        f"Primary direction is {recommendation['direction']}. State: {recommendation['state'].replace('_', ' ')}. {recommendation['state_reason']}",
    ]
    if recommendation.get("entry_zone"):
        zone = recommendation["entry_zone"]
        parts.append(
            f"Analytical entry zone {zone['low']:,.2f}–{zone['high']:,.2f}. "
            f"Stop reference {recommendation['stop_reference']:,.2f}. "
            f"Score {recommendation['score']}/100 ({recommendation['score_label']})."
        )
    parts.append("The score is confluence, not a probability of profit. No order is placed by this system.")
    return " ".join(parts)


def _frame_sentence(frames: dict) -> str:
    bits = []
    for name in ("D1", "H4", "H1", "M15"):
        view = frames.get(name)
        if not view:
            continue
        bits.append(f"{name} {view['bias']} ({view['structure']})")
    return "Timeframes: " + "; ".join(bits) + "."


def _llm_summary(report: dict, llm: dict) -> str:
    payload = {
        "model": llm.get("model") or "gpt-4o-mini",
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You explain a gold analysis report. Use only the JSON. "
                    "Do not invent prices, indicators, events, or sources. "
                    "Say that the score is not a win probability. Return plain text, under 160 words."
                ),
            },
            {"role": "user", "content": json.dumps(_public(report))},
        ],
    }
    response = httpx.post(
        llm["base_url"].rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {llm['api_key']}"},
        json=payload,
        timeout=40,
    )
    response.raise_for_status()
    body = response.json()
    return body["choices"][0]["message"]["content"].strip()


def _public(report: dict) -> dict:
    recommendation = report["recommendation"]
    return {
        "timestamp": report["timestamp"],
        "price": report["quote"]["last"],
        "symbol": report["quote"]["symbol"],
        "provider": report["quote"]["provider"],
        "regime": report["regime"]["label"],
        "session": report["session"]["label"],
        "timeframes": {key: {"bias": value["bias"], "structure": value["structure"]} for key, value in report["timeframes"].items()},
        "state": recommendation["state"],
        "direction": recommendation["direction"],
        "score": recommendation["score"],
        "entry_zone": recommendation["entry_zone"],
        "stop": recommendation["stop_reference"],
        "targets": recommendation["targets"],
        "evidence": recommendation["supporting_evidence"],
        "counter": recommendation["counter_evidence"],
        "events": [event["name"] for event in report["macro"]["events"][:5]],
    }


def _numbers_allowed(text: str, report: dict) -> bool:
    allowed = set()

    def walk(value):
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed.add(round(float(value), 2))

    walk(_public(report))
    for match in re.findall(r"\d+(?:\.\d+)?", text):
        number = round(float(match), 2)
        if number > 100 and not any(abs(number - item) <= 0.05 for item in allowed):
            return False
    return True


def _parse(value: str):
    from datetime import datetime

    return datetime.fromisoformat(value)
