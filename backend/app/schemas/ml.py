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
