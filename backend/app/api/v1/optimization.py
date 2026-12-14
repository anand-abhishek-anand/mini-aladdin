"""Portfolio optimisation endpoints (owner-scoped). Nothing here places a trade."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CALCULATION, AppSettings, CurrentUser, DbSession
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.optimization import (
    OptimizationReport,
    OptimizationRequest,
    OptimizationRunSummary,
    UniverseOut,
)
from app.services.optimization_service import OptimizationService

router = APIRouter(prefix="/portfolios/{portfolio_id}/optimization", tags=["optimisation"])


def get_optimization_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> OptimizationService:
    return OptimizationService(db, settings, registry, user)


Service = Annotated[OptimizationService, Depends(get_optimization_service)]


@router.get(
    "/universe", response_model=UniverseOut, summary="Holdings and stocks that can be added"
)
def universe(
    portfolio_id: uuid.UUID, service: Service, price_source: str | None = None
) -> UniverseOut:
    return service.universe(portfolio_id, price_source)


@router.post(
    "",
    dependencies=[CALCULATION],
    response_model=OptimizationReport,
    summary="Compare optimised weightings, with a walk-forward test on unseen data",
)
def run(portfolio_id: uuid.UUID, body: OptimizationRequest, service: Service) -> OptimizationReport:
    return service.run(portfolio_id, body)


@router.get("/latest", response_model=OptimizationReport, summary="The most recent stored run")
def latest(portfolio_id: uuid.UUID, service: Service) -> OptimizationReport:
    return service.latest(portfolio_id)


@router.get("/runs", response_model=list[OptimizationRunSummary], summary="Stored runs")
def runs(
    portfolio_id: uuid.UUID,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[OptimizationRunSummary]:
    return service.runs(portfolio_id, limit)


@router.get("/runs/{run_group}", response_model=OptimizationReport, summary="One stored run")
def stored(portfolio_id: uuid.UUID, run_group: uuid.UUID, service: Service) -> OptimizationReport:
    return service.stored(portfolio_id, run_group)
