from core.ai_orchestrator.panel import apply_language_panel, review


def _report():
    return {
        "quote": {"last": 3525.78, "symbol": "XAUUSD"},
        "data_status": "stale",
        "recommendation": {
            "state": "BUY_SCENARIO",
            "direction": "bullish",
            "score": 70,
            "entry_zone": {"low": 3510.0, "high": 3518.0},
            "stop_reference": 3490.0,
            "targets": [{"name": "TP1", "price": 3560.0}],
            "supporting_evidence": [],
            "counter_evidence": [],
            "state_reason": "Rules scenario.",
        },
        "model_plan": {"direction": "bearish", "entry_zone": {"low": 3580.0, "high": 3590.0}, "stop_reference": 3610.0},
        "models": {"statement": "Models lean bearish."},
    }


def _reviewers():
    return [
        {"id": "gpt", "label": "GPT", "model": "gpt-test", "api_key": "x"},
        {"id": "claude", "label": "Claude", "model": "claude-test", "api_key": "x"},
        {"id": "gemini", "label": "Gemini", "model": "gemini-test", "api_key": ""},
        {"id": "grok", "label": "Grok", "model": "grok-test", "api_key": "x"},
    ]


def test_missing_keys_leave_prices_unchanged():
    report = _report()
    settings = type("S", (), {"llm_api_key": "", "llm_openai_api_key": "", "llm_anthropic_api_key": "", "llm_gemini_api_key": "", "llm_xai_api_key": ""})()
    apply_language_panel(report, settings)
    assert [item["status"] for item in report["language_models"]["reviewers"]] == ["not_configured"] * 4
    assert report["recommendation"]["stop_reference"] == 3490.0
    assert report["recommendation"]["state"] == "BUY_SCENARIO"


def test_majority_wait_blocks_a_buy_and_rejects_invented_prices():
    def ask(reviewer, _brief):
        if reviewer["id"] == "gpt":
            return {"id": "gpt", "label": "GPT", "model": "gpt-test", "status": "answered", "stance": "wait", "note": "Wait. Price is 9999.99."}
        stance = "wait"
        return {"id": reviewer["id"], "label": reviewer["label"], "model": reviewer["model"], "status": "answered", "stance": stance, "note": "Neither plan is confirmed."}

    # The injected ask bypasses the number check, so run the real parser path for the invented price separately.
    report = _report()
    panel = review(report, _reviewers(), ask=ask, cache_path=None)
    assert panel["consensus"] == "wait"
    report["language_models"] = panel
    # Apply only the gate portion by calling apply with a settings object and a pre-seeded cache is heavier.
    # Call the gate through a one-reviewer fake by reusing apply after monkeypatching review is unnecessary:
    from core.ai_orchestrator.panel import _comment_allowed

    assert _comment_allowed("Wait. Price is 9999.99.", {"price": 3525.78}) is False
    assert _comment_allowed("Last price is 3525.78.", {"price": 3525.78}) is True

    def honest(reviewer, _brief):
        return {"id": reviewer["id"], "label": reviewer["label"], "model": reviewer["model"], "status": "answered", "stance": "wait", "note": "Neither plan is a setup."}

    panel = review(report, _reviewers(), ask=honest, cache_path=None)
    report = _report()
    report["language_models"] = panel
    # Reproduce the gate the same way production does after review().
    from core.ai_orchestrator import panel as panel_module

    original = panel_module.review
    panel_module.review = lambda *_args, **_kwargs: panel
    try:
        apply_language_panel(report, type("S", (), {})())
    finally:
        panel_module.review = original
    assert report["recommendation"]["state"] == "WAIT"
    assert report["recommendation"]["entry_zone"]["low"] == 3510.0
    assert report["recommendation"]["stop_reference"] == 3490.0
