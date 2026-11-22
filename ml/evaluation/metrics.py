from __future__ import annotations

import numpy as np


def chronological_split(n: int, train: float = 0.7, validation: float = 0.15) -> dict:
    if n < 10:
        raise ValueError("Need at least 10 rows for a chronological split.")
    train_end = int(n * train)
    validation_end = int(n * (train + validation))
    validation_end = min(max(validation_end, train_end + 1), n - 1)
    return {
        "train": (0, train_end),
        "validation": (train_end, validation_end),
        "test": (validation_end, n),
    }


def walk_forward(n: int, train_size: int, test_size: int) -> list[tuple[range, range]]:
    folds = []
    start = 0
    while start + train_size + test_size <= n:
        train = range(start, start + train_size)
        test = range(start + train_size, start + train_size + test_size)
        folds.append((train, test))
        start += test_size
    return folds


def classification_metrics(y_true, y_pred) -> dict:
    true = np.asarray(y_true)
    pred = np.asarray(y_pred)
    labels = sorted(set(true.tolist()) | set(pred.tolist()))
    matrix = []
    for label in labels:
        matrix.append([int(np.sum((true == label) & (pred == other))) for other in labels])
    correct = int(np.sum(true == pred))
    per_label = []
    for label in labels:
        tp = int(np.sum((pred == label) & (true == label)))
        fp = int(np.sum((pred == label) & (true != label)))
        fn = int(np.sum((pred != label) & (true == label)))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label.append({"label": label, "precision": precision, "recall": recall, "f1": f1, "support": int(np.sum(true == label))})
    recalls = [item["recall"] for item in per_label] or [0]
    return {
        "accuracy": correct / len(true) if len(true) else 0.0,
        "balanced_accuracy": float(np.mean(recalls)),
        "per_label": per_label,
        "confusion_matrix": {"labels": labels, "matrix": matrix},
        "sample_size": int(len(true)),
    }


def regression_metrics(y_true, y_pred) -> dict:
    true = np.asarray(y_true, dtype=float)
    pred = np.asarray(y_pred, dtype=float)
    error = pred - true
    direction = np.sign(true) == np.sign(pred)
    return {
        "mae": float(np.mean(np.abs(error))) if len(true) else None,
        "rmse": float(np.sqrt(np.mean(error**2))) if len(true) else None,
        "directional_accuracy": float(np.mean(direction)) if len(true) else None,
        "sample_size": int(len(true)),
    }
