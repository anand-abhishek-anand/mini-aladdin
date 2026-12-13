"""Why does the model say what it says? (pure: no database, no MLflow)

Two different questions, two different tools:

* **SHAP values** answer "what did the *model* use?". For one forecast they split the gap between
  the model's average output (the base value) and this output into one number per feature:

      model output = base value + shap_1 + shap_2 + ... + shap_20      (exact, checked here)

  Averaging |shap| over many rows gives the overall importance.
* **Permutation importance** answers "what actually *helps*?". Shuffle one feature in a test
  block the model never saw and measure how much worse its forecasts get. A model can lean on a
  feature (large SHAP) that does not improve its forecasts (permutation importance near zero).

Both describe the model, not the market: neither says that a feature *causes* volatility.

The additive scale is the model's own: log volatility, or log-odds. exp(shap) is therefore an exact
*multiplier* on the volatility (or on the odds), which is how effects are shown to people.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from app.ml import models as m
from app.ml.features import FEATURES
from app.ml.training import Evaluation, labelled

GLOBAL_WINDOW_DAYS = 252
PERMUTATION_REPEATS = 5
ADDITIVITY_TOLERANCE = 1e-3  # trees work in 32-bit floats; 0.001 log units is 0.1%

GROUP_LABELS: dict[str, str] = {
    "volatility": "The stock's own volatility",
    "returns": "Recent returns",
    "trend": "Trend and drawdown",
    "market": "Market conditions and beta",
    "volume": "Trading volume",
}
# Families of features that measure nearly the same thing. SHAP divides the credit between near
# copies somewhat arbitrarily, but the family's total is stable, so it is the better first read.
FEATURE_GROUPS: dict[str, str] = {
    "ret_1d": "returns",
    "ret_5d": "returns",
    "ret_21d": "returns",
    "ret_63d": "returns",
    "rel_ret_5d": "returns",
    "rel_ret_21d": "returns",
    "rel_ret_63d": "returns",
    "vol_5d": "volatility",
    "vol_21d": "volatility",
    "vol_63d": "volatility",
    "vol_ratio_5_63": "volatility",
    "ewma_vol": "volatility",
    "downside_vol_63d": "volatility",
    "drawdown_252d": "trend",
    "ma_gap_50d": "trend",
    "rsi_14": "trend",
    "beta_63d": "market",
    "mkt_ret_21d": "market",
    "mkt_vol_21d": "market",
    "volume_ratio_5_63": "volume",
}


class ExplanationError(RuntimeError):
    """The contributions do not add up to the model's output, so they must not be shown."""


@dataclass(frozen=True)
class ShapResult:
    base: float  # the model's average output, on its additive scale
    values: pd.DataFrame  # rows x FEATURES, same scale
    output: np.ndarray  # base + row sums = the model's raw output


def raw_output(predictor: m.Learned, x: pd.DataFrame) -> np.ndarray:
    """The model's output on its additive scale: log volatility, or log-odds."""
    prediction = predictor.predict(x)
    if predictor.kind is m.TaskKind.REGRESSION:
        return prediction
    p = np.clip(prediction.astype(float), 1e-12, 1 - 1e-12)
    return np.asarray(np.log(p / (1 - p)))


def shap_values(predictor: m.Learned, x: pd.DataFrame) -> ShapResult:
    """Exact SHAP values for a learned model, verified to add up to its output.

    Trees: TreeSHAP, with the training rows that reached each branch as the reference.
    Linear models: coefficient x (standardised value), i.e. the distance from the training mean.
    """
    import shap  # slow to import: only when an explanation is computed

    data = x[list(FEATURES)].to_numpy(dtype=float)
    estimator: Any = predictor.estimator
    if isinstance(estimator, Pipeline):
        # StandardScaler makes the training mean zero, so a zero row *is* the average stock.
        data = estimator[:-1].transform(data)
        explainer = shap.LinearExplainer(estimator[-1], np.zeros((1, data.shape[1])))
    else:
        explainer = shap.TreeExplainer(estimator)
    values = np.asarray(explainer.shap_values(data), dtype=float)
    base = float(np.ravel(explainer.expected_value)[0])
    output = raw_output(predictor, x)
    gap = float(np.max(np.abs(base + values.sum(axis=1) - output))) if len(x) else 0.0
    if not gap <= ADDITIVITY_TOLERANCE:  # also catches NaN
        raise ExplanationError(
            f"SHAP values miss the model output by {gap:.4g} (tolerance {ADDITIVITY_TOLERANCE})"
        )
    return ShapResult(base, pd.DataFrame(values, index=x.index, columns=list(FEATURES)), output)


def recent_rows(dataset: pd.DataFrame, days: int = GLOBAL_WINDOW_DAYS) -> pd.DataFrame:
    """Feature rows of the last `days` trading days: the reference for 'high' and 'low'."""
    dates = dataset.index.get_level_values("date")
    keep = np.sort(dates.unique())[-days:]
    return dataset[dates >= keep[0]][list(FEATURES)]


