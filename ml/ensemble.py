from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np

from ml.dataset import WINDOW, supervised_matrix
from ml.evaluation.metrics import chronological_split

logger = logging.getLogger(__name__)

CACHE = Path("data/ensemble_cache.json")
# A model plan requires a real edge, not a result a coin flip could match.
MIN_ACCURACY = 0.55
MIN_EDGE = 0.03
DECISIVE = 0.60
MIN_VOTERS = 4
MIN_AGREEMENT = 0.75
_MEMORY: dict = {"key": None, "report": None}


def current_report() -> dict | None:
    return _MEMORY.get("report")


def evaluate(candles) -> dict:
    """Train every available model on past H1 bars and vote on the latest bar.

    A model votes only when its chronological test accuracy beats a constant baseline.
    Entry, stop, and target prices are not produced here.
    """
    key = _key(candles)
    if _MEMORY.get("key") == key and _MEMORY.get("report"):
        return _MEMORY["report"]
    cached = _read_cache(key)
    if cached:
        _MEMORY.update(key=key, report=cached)
        return cached
    report = _train(candles)
    _MEMORY.update(key=key, report=report)
    _write_cache(key, report)
    return report


def _train(candles) -> dict:
    dataset = supervised_matrix(candles)
    if dataset is None:
        return _empty("Not enough H1 history to train a chronological model.")
    features = dataset["features"]
    labels = dataset["labels"]
    splits = chronological_split(len(labels))
    train = slice(*splits["train"])
    test = slice(*splits["test"])
    baseline = _baseline(labels[train], labels[test])
    rows = [_fit_model(name, features, labels, dataset["live"], train, test, baseline) for name in MODEL_NAMES]
    eligible = [row for row in rows if row["status"] == "voting"]
    vote = _vote(eligible)
    favoring = 0 if not vote else sum(1 for row in eligible if row["direction"] == vote["direction"])
    marginal = sum(1 for row in rows if row["status"] == "marginal")
    if vote and vote.get("strong"):
        statement = (
            f"{favoring} of {len(eligible)} models clear the quality bar and favor {vote['direction']}. "
            f"Each has test accuracy of at least {MIN_ACCURACY:.2f}."
        )
    elif vote:
        statement = (
            f"{favoring} of {len(eligible)} models lean {vote['direction']}, with {marginal} more only marginally above the baseline. "
            f"A model plan needs at least {MIN_VOTERS} models, accuracy of at least {MIN_ACCURACY:.2f}, "
            f"and {int(MIN_AGREEMENT * 100)}% agreement."
        )
    else:
        statement = (
            "No model cleared the quality bar on the held-out period, so there is no model plan. "
            f"A vote needs test accuracy of at least {MIN_ACCURACY:.2f} and a {MIN_EDGE:.2f} edge over the baseline."
        )
    return {
        "timeframe": "H1",
        "horizon_bars": dataset["horizon_bars"],
        "sample_size": int(len(labels)),
        "test_size": int(splits["test"][1] - splits["test"][0]),
        "baseline_balanced_accuracy": baseline,
        "models": rows,
        "eligible": len(eligible),
        "vote": vote,
        "agreement": None if not eligible else round(favoring / len(eligible), 2),
        "statement": statement + " These votes are not a win probability, and they do not set entry, stop, or target prices.",
    }


MODEL_NAMES = [
    "logistic-regression",
    "random-forest",
    "extra-trees",
    "svm",
    "xgboost",
    "lightgbm",
    "catboost",
    "lstm",
    "gru",
    "tcn",
    "transformer-ts",
    "nbeats",
    "tft",
    "arima",
    "prophet",
]


