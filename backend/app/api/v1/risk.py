"""Risk endpoints: VaR/CVaR, decomposition, stress tests and stored runs (owner-scoped)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import CALCULATION, AppSettings, CurrentUser, DbSession
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.risk import (
    RiskReport,
    RiskRunOut,
    RiskRunSummary,
    ScenarioLibrary,
    StressReport,
    StressRequest,
    VaRRequest,
)
from app.services.risk_service import RiskService

router = APIRouter(prefix="/portfolios/{portfolio_id}/risk", tags=["risk"])


def get_risk_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> RiskService:
    return RiskService(db, settings, registry, user)


Service = Annotated[RiskService, Depends(get_risk_service)]


@router.post(
    "/var",
    dependencies=[CALCULATION],
    response_model=RiskReport,
    summary="Run historical, parametric and Monte Carlo VaR/CVaR plus risk decomposition",
)
def run_var(portfolio_id: uuid.UUID, body: VaRRequest, service: Service) -> RiskReport:
    return service.value_at_risk(portfolio_id, body)


@router.get("/var/latest", response_model=RiskReport, summary="The most recent stored VaR run")
def latest_var(portfolio_id: uuid.UUID, service: Service) -> RiskReport:
    return service.latest(portfolio_id)


@router.get(
    "/scenarios",
    response_model=ScenarioLibrary,
    summary="Built-in stress scenarios, and the holdings' symbols and sectors for custom ones",
)
def scenarios(
    portfolio_id: uuid.UUID, service: Service, price_source: str | None = None
) -> ScenarioLibrary:
    return service.scenario_library(portfolio_id, price_source)


@router.post(
    "/stress",
    dependencies=[CALCULATION],
    response_model=StressReport,
    summary="Run stress scenarios",
)
def run_stress(portfolio_id: uuid.UUID, body: StressRequest, service: Service) -> StressReport:
    return service.stress(portfolio_id, body)


@router.get("/runs", response_model=list[RiskRunSummary], summary="Stored VaR and stress runs")
def list_runs(
    portfolio_id: uuid.UUID,
    service: Service,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RiskRunSummary]:
    return service.runs(portfolio_id, limit)


@router.get("/runs/{run_id}", response_model=RiskRunOut, summary="One stored run in full")
def get_run(portfolio_id: uuid.UUID, run_id: uuid.UUID, service: Service) -> RiskRunOut:
    return service.run(portfolio_id, run_id)


@router.get(
    "/runs/{run_id}/export",
    summary="Download a stored run as CSV or JSON",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}, "application/json": {}}}},
)
def export_run(
    portfolio_id: uuid.UUID,
    run_id: uuid.UUID,
    service: Service,
    format: Literal["csv", "json"] = "csv",
) -> Response:
    filename, media_type, body = service.export(portfolio_id, run_id, format)
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
