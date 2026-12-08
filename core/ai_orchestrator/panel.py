from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

CACHE = Path("data/language_cache.json")
_STANCES = {"rules", "models", "wait"}


def apply_language_panel(report: dict, settings) -> None:
    """Ask each configured language model to side with the rules, the model plan, or wait.

    Their comments cannot change entry, stop, or target prices. A missing key stays not_configured.
    """
    before = {
        "state": report["recommendation"]["state"],
        "entry": report["recommendation"].get("entry_zone"),
        "stop": report["recommendation"].get("stop_reference"),
        "targets": report["recommendation"].get("targets"),
    }
    panel = review(report, reviewers_from_settings(settings))
    report["language_models"] = panel
    recommendation = report["recommendation"]
    recommendation["entry_zone"] = before["entry"]
    recommendation["stop_reference"] = before["stop"]
    recommendation["targets"] = before["targets"]
    consensus = panel.get("consensus")
    rules_direction = recommendation.get("direction")
    model_direction = (report.get("model_plan") or {}).get("direction")
    if consensus == "rules" or (consensus == "models" and model_direction == rules_direction):
        recommendation["supporting_evidence"].append(panel["statement"])
        return
    if consensus in {"wait", "models"} and recommendation["state"] in {"BUY_SCENARIO", "SELL_SCENARIO"}:
        recommendation["state"] = "WAIT"
        recommendation["state_reason"] = (
            "Language-model reviewers did not accept the rules scenario, so it stays on wait."
        )
    if consensus in {"wait", "models"}:
        recommendation["counter_evidence"].append(panel["statement"])


def reviewers_from_settings(settings) -> list[dict]:
    openai_key = _value(settings, "llm_openai_api_key") or _value(settings, "llm_api_key")
    openai_model = _value(settings, "llm_openai_model") or _value(settings, "llm_model") or "gpt-4o-mini"
    openai_url = _value(settings, "llm_base_url") or "https://api.openai.com/v1"
    return [
        {"id": "gpt", "label": "GPT", "style": "openai", "api_key": openai_key, "model": openai_model, "base_url": openai_url},
        {
            "id": "claude",
            "label": "Claude",
            "style": "anthropic",
            "api_key": _value(settings, "llm_anthropic_api_key"),
            "model": _value(settings, "llm_anthropic_model") or "claude-sonnet-4-5",
            "base_url": "https://api.anthropic.com/v1",
        },
        {
            "id": "gemini",
            "label": "Gemini",
            "style": "gemini",
            "api_key": _value(settings, "llm_gemini_api_key"),
            "model": _value(settings, "llm_gemini_model") or "gemini-3.5-flash",
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
        },
        {
            "id": "grok",
            "label": "Grok",
            "style": "openai",
            "api_key": _value(settings, "llm_xai_api_key"),
            "model": _value(settings, "llm_xai_model") or "grok-3-mini",
            "base_url": "https://api.x.ai/v1",
        },
    ]


def review(report: dict, reviewers: list[dict], ask=None, cache_path: Path | None = CACHE) -> dict:
    brief = _brief(report)
    key = _key(brief, reviewers)
    cached = _read_cache(cache_path, key)
    if cached:
        return cached
    ask = ask or _ask
    ready = [item for item in reviewers if item.get("api_key")]
    answered: dict[str, dict] = {}
    if ready:
        with ThreadPoolExecutor(max_workers=len(ready)) as pool:
            futures = {pool.submit(ask, item, brief): item["id"] for item in ready}
            for future, name in futures.items():
                answered[name] = future.result()
    rows = []
    for item in reviewers:
        if not item.get("api_key"):
            rows.append(_row(item, "not_configured", note="Add this provider's API key in .env."))
            continue
        rows.append(answered.get(item["id"]) or _row(item, "failed", note="No response."))
    panel = _summarize(rows)
    _write_cache(cache_path, key, panel)
    return panel


def _ask(reviewer: dict, brief: dict) -> dict:
    system = (
        "You review a finished XAUUSD report. Reply with JSON only: "
        '{"stance":"rules"|"models"|"wait","comment":"..."}. '
        "rules means keep the rules-plan direction. models means keep the model-plan direction. "
        "wait means neither plan is a setup. Use only numbers from the report. "
        "Do not invent prices. The score is not a win probability. Comment under 60 words."
    )
    user = json.dumps(brief)
    try:
        text = _complete(reviewer, system, user)
        stance, comment = _parse(text)
    except Exception as exc:
        logger.warning("language reviewer %s failed: %s", reviewer["id"], type(exc).__name__)
        return _row(reviewer, "failed", note=str(exc)[:180])
    if stance not in _STANCES:
        return _row(reviewer, "failed", note="The reply was not rules, models, or wait.")
    if not _comment_allowed(comment, brief):
        return _row(reviewer, "rejected", note="The comment contained a price that is not in the report.")
    return _row(reviewer, "answered", stance=stance, note=comment)