def _fit_model(name, features, labels, live, train, test, baseline) -> dict:
    try:
        probability = _predict(name, features, labels, live, train)
    except ImportError as exc:
        return _row(name, "not_installed", note=f"Install the package to enable this model ({exc.name or name}).")
    except Exception as exc:
        logger.warning("model %s failed: %s", name, exc)
        return _row(name, "failed", note=str(exc)[:240])
    if probability is None:
        return _row(name, "failed", note="The model returned no prediction.")
    direction = _direction(probability)
    accuracy = probability["test_balanced_accuracy"]
    weight = round(max(0.0, accuracy - max(0.5, baseline)), 4)
    status = _status(accuracy, baseline, direction)
    return _row(
        name,
        status,
        direction=direction,
        probability=round(float(probability["live"]), 4),
        balanced_accuracy=round(float(accuracy), 4),
        weight=weight,
        note=probability.get("note") or "Chronological test. The live value is P(up) over the next 4 H1 bars, not a calibrated win probability.",
    )


def _predict(name, features, labels, live, train, test_slice=None):
    # test slice is recovered by the caller through labels length; kept inside each trainer.
    del test_slice
    trainers = {
        "logistic-regression": _sklearn_linear,
        "random-forest": _sklearn_forest,
        "extra-trees": _sklearn_extra,
        "svm": _sklearn_svm,
        "xgboost": _xgboost,
        "lightgbm": _lightgbm,
        "catboost": _catboost,
        "lstm": lambda f, y, live, train: _torch_sequence("lstm", f, y, live, train),
        "gru": lambda f, y, live, train: _torch_sequence("gru", f, y, live, train),
        "tcn": lambda f, y, live, train: _torch_sequence("tcn", f, y, live, train),
        "transformer-ts": lambda f, y, live, train: _torch_sequence("transformer", f, y, live, train),
        "nbeats": lambda f, y, live, train: _torch_sequence("nbeats", f, y, live, train),
        "tft": lambda f, y, live, train: _torch_sequence("tft", f, y, live, train),
        "arima": _arima,
        "prophet": _prophet,
    }
    return trainers[name](features, labels, live, train)


def _tabular_result(model, features, labels, live, train, note: str) -> dict:
    train_labels = labels[train]
    if len(np.unique(train_labels)) < 2:
        raise RuntimeError("The training window contains only one class, so this classifier has nothing to separate.")
    model.fit(features[train], train_labels)
    test = slice(train.stop, len(labels))
    predicted = model.predict(features[test])
    live_probability = _positive_probability(model, live.reshape(1, -1))
    return {
        "live": live_probability,
        "test_balanced_accuracy": _balanced_accuracy(labels[test], predicted),
        "note": note,
    }


def _sklearn_linear(features, labels, live, train):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=400))
    return _tabular_result(model, features, labels, live, train, "Logistic regression baseline.")


def _sklearn_forest(features, labels, live, train):
    from sklearn.ensemble import RandomForestClassifier

    model = RandomForestClassifier(n_estimators=80, max_depth=4, min_samples_leaf=20, random_state=7, n_jobs=1)
    return _tabular_result(model, features, labels, live, train, "Random forest on the same causal features.")


def _sklearn_extra(features, labels, live, train):
    from sklearn.ensemble import ExtraTreesClassifier

    model = ExtraTreesClassifier(n_estimators=80, max_depth=4, min_samples_leaf=20, random_state=7, n_jobs=1)
    return _tabular_result(model, features, labels, live, train, "Extra trees benchmark.")


def _sklearn_svm(features, labels, live, train):
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.svm import LinearSVC

    model = CalibratedClassifierCV(
        make_pipeline(StandardScaler(), LinearSVC(random_state=7)),
        ensemble=False,
        cv=3,
    )
    return _tabular_result(model, features, labels, live, train, "Linear SVM with Platt scaling.")


def _xgboost(features, labels, live, train):
    from xgboost import XGBClassifier

    model = XGBClassifier(
        n_estimators=80,
        max_depth=3,
        learning_rate=0.08,
        subsample=0.9,
        random_state=7,
        n_jobs=1,
        verbosity=0,
    )
    return _tabular_result(model, features, labels, live, train, "XGBoost classifier.")


