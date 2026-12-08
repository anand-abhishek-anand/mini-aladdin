"""The two prediction tasks, their candidate models, baselines and scoring rules.

Every task has *naive baselines*: rules with no learning at all. A model is only useful if it
beats them on data it never saw, so the baselines are scored on exactly the same folds.

* Outperformance (classification): "will the stock beat NIFTY 50 over the next 5 trading days?"
  Baseline: always predict the share of 'yes' seen in training (the base rate).
  Scored by **log loss** (lower is better), which rewards honest probabilities, not just right
  answers: saying 0.99 and being wrong costs far more than saying 0.55 and being wrong.
* Volatility (regression): "what will the stock's annualised volatility be over the next 20
  trading days?" The model predicts log volatility (volatility is skewed; its log is not).
  Baselines: last month's volatility (persistence) and the EWMA (RiskMetrics) volatility.
  Scored by **RMSE of log volatility** (lower is better); about the typical % error.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    log_loss,
    mean_absolute_error,
    r2_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRegressor

from app.models.enums import MLTask


class TaskKind(StrEnum):
    CLASSIFICATION = "classification"
    REGRESSION = "regression"


@dataclass(frozen=True)
class TaskSpec:
    key: str  # API name
    model_name: str  # ml_models.name and MLflow registered-model name
    task: MLTask
    kind: TaskKind
    horizon: int
    target: str  # column of the dataset the model learns
    primary_metric: str  # lower is better for both tasks
    description: str
    prediction_label: str


OUTPERFORM = TaskSpec(
    key="outperform",
    model_name="outperform_nifty_5d",
    task=MLTask.RETURN_FORECAST,
    kind=TaskKind.CLASSIFICATION,
    horizon=5,
    target="outperform",
    primary_metric="log_loss",
    description="Probability that the stock's return beats NIFTY 50's over the next 5 trading days",
    prediction_label="Probability of beating NIFTY 50 over 5 trading days",
)
VOLATILITY = TaskSpec(
    key="volatility",
    model_name="volatility_20d",
    task=MLTask.VOLATILITY_FORECAST,
    kind=TaskKind.REGRESSION,
    horizon=20,
    target="log_fwd_vol",
    primary_metric="rmse_log_vol",
    description="Annualised volatility of daily returns over the next 20 trading days",
    prediction_label="Forecast annualised volatility over 20 trading days",
)
TASKS: dict[str, TaskSpec] = {OUTPERFORM.key: OUTPERFORM, VOLATILITY.key: VOLATILITY}


class Predictor(Protocol):
    """What every candidate does: learn from a training block, then score new rows.

    For classification `predict` returns P(outperform); for regression, log volatility.
    """

    def fit(self, x: pd.DataFrame, y: pd.Series) -> Predictor: ...

    def predict(self, x: pd.DataFrame) -> np.ndarray: ...


class BaseRate:
    """Always predict the training share of positives (knows nothing about the stock)."""

    def __init__(self) -> None:
        self.rate = 0.5

    def fit(self, x: pd.DataFrame, y: pd.Series) -> BaseRate:
        self.rate = float(y.mean())
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return np.full(len(x), self.rate)


class Persistence:
    """Predict that future volatility equals a current volatility feature (no fitting)."""

    def __init__(self, column: str) -> None:
        self.column = column

    def fit(self, x: pd.DataFrame, y: pd.Series) -> Persistence:
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return np.asarray(np.log(x[self.column].to_numpy(dtype=float)))


class Learned:
    """Adapter around a scikit-learn-style estimator."""

    def __init__(self, estimator: Any, kind: TaskKind) -> None:
        self.estimator = estimator
        self.kind = kind

    def fit(self, x: pd.DataFrame, y: pd.Series) -> Learned:
        self.estimator.fit(x.to_numpy(dtype=float), y.to_numpy(dtype=float))
        return self

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        data = x.to_numpy(dtype=float)
        if self.kind is TaskKind.CLASSIFICATION:
            return np.asarray(self.estimator.predict_proba(data)[:, 1])
        return np.asarray(self.estimator.predict(data))


@dataclass(frozen=True)
class Candidate:
    name: str
    label: str
    is_baseline: bool
    hyperparameters: dict[str, Any]


def _logistic(seed: int) -> Pipeline:
    return make_pipeline(
        StandardScaler(), LogisticRegression(C=0.1, max_iter=2000, random_state=seed)
    )


def _ridge(seed: int) -> Pipeline:
    return make_pipeline(StandardScaler(), Ridge(alpha=10.0))


XGB_PARAMS: dict[str, Any] = {
    "n_estimators": 300,
    "max_depth": 3,
    "learning_rate": 0.03,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 50,
    "reg_lambda": 1.0,
    "tree_method": "hist",
}


def candidates(spec: TaskSpec) -> list[Candidate]:
    if spec.kind is TaskKind.CLASSIFICATION:
        return [
            Candidate("base_rate", "Base rate (always the training share)", True, {}),
            Candidate(
                "logistic_regression",
                "Logistic regression (L2, C=0.1)",
                False,
                {"C": 0.1, "penalty": "l2", "scaling": "standard"},
            ),
            Candidate("xgboost", "XGBoost (gradient-boosted trees)", False, dict(XGB_PARAMS)),
        ]
    return [
        Candidate("persistence_21d", "Last month's volatility", True, {"column": "vol_21d"}),
        Candidate("ewma", "EWMA volatility (lambda 0.94)", True, {"column": "ewma_vol"}),
        Candidate(
            "ridge", "Ridge regression (alpha=10)", False, {"alpha": 10.0, "scaling": "standard"}
        ),
        Candidate("xgboost", "XGBoost (gradient-boosted trees)", False, dict(XGB_PARAMS)),
    ]


def build(candidate: Candidate, spec: TaskSpec, seed: int) -> Predictor:
    """A fresh, unfitted predictor for one candidate."""
    if candidate.name == "base_rate":
        return BaseRate()
    if candidate.name in {"persistence_21d", "ewma"}:
        return Persistence(candidate.hyperparameters["column"])
    if candidate.name == "logistic_regression":
        return Learned(_logistic(seed), spec.kind)
    if candidate.name == "ridge":
        return Learned(_ridge(seed), spec.kind)
    if candidate.name == "xgboost":
        params = {**XGB_PARAMS, "random_state": seed, "n_jobs": 2}
        estimator = (
            XGBClassifier(**params, eval_metric="logloss")
            if spec.kind is TaskKind.CLASSIFICATION
            else XGBRegressor(**params)
        )
        return Learned(estimator, spec.kind)
    raise ValueError(f"unknown candidate {candidate.name}")


def score(spec: TaskSpec, y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    """Out-of-sample metrics for one fold. The primary metric is first."""
    if spec.kind is TaskKind.CLASSIFICATION:
        p = np.clip(y_pred, 1e-6, 1 - 1e-6)
        both_classes = len(np.unique(y_true)) == 2
        return {
            "log_loss": float(log_loss(y_true, p, labels=[0, 1])),
            "brier": float(brier_score_loss(y_true, p)),
            "auc": float(roc_auc_score(y_true, p)) if both_classes else math.nan,
            "accuracy": float(accuracy_score(y_true, p >= 0.5)),
            "share_positive": float(np.mean(y_true)),
        }
    error = y_pred - y_true
    return {
        "rmse_log_vol": float(np.sqrt(np.mean(error**2))),
        "mae_vol": float(mean_absolute_error(np.exp(y_true), np.exp(y_pred))),
        "bias_log_vol": float(np.mean(error)),
        "r2_log_vol": float(r2_score(y_true, y_pred)),
    }