def local_explanations(
    predictor: m.Learned, rows: pd.DataFrame, reference: pd.DataFrame
) -> list[dict[str, Any]]:
    """One JSON-ready explanation per row, in row order."""
    x = rows[list(FEATURES)]
    result = shap_values(predictor, x)
    sorted_reference = {f: np.sort(reference[f].to_numpy(dtype=float)) for f in FEATURES}
    explanations = []
    for i in range(len(x)):
        features = {}
        for f in FEATURES:
            value = float(x[f].iloc[i])
            ordered = sorted_reference[f]
            features[f] = {
                "value": value,
                "shap": float(result.values[f].iloc[i]),
                # Share of last year's stock-days with a value at or below this one.
                "percentile": float(np.searchsorted(ordered, value, side="right") / len(ordered)),
            }
        explanations.append(
            {"base": result.base, "output": float(result.output[i]), "features": features}
        )
    return explanations


def _direction(values: pd.Series, shap: pd.Series) -> float | None:
    """Rank correlation between a feature and its SHAP values: +1 = higher always raises the
    output, -1 = higher always lowers it, near 0 = no single direction. None if constant."""
    a, b = values.rank(), shap.round(12).rank()
    if a.nunique() < 2 or b.nunique() < 2:
        return None
    return float(a.corr(b))


def global_shap(predictor: m.Learned, rows: pd.DataFrame) -> dict[str, Any]:
    """Mean |SHAP| per feature and per family over `rows` (a year of stock-days)."""
    result = shap_values(predictor, rows)
    values = result.values
    families = values.T.groupby(FEATURE_GROUPS).sum().T  # signed sums first, then |.|
    dates = rows.index.get_level_values("date")
    return {
        "base": result.base,
        "rows": len(rows),
        "start": str(dates.min().date()),
        "end": str(dates.max().date()),
        "features": {
            f: {
                "mean_abs_shap": float(values[f].abs().mean()),
                "direction": _direction(rows[f], values[f]),
            }
            for f in FEATURES
        },
        "groups": {g: {"mean_abs_shap": float(families[g].abs().mean())} for g in GROUP_LABELS},
    }


def permutation_importance(
    dataset: pd.DataFrame, evaluation: Evaluation, name: str, seed: int
) -> dict[str, Any]:
    """Rise in out-of-sample loss when a feature (or a whole family) is shuffled.

    Each fold's own model is scored on its own test block, which it never saw. A family is
    shuffled with one shared permutation: shuffling only `vol_21d` hurts little when `vol_63d`
    still carries the same information, which would make both look useless.
    """
    spec = evaluation.spec
    rows = labelled(dataset, spec)
    dates = rows.index.get_level_values("date")
    rng = np.random.default_rng(seed)
    targets = {f"feature:{f}": [f] for f in FEATURES} | {
        f"group:{g}": [f for f in FEATURES if FEATURE_GROUPS[f] == g] for g in GROUP_LABELS
    }
    rises: dict[str, list[float]] = {key: [] for key in targets}
    for fold, predictor in zip(evaluation.folds, evaluation.fitted[name], strict=True):
        inside = (dates >= pd.Timestamp(fold.test_start)) & (dates <= pd.Timestamp(fold.test_end))
        test = rows[inside]
        x, y = test[list(FEATURES)], test[spec.target].to_numpy(dtype=float)

        def loss(
            frame: pd.DataFrame, predictor: m.Predictor = predictor, y: np.ndarray = y
        ) -> float:
            return m.score(spec, y, predictor.predict(frame))[spec.primary_metric]

        intact = loss(x)
        shuffles = [rng.permutation(len(x)) for _ in range(PERMUTATION_REPEATS)]
        for key, columns in targets.items():
            losses = []
            for order in shuffles:
                shuffled = x.copy()
                shuffled[columns] = x[columns].to_numpy()[order]
                losses.append(loss(shuffled))
            rises[key].append(float(np.mean(losses)) - intact)

    def entry(key: str) -> dict[str, Any]:
        per_fold = rises[key]
        return {
            "loss_increase": float(np.mean(per_fold)),
            "folds_helped": sum(v > 0 for v in per_fold),
        }

    return {
        "metric": spec.primary_metric,
        "repeats": PERMUTATION_REPEATS,
        "folds": len(evaluation.folds),
        "features": {f: entry(f"feature:{f}") for f in FEATURES},
        "groups": {g: entry(f"group:{g}") for g in GROUP_LABELS},
    }


def effect(shap: float) -> float:
    """Relative effect on the volatility (or the odds): +0.08 means 'multiplies it by 1.08'."""
    return math.expm1(shap)


def to_output(kind: m.TaskKind, raw: float) -> float:
    """From the additive scale to the units shown: annualised volatility, or a probability."""
    return math.exp(raw) if kind is m.TaskKind.REGRESSION else 1 / (1 + math.exp(-raw))
