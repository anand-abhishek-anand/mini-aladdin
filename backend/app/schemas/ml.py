"""Request/response models for the ML endpoints. Statistics are floats (not money)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

TaskKey = Literal["outperform", "volatility"]


class TrainRequest(BaseModel):
    tasks: list[TaskKey] = Field(default=["outperform", "volatility"], min_length=1, max_length=2)


class TrainingOutcome(BaseModel):
    task: str
    model_id: uuid.UUID
    name: str
    version: int
    algorithm: str
    status: str
    beats_baseline: bool
    primary_metric: str
    model_score: float
    baseline_score: float


class TaskInfo(BaseModel):
    key: str
    model_name: str
    description: str
    prediction_label: str
    horizon_days: int
    kind: str
    primary_metric: str
    baselines: list[str]
    candidates: list[str]


class MLModelSummary(BaseModel):
    id: uuid.UUID
    name: str
    version: int
    task: str
    algorithm: str
    status: str
    created_at: datetime
    deployed_at: datetime | None
    train_start: date | None
    train_end: date | None
    test_end: date | None
    primary_metric: str
    model_score: float | None
    baseline: str | None
    baseline_score: float | None
    beats_baseline: bool
    stocks: int | None
    synthetic: bool
    mlflow_run_id: str | None
    model_uri: str | None


class CandidateScore(BaseModel):
    name: str
    label: str
    baseline: bool
    chosen: bool
    mean: dict[str, float | None]
    fold_scores: list[float | None]  # primary metric per fold
    folds_beating_baseline: int | None
    passes_deploy_rule: bool | None = None


class FoldOut(BaseModel):
    fold: int
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    train_days: int
    test_days: int


class FeatureOut(BaseModel):
    name: str
    description: str


class MLModelDetail(MLModelSummary):
    deploy_rule: str | None = None
    description: str | None
    features: list[FeatureOut]
    hyperparameters: dict[str, Any]
    candidates: list[CandidateScore]
    folds: list[FoldOut]
    validation: dict[str, Any]
    data: dict[str, Any]
    assumptions: list[str]
    limitations: list[str]


class FeatureImportance(BaseModel):
    name: str
    description: str
    group: str
    mean_abs_shap: float  # on the model's additive scale (log volatility or log-odds)
    typical_effect: float  # the same as a relative effect: 0.08 = typically moves it by 8%
    share: float  # of the total over all features
    direction: float | None  # rank correlation of value and SHAP: + higher raises the output
    loss_increase: float  # out-of-sample loss added by shuffling this feature
    folds_helped: int


class GroupImportance(BaseModel):
    key: str
    label: str
    mean_abs_shap: float
    typical_effect: float
    loss_increase: float
    folds_helped: int


class GlobalExplanation(BaseModel):
    model: MLModelSummary
    available: bool
    message: str | None
    effect_on: str  # what the multipliers apply to
    base_value: float | None = None  # the model's average output, in output units
    rows: int | None = None
    start: date | None = None
    end: date | None = None
    permutation_metric: str | None = None
    permutation_folds: int | None = None
    groups: list[GroupImportance] = []
    features: list[FeatureImportance] = []
    notes: list[str] = []


class FeatureContribution(BaseModel):
    name: str
    description: str
    group: str
    value: float
    percentile: float  # share of last year's stock-days at or below this value
    shap: float
    effect: float  # exp(shap) - 1


class GroupContribution(BaseModel):
    key: str
    label: str
    shap: float
    effect: float


class LocalExplanation(BaseModel):
    """base_value x product of (1 + effect) = prediction (for odds: base odds -> odds)."""

    task: str
    symbol: str
    name: str
    as_of: date
    model: MLModelSummary
    prediction: float
    effect_on: str
    base_value: float
    base_raw: float
    output_raw: float
    groups: list[GroupContribution]
    features: list[FeatureContribution]
    notes: list[str]


class PredictionRow(BaseModel):
    symbol: str
    name: str
    sector: str | None
    prediction: float  # probability (outperform) or annualised volatility
    details: dict[str, Any]


class TaskPredictions(BaseModel):
    task: str
    label: str
    horizon_days: int
    model: MLModelSummary | None
    deployed: bool
    message: str | None
    as_of: date | None
    last_price_date: date | None
    stale: bool
    rows: list[PredictionRow]
    missing: dict[str, str] = {}  # symbol -> why it has no forecast
    assumptions: list[str]
    limitations: list[str]
