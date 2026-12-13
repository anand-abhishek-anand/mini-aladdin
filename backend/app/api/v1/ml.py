"""ML endpoints: tasks, trained models, forecasts (any signed-in user) and training (admin).

Training runs in the Celery worker; poll GET /market-data/jobs/{task_id} for its state.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from kombu.exceptions import OperationalError as BrokerError

from app.api.deps import AdminUser, AppSettings, DbSession
from app.core.errors import ServiceUnavailableError
from app.ml import models as m
from app.schemas.market import JobAccepted
from app.schemas.ml import (
    GlobalExplanation,
    LocalExplanation,
    MLModelDetail,
    MLModelSummary,
    TaskInfo,
    TaskKey,
    TaskPredictions,
    TrainRequest,
)
from app.services.ml_service import MLService

router = APIRouter(prefix="/ml", tags=["machine learning"])


def get_ml_service(db: DbSession, settings: AppSettings) -> MLService:
    return MLService(db, settings)


Service = Annotated[MLService, Depends(get_ml_service)]


@router.get("/tasks", response_model=list[TaskInfo], summary="What each model predicts")
def tasks() -> list[TaskInfo]:
    return [
        TaskInfo(
            key=spec.key,
            model_name=spec.model_name,
            description=spec.description,
            prediction_label=spec.prediction_label,
            horizon_days=spec.horizon,
            kind=spec.kind.value,
            primary_metric=spec.primary_metric,
            baselines=[c.label for c in m.candidates(spec) if c.is_baseline],
            candidates=[c.label for c in m.candidates(spec) if not c.is_baseline],
        )
        for spec in m.TASKS.values()
    ]


@router.get("/models", response_model=list[MLModelSummary], summary="Trained model versions")
def list_models(
    service: Service,
    task: TaskKey | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[MLModelSummary]:
    return service.models(task, limit)


@router.get("/models/{model_id}", response_model=MLModelDetail, summary="One model's validation")
def get_model(model_id: uuid.UUID, service: Service) -> MLModelDetail:
    return service.model(model_id)


@router.get(
    "/models/{model_id}/explanation",
    response_model=GlobalExplanation,
    summary="What a model relies on overall (SHAP) and what helps it (permutation importance)",
)
def model_explanation(model_id: uuid.UUID, service: Service) -> GlobalExplanation:
    return service.global_explanation(model_id)


@router.get(
    "/explanations/{task}/{symbol}",
    response_model=LocalExplanation,
    summary="Why the deployed model gave this stock its latest forecast (SHAP)",
)
def forecast_explanation(task: TaskKey, symbol: str, service: Service) -> LocalExplanation:
    return service.local_explanation(task, symbol)


@router.get(
    "/predictions/{task}",
    response_model=TaskPredictions,
    summary="Latest forecasts of the deployed model (empty if no model beat its baseline)",
)
def predictions(
    task: TaskKey,
    service: Service,
    symbols: Annotated[list[str] | None, Query(max_length=100)] = None,
) -> TaskPredictions:
    return service.predictions(task, symbols)


@router.post(
    "/train",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue training + walk-forward validation (admin; runs in the Celery worker)",
)
def train(body: TrainRequest, admin: AdminUser, settings: AppSettings) -> JobAccepted:
    if not settings.redis_url:
        raise ServiceUnavailableError(
            "Background jobs need Redis (set REDIS_URL and run a Celery worker)",
            code="QUEUE_UNAVAILABLE",
        )
    if not settings.mlflow_tracking_uri:
        raise ServiceUnavailableError(
            "MLflow is not configured (set MLFLOW_TRACKING_URI)", code="MLFLOW_UNAVAILABLE"
        )
    from app.tasks.ml_tasks import train_task

    try:
        result = train_task.apply_async(
            kwargs={"tasks": list(body.tasks), "user_id": str(admin.id)}, retry=False
        )
    except BrokerError as exc:
        raise ServiceUnavailableError(
            "Could not reach the job queue (is Redis running?)", code="QUEUE_UNAVAILABLE"
        ) from exc
    return JobAccepted(task_id=result.id)
