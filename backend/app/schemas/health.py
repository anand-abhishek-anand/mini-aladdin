from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app: str
    version: str
    environment: str


class DatabaseStatus(BaseModel):
    status: Literal["up", "down"]
    latency_ms: float | None = None
    migration_revision: str | None = Field(
        default=None, description="Alembic revision currently applied to the database"
    )
    error: str | None = None


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    database: DatabaseStatus
