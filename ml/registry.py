from __future__ import annotations

# Shown only before the first analysis of a candle. After that, the live ensemble report replaces this list.
CATALOG = [
    {
        "id": "rules-confluence-1.0.0",
        "family": "rules",
        "task": "setup quality",
        "package": None,
        "status": "active",
        "note": "Transparent weighted checklist. Not a trained probability.",
    },
    {"id": "logistic-regression", "family": "traditional_ml", "task": "direction baseline", "package": "sklearn"},
    {"id": "random-forest", "family": "traditional_ml", "task": "benchmark", "package": "sklearn"},
    {"id": "extra-trees", "family": "traditional_ml", "task": "benchmark", "package": "sklearn"},
    {"id": "svm", "family": "traditional_ml", "task": "classification", "package": "sklearn"},
    {"id": "xgboost", "family": "traditional_ml", "task": "setup classification", "package": "xgboost"},
    {"id": "lightgbm", "family": "traditional_ml", "task": "setup classification", "package": "lightgbm"},
    {"id": "catboost", "family": "traditional_ml", "task": "regime classification", "package": "catboost"},
    {"id": "lstm", "family": "deep_learning", "task": "sequence", "package": "torch"},
    {"id": "gru", "family": "deep_learning", "task": "sequence", "package": "torch"},
    {"id": "tcn", "family": "deep_learning", "task": "sequence", "package": "torch"},
    {"id": "transformer-ts", "family": "deep_learning", "task": "sequence", "package": "torch"},
    {"id": "nbeats", "family": "forecast", "task": "neural forecast", "package": "torch"},
    {"id": "tft", "family": "forecast", "task": "multi-horizon", "package": "torch"},
    {"id": "arima", "family": "forecast", "task": "baseline forecast", "package": "statsmodels"},
    {"id": "prophet", "family": "forecast", "task": "seasonality baseline", "package": "prophet"},
    {"id": "llm-explainer", "family": "language", "task": "explanation", "package": None, "status": "optional", "note": "Explains validated numbers when an API key is set. It does not choose prices."},
]

_READY = "Fits on past H1 bars during analysis and votes only if that test beats a constant baseline. It does not set entry, stop, or target prices."


def registry() -> dict:
    models = [_status(item) for item in CATALOG]
    ready = sum(1 for item in models if item["status"] == "ready")
    return {
        "models": models,
        "eligible": 0,
        "agreement": None,
        "statement": (
            f"{ready} models are installed and will train on the next analysis. "
            "None of them has voted yet. The rules checklist remains the decision until a finished run attaches votes."
        ),
    }


def _status(item: dict) -> dict:
    row = dict(item)
    package = row.pop("package", None)
    if row.get("status") in {"active", "optional"}:
        return row
    if package and not _installed(package):
        row["status"] = "not_installed"
        row["note"] = f"Install {package} to let this model train on the next analysis."
        return row
    row["status"] = "ready"
    row["note"] = _READY
    return row


def _installed(package: str) -> bool:
    try:
        __import__(package)
    except ImportError:
        return False
    return True
