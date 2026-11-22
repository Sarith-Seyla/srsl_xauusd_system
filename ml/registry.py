from __future__ import annotations

# Research catalog. Only rules_baseline is allowed to affect a live report.
# Other rows are not installed or not validated, so they contribute no direction.
CATALOG = [
    {
        "id": "rules-confluence-1.0.0",
        "family": "rules",
        "task": "setup quality",
        "status": "active",
        "note": "Transparent weighted checklist. Not a trained probability.",
    },
    {"id": "logistic-regression", "family": "traditional_ml", "task": "direction baseline", "status": "not_promoted", "note": "Harness exists. No walk-forward gold model is deployed."},
    {"id": "xgboost", "family": "traditional_ml", "task": "setup classification", "status": "not_installed", "note": "Candidate only. Do not treat as a live vote."},
    {"id": "lightgbm", "family": "traditional_ml", "task": "setup classification", "status": "not_installed", "note": "Candidate only."},
    {"id": "catboost", "family": "traditional_ml", "task": "regime classification", "status": "not_installed", "note": "Candidate only."},
    {"id": "random-forest", "family": "traditional_ml", "task": "benchmark", "status": "not_installed", "note": "Candidate only."},
    {"id": "extra-trees", "family": "traditional_ml", "task": "benchmark", "status": "not_installed", "note": "Candidate only."},
    {"id": "svm", "family": "traditional_ml", "task": "classification", "status": "not_installed", "note": "Candidate only."},
    {"id": "lstm", "family": "deep_learning", "task": "sequence", "status": "not_installed", "note": "Not used. Needs a validated dataset first."},
    {"id": "gru", "family": "deep_learning", "task": "sequence", "status": "not_installed", "note": "Not used."},
    {"id": "tcn", "family": "deep_learning", "task": "sequence", "status": "not_installed", "note": "Not used."},
    {"id": "transformer-ts", "family": "deep_learning", "task": "sequence", "status": "not_installed", "note": "Not used."},
    {"id": "arima", "family": "forecast", "task": "baseline forecast", "status": "not_installed", "note": "Not a live signal."},
    {"id": "nbeats", "family": "forecast", "task": "neural forecast", "status": "not_installed", "note": "Not a live signal."},
    {"id": "tft", "family": "forecast", "task": "multi-horizon", "status": "not_installed", "note": "Not a live signal."},
    {"id": "prophet", "family": "forecast", "task": "seasonality baseline", "status": "not_installed", "note": "Not an intraday signal."},
    {"id": "llm-explainer", "family": "language", "task": "explanation", "status": "optional", "note": "Explains validated numbers when an API key is set. It does not choose prices."},
]


def registry() -> dict:
    active = [item for item in CATALOG if item["status"] == "active"]
    return {
        "models": CATALOG,
        "eligible": len(active),
        "agreement": None,
        "statement": (
            f"{len(active)} of {len(CATALOG)} catalog entries are allowed to affect the live report. "
            "Agreement across unvalidated models is not shown."
        ),
    }
