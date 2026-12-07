"""Health checks.

* **Liveness** (`/health/live`): "is the process running?" It never touches dependencies, so a
  slow database does not make an orchestrator restart a healthy process.
* **Readiness** (`/health/ready`): "can it serve traffic?" It checks the database and reports the
  applied migration revision. Returns 503 when not ready, so load balancers stop sending
  requests.
"""

from __future__ import annotations

import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.schemas.health import DatabaseStatus, LivenessResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/live", response_model=LivenessResponse, summary="Liveness probe")
def live(settings: Annotated[Settings, Depends(get_settings)]) -> LivenessResponse:
    return LivenessResponse(
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.environment.value,
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe (checks the database)",
    responses={503: {"model": ReadinessResponse, "description": "Database unavailable"}},
)
def ready(response: Response, db: Annotated[Session, Depends(get_db)]) -> ReadinessResponse:
    start = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        latency = round((time.perf_counter() - start) * 1000, 2)
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        database = DatabaseStatus(status="up", latency_ms=latency, migration_revision=revision)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("readiness check failed: %s", exc.__class__.__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        # Only the exception class name: driver messages can contain host names or usernames.
        return ReadinessResponse(
            status="not_ready",
            database=DatabaseStatus(status="down", error=exc.__class__.__name__),
        )
    return ReadinessResponse(status="ready", database=database)
