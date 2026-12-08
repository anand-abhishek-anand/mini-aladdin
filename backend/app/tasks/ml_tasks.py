"""Background ML jobs: training (on request) and the nightly forecast refresh."""

from __future__ import annotations

import uuid
from typing import Any

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.services.ml_service import MLService
from app.tasks.celery_app import celery_app


@celery_app.task(name="ml.train")
def train_task(tasks: list[str], user_id: str | None = None) -> dict[str, Any]:
    with get_session_factory()() as session:
        service = MLService(
            session, get_settings(), user_id=uuid.UUID(user_id) if user_id else None
        )
        outcomes = service.train(tasks)
    return {"models": [o.model_dump(mode="json") for o in outcomes]}


@celery_app.task(name="ml.predict_all")
def predict_all_task() -> dict[str, Any]:
    """Queued after the nightly price sync: new prices, new forecasts from deployed models."""
    with get_session_factory()() as session:
        return MLService(session, get_settings()).predict_all()
