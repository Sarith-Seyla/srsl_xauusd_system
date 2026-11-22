from __future__ import annotations

from ml.evaluation.metrics import chronological_split, classification_metrics


def train_logistic_baseline(features, labels) -> dict:
    """Fit a leakage-safe baseline on a caller-supplied matrix.

    The live analyst does not call this. A result here is an experiment, not a promoted model.
    Install the research extra before calling it: pip install -e ".[research]"
    """
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    rows = len(features)
    splits = chronological_split(rows)
    train_slice = slice(*splits["train"])
    test_slice = slice(*splits["test"])
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500))
    model.fit(features[train_slice], labels[train_slice])
    predictions = model.predict(features[test_slice])
    return {
        "status": "experiment",
        "promoted": False,
        "splits": splits,
        "metrics": classification_metrics(labels[test_slice], predictions),
        "note": "Chronological test metrics only. This model is not deployed.",
    }
