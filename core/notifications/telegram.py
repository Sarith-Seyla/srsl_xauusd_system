from __future__ import annotations

import time

import httpx

from core.utils import format_ict


def send_message(token: str, chat_id: str, text: str) -> dict:
    if not token or not chat_id:
        return {"ok": False, "status": "not_configured", "detail": "Telegram token or chat id is empty."}
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    last_error = "unknown"
    for attempt in range(2):
        try:
            response = httpx.post(url, json={"chat_id": chat_id, "text": text[:4000]}, timeout=20)
        except httpx.HTTPError as exc:
            last_error = str(exc)
            time.sleep(1)
            continue
        if response.status_code == 200:
            return {"ok": True, "status": "sent", "detail": "delivered"}
        last_error = response.text[:300]
        if response.status_code not in (429, 500, 502, 503):
            break
        time.sleep(1)
    return {"ok": False, "status": "failed", "detail": last_error}


def format_alert(alert: dict, report: dict) -> str:
    quote = report["quote"]
    recommendation = report["recommendation"]
    zone = recommendation.get("entry_zone") or {}
    targets = {item["name"]: item.get("price") for item in recommendation.get("targets") or []}
    when = format_ict(_stamp(report["timestamp"]), report.get("display_timezone") or "Asia/Phnom_Penh")
    zone_text = "n/a" if not zone else f"{zone['low']:,.2f}–{zone['high']:,.2f}"
    lines = [
        f"XAUUSD AI ALERT — {alert['lifecycle'].replace('_', ' ').upper()}",
        f"Scenario: {recommendation['direction']} ({recommendation['state'].replace('_', ' ')})",
        f"Price: {quote['last']:,.2f} ({quote['provider']} {quote['symbol']})",
        f"Potential entry: {zone_text}",
        f"Stop reference: {_px(recommendation.get('stop_reference'))}",
        f"TP1: {_px(targets.get('TP1'))} | TP2: {_px(targets.get('TP2'))} | TP3: {_px(targets.get('TP3'))}",
        f"Setup score: {recommendation['score']}/100 (not a win probability)",
        f"Time: {when} | Session: {report['session']['label']}",
        f"Reason: {alert.get('reason') or recommendation['state_reason']}",
        f"Invalidation: {recommendation['stop_rationale']}",
        f"Data: {report['data_status']}. Source time {quote['timestamp']}.",
        "Analysis only. Verify the current price yourself. This is not an order and not financial advice.",
    ]
    return "\n".join(lines)


def _px(value) -> str:
    return "n/a" if value is None else f"{value:,.2f}"


def _stamp(value: str):
    from datetime import datetime

    return datetime.fromisoformat(value)