def _lightgbm(features, labels, live, train):
    from lightgbm import LGBMClassifier

    model = LGBMClassifier(n_estimators=80, max_depth=3, learning_rate=0.08, subsample=0.9, random_state=7, verbose=-1)
    return _tabular_result(model, features, labels, live, train, "LightGBM classifier.")


def _catboost(features, labels, live, train):
    from catboost import CatBoostClassifier

    model = CatBoostClassifier(iterations=80, depth=3, learning_rate=0.08, random_seed=7, verbose=False, allow_writing_files=False)
    return _tabular_result(model, features, labels, live, train, "CatBoost classifier.")


def _torch_sequence(kind, features, labels, live, train):
    import torch
    from torch import nn

    torch.manual_seed(7)
    torch.set_num_threads(1)
    windows, window_labels = _windows(features, labels)
    # Window i corresponds to labeled row WINDOW-1+i.
    labeled_index = np.arange(WINDOW - 1, len(labels))
    train_mask = labeled_index < train.stop
    test_mask = labeled_index >= train.stop
    if train_mask.sum() < 40 or test_mask.sum() < 10:
        raise RuntimeError("Not enough windows for a sequence model.")
    scaler_mean = features[train].mean(axis=0)
    scaler_scale = features[train].std(axis=0)
    scaler_scale[scaler_scale == 0] = 1
    windows = (windows - scaler_mean) / scaler_scale
    live_window = (np.vstack([features[-(WINDOW - 1):], live]) - scaler_mean) / scaler_scale
    model = _network(kind, features.shape[1])
    optimizer = torch.optim.Adam(model.parameters(), lr=0.01)
    loss_fn = nn.BCEWithLogitsLoss()
    x_train = torch.tensor(windows[train_mask][-800:], dtype=torch.float32)
    y_train = torch.tensor(window_labels[train_mask][-800:], dtype=torch.float32)
    model.train()
    for _ in range(4):
        optimizer.zero_grad()
        loss = loss_fn(model(x_train).squeeze(-1), y_train)
        loss.backward()
        optimizer.step()
    model.eval()
    with torch.no_grad():
        test_probability = torch.sigmoid(model(torch.tensor(windows[test_mask], dtype=torch.float32))).squeeze(-1).numpy()
        live_probability = float(torch.sigmoid(model(torch.tensor(live_window[None, :], dtype=torch.float32))).item())
    predicted = (test_probability >= 0.5).astype(int)
    return {
        "live": live_probability,
        "test_balanced_accuracy": _balanced_accuracy(window_labels[test_mask], predicted),
        "note": f"Compact {kind} trained for 4 epochs on causal windows. This is a small research model, not a production deep-learning stack.",
    }


def _network(kind: str, features: int):
    from torch import nn

    if kind == "lstm":
        return _Recurrent("LSTM", features)
    if kind == "gru":
        return _Recurrent("GRU", features)
    if kind == "tcn":
        return _TCN(features)
    if kind == "transformer":
        return _Transformer(features)
    if kind == "nbeats":
        return _NBeats(features)
    if kind == "tft":
        return _TemporalFusion(features)
    raise KeyError(kind)


class _Recurrent:
    def __init__(self, cell: str, features: int):
        from torch import nn

        recurrent = nn.LSTM(features, 16, batch_first=True) if cell == "LSTM" else nn.GRU(features, 16, batch_first=True)
        self.module = nn.Sequential()
        self.recurrent = recurrent
        self.head = nn.Linear(16, 1)
        self.parameters = lambda: list(self.recurrent.parameters()) + list(self.head.parameters())

    def train(self):
        self.recurrent.train()
        self.head.train()

    def eval(self):
        self.recurrent.eval()
        self.head.eval()

    def __call__(self, batch):
        output, _ = self.recurrent(batch)
        return self.head(output[:, -1, :])