def _complete(reviewer: dict, system: str, user: str) -> str:
    style = reviewer["style"]
    timeout = 25
    if style == "anthropic":
        response = httpx.post(
            reviewer["base_url"].rstrip("/") + "/messages",
            headers={
                "x-api-key": reviewer["api_key"],
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": reviewer["model"],
                "max_tokens": 300,
                "temperature": 0.1,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["content"][0]["text"]
    if style == "gemini":
        response = httpx.post(
            f"{reviewer['base_url'].rstrip('/')}/models/{reviewer['model']}:generateContent",
            headers={"x-goog-api-key": reviewer["api_key"]},
            json={
                "contents": [{"parts": [{"text": system + "\n" + user}]}],
                "generationConfig": {"temperature": 0.1},
            },
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["candidates"][0]["content"]["parts"][0]["text"]
    response = httpx.post(
        reviewer["base_url"].rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {reviewer['api_key']}"},
        json={
            "model": reviewer["model"],
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def _comment_allowed(comment: str, brief: dict) -> bool:
    allowed: set[float] = set()

    def walk(value):
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed.add(round(float(value), 2))

    walk(brief)
    for match in re.findall(r"\d+(?:\.\d+)?", comment):
        number = round(float(match), 2)
        if number > 100 and not any(abs(number - item) <= 0.05 for item in allowed):
            return False
    return True


def _parse(text: str) -> tuple[str, str]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?|```$", "", cleaned, flags=re.IGNORECASE).strip()
    payload = json.loads(cleaned)
    return str(payload.get("stance") or "").lower(), str(payload.get("comment") or "").strip()


def _brief(report: dict) -> dict:
    recommendation = report["recommendation"]
    plan = report.get("model_plan") or {}
    models = report.get("models") or {}
    return {
        "price": report["quote"]["last"],
        "symbol": report["quote"].get("symbol"),
        "data_status": report.get("data_status"),
        "rules_direction": recommendation.get("direction"),
        "rules_state": recommendation.get("state"),
        "score": recommendation.get("score"),
        "rules_entry_zone": recommendation.get("entry_zone"),
        "rules_stop": recommendation.get("stop_reference"),
        "model_direction": plan.get("direction"),
        "model_entry_zone": plan.get("entry_zone"),
        "model_stop": plan.get("stop_reference"),
        "model_statement": models.get("statement"),
    }


def _summarize(rows: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        if row["status"] == "answered" and row.get("stance") in _STANCES:
            counts[row["stance"]] = counts.get(row["stance"], 0) + 1
    consensus = None
    if counts:
        ordered = sorted(counts.items(), key=lambda item: item[1], reverse=True)
        top, votes = ordered[0]
        second = ordered[1][1] if len(ordered) > 1 else 0
        if votes >= 2 and votes > second:
            consensus = top
    answered = sum(counts.values())
    if consensus:
        statement = (
            f"{counts[consensus]} of {answered} language models say {consensus}. "
            "They do not change entry, stop, or target prices."
        )
    elif answered:
        statement = "The language models did not reach a majority, so the rules plan stays the decision."
    else:
        statement = "No language-model key is set. GPT, Claude, Gemini, and Grok stay off until a key is added in .env."
    return {"reviewers": rows, "consensus": consensus, "answered": answered, "statement": statement}


def _row(reviewer: dict, status: str, stance=None, note: str = "") -> dict:
    return {
        "id": reviewer["id"],
        "label": reviewer["label"],
        "model": reviewer.get("model"),
        "status": status,
        "stance": stance,
        "note": note,
    }


def _key(brief: dict, reviewers: list[dict]) -> str:
    names = ",".join(f"{item['id']}:{item.get('model')}" for item in reviewers if item.get("api_key"))
    return f"{brief.get('price')}|{brief.get('rules_direction')}|{brief.get('model_direction')}|{brief.get('score')}|{names}"


def _read_cache(path: Path | None, key: str) -> dict | None:
    if path is None or not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("key") != key:
        return None
    return payload.get("panel")


def _write_cache(path: Path | None, key: str, panel: dict) -> None:
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"key": key, "panel": panel}), encoding="utf-8")
    except OSError:
        logger.warning("could not write language-model cache")


def _value(settings, name: str) -> str:
    return str(getattr(settings, name, "") or "")