class _TCN:
    def __init__(self, features: int):
        from torch import nn

        self.net = nn.Sequential(
            nn.Conv1d(features, 16, kernel_size=3, padding=2, dilation=1),
            nn.ReLU(),
            nn.Conv1d(16, 16, kernel_size=3, padding=4, dilation=2),
            nn.ReLU(),
            nn.AdaptiveAvgPool1d(1),
        )
        self.head = nn.Linear(16, 1)

    def parameters(self):
        return list(self.net.parameters()) + list(self.head.parameters())

    def train(self):
        self.net.train()
        self.head.train()

    def eval(self):
        self.net.eval()
        self.head.eval()

    def __call__(self, batch):
        hidden = self.net(batch.transpose(1, 2)).squeeze(-1)
        return self.head(hidden)


class _Transformer:
    def __init__(self, features: int):
        from torch import nn

        layer = nn.TransformerEncoderLayer(d_model=features, nhead=1 if features == 1 else 2, dim_feedforward=32, batch_first=True, dropout=0.0)
        self.encoder = nn.TransformerEncoder(layer, num_layers=1)
        self.head = nn.Linear(features, 1)

    def parameters(self):
        return list(self.encoder.parameters()) + list(self.head.parameters())

    def train(self):
        self.encoder.train()
        self.head.train()

    def eval(self):
        self.encoder.eval()
        self.head.eval()

    def __call__(self, batch):
        encoded = self.encoder(batch)
        return self.head(encoded[:, -1, :])


class _NBeats:
    def __init__(self, features: int):
        from torch import nn

        width = features * WINDOW
        self.net = nn.Sequential(nn.Linear(width, 32), nn.ReLU(), nn.Linear(32, 32), nn.ReLU(), nn.Linear(32, 1))

    def parameters(self):
        return self.net.parameters()

    def train(self):
        self.net.train()

    def eval(self):
        self.net.eval()

    def __call__(self, batch):
        return self.net(batch.reshape(batch.shape[0], -1))


class _TemporalFusion:
    def __init__(self, features: int):
        from torch import nn

        self.recurrent = nn.GRU(features, 16, batch_first=True)
        self.score = nn.Linear(16, 1)
        self.head = nn.Linear(16, 1)

    def parameters(self):
        return list(self.recurrent.parameters()) + list(self.score.parameters()) + list(self.head.parameters())

    def train(self):
        self.recurrent.train()
        self.score.train()
        self.head.train()

    def eval(self):
        self.recurrent.eval()
        self.score.eval()
        self.head.eval()

    def __call__(self, batch):
        import torch

        output, _ = self.recurrent(batch)
        weights = torch.softmax(self.score(output).squeeze(-1), dim=1)
        context = (output * weights.unsqueeze(-1)).sum(dim=1)
        return self.head(context)


def _windows(features, labels):
    rows = [features[index - WINDOW + 1 : index + 1] for index in range(WINDOW - 1, len(labels))]
    return np.stack(rows), labels[WINDOW - 1 :]


def _arima(features, labels, live, train):
    from statsmodels.tsa.arima.model import ARIMA

    series = features[train, 0]
    fitted = ARIMA(series, order=(2, 0, 1)).fit()
    ahead = min(40, len(labels) - train.stop)
    forecast = np.asarray(fitted.forecast(ahead), dtype=float)
    live_probability = 1 / (1 + np.exp(-float(forecast[0]) * 50))
    predicted = (forecast > 0).astype(int)
    return {
        "live": float(live_probability),
        "test_balanced_accuracy": _balanced_accuracy(labels[train.stop : train.stop + ahead], predicted),
        "note": "ARIMA forecast of the one-bar return, scored against the later up or down label. It does not set a price.",
    }


def _prophet(features, labels, live, train):
    import pandas as pd
    from prophet import Prophet

    frame = pd.DataFrame(
        {
            "ds": pd.date_range("2020-01-01", periods=len(features[train]), freq="h"),
            "y": features[train, 0],
        }
    )
    model = Prophet(daily_seasonality=False, weekly_seasonality=False, yearly_seasonality=False)
    model.fit(frame.tail(240))
    ahead = min(24, len(labels) - train.stop)
    future = model.make_future_dataframe(periods=ahead, freq="h")
    forecast = model.predict(future)["yhat"].iloc[-ahead:].to_numpy()
    return {
        "live": float(1 / (1 + np.exp(-float(forecast[-1]) * 50))),
        "test_balanced_accuracy": _balanced_accuracy(labels[train.stop : train.stop + ahead], (forecast > 0).astype(int)),
        "note": "Prophet fit on recent one-bar returns. It does not choose a price level.",
    }


def _positive_probability(model, row) -> float:
    if hasattr(model, "predict_proba"):
        return float(model.predict_proba(row)[0, 1])
    prediction = float(model.predict(row)[0])
    return prediction


def _status(accuracy: float, baseline: float, direction: str) -> str:
    edge = accuracy - max(0.5, baseline)
    if edge >= MIN_EDGE and accuracy >= MIN_ACCURACY and direction in ("bullish", "bearish"):
        return "voting"
    if edge > 0:
        return "marginal"
    return "trained_below_baseline"


def _direction(probability: dict) -> str:
    value = probability["live"]
    if value >= DECISIVE:
        return "bullish"
    if value <= 1 - DECISIVE:
        return "bearish"
    return "neutral"


def _baseline(train_labels, test_labels) -> float:
    majority = 1 if train_labels.mean() >= 0.5 else 0
    predicted = np.full(len(test_labels), majority)
    return round(_balanced_accuracy(test_labels, predicted), 4)


def _balanced_accuracy(truth, predicted) -> float:
    scores = []
    for label in (0, 1):
        mask = np.asarray(truth) == label
        if mask.sum() == 0:
            continue
        scores.append(float((np.asarray(predicted)[mask] == label).mean()))
    return float(np.mean(scores)) if scores else 0.0


def _vote(eligible: list[dict]) -> dict | None:
    bullish = sum(row["weight"] for row in eligible if row["direction"] == "bullish")
    bearish = sum(row["weight"] for row in eligible if row["direction"] == "bearish")
    total = bullish + bearish
    if total <= 0:
        return None
    if bullish == bearish:
        return None
    direction = "bullish" if bullish > bearish else "bearish"
    favoring = sum(1 for row in eligible if row["direction"] == direction)
    agreement = favoring / len(eligible)
    weight = max(bullish, bearish) / total
    return {
        "direction": direction,
        "weight": round(weight, 4),
        "eligible": len(eligible),
        "strong": len(eligible) >= MIN_VOTERS and agreement >= MIN_AGREEMENT and weight >= MIN_AGREEMENT,
    }


def _row(name, status, direction=None, probability=None, balanced_accuracy=None, weight=0, note=""):
    return {
        "id": name,
        "status": status,
        "direction": direction,
        "probability_up": probability,
        "balanced_accuracy": balanced_accuracy,
        "weight": weight,
        "note": note,
    }


def _empty(reason: str) -> dict:
    return {
        "timeframe": "H1",
        "horizon_bars": 4,
        "sample_size": 0,
        "models": [_row(name, "unavailable", note=reason) for name in MODEL_NAMES],
        "eligible": 0,
        "vote": None,
        "agreement": None,
        "statement": reason,
    }


def _key(candles) -> str:
    if not candles:
        return "empty"
    last = candles[-1]
    return f"ensemble-5|{_libraries()}|{len(candles)}|{last.timestamp.isoformat()}|{last.close}"


def _libraries() -> str:
    available = []
    for name in ("sklearn", "xgboost", "lightgbm", "catboost", "statsmodels", "torch", "prophet"):
        try:
            __import__(name)
        except ImportError:
            continue
        available.append(name)
    return ",".join(available)


def _read_cache(key: str) -> dict | None:
    if not CACHE.exists():
        return None
    try:
        payload = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if payload.get("key") != key:
        return None
    return payload.get("report")


def _write_cache(key: str, report: dict) -> None:
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps({"key": key, "report": report}), encoding="utf-8")
    except OSError:
        logger.warning("could not write ensemble cache")
