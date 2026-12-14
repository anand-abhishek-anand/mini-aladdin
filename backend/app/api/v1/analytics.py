"""Valuation and performance analytics endpoints (scoped to the signed-in owner)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import CALCULATION, AppSettings, CurrentUser, DbSession
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.analytics import CorrelationReport, PerformanceReport, SnapshotRebuild
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/portfolios/{portfolio_id}/analytics", tags=["analytics"])


def get_analytics_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> AnalyticsService:
    return AnalyticsService(db, settings, registry, user)


Service = Annotated[AnalyticsService, Depends(get_analytics_service)]


@router.get(
    "/performance",
    response_model=PerformanceReport,
    summary="Returns (TWR, MWRR, CAGR), risk-adjusted ratios, drawdowns, benchmark comparison",
)
def performance(
    portfolio_id: uuid.UUID,
    service: Service,
    price_source: str | None = None,
    start: date | None = None,
    end: date | None = None,
    risk_free_rate: Annotated[
        float | None,
        Query(ge=-0.05, le=0.5, description="Annual rate, e.g. 0.065 for 6.5%"),
    ] = None,
    rolling_window: Annotated[int | None, Query(ge=5, le=504)] = None,
) -> PerformanceReport:
    return service.performance(
        portfolio_id,
        price_source=price_source,
        start=start,
        end=end,
        risk_free_rate=risk_free_rate,
        rolling_window=rolling_window,
    )


@router.get(
    "/correlation",
    dependencies=[CALCULATION],
    response_model=CorrelationReport,
    summary="Correlation and covariance of current holdings' daily returns",
)
def correlation(
    portfolio_id: uuid.UUID,
    service: Service,
    price_source: str | None = None,
    lookback_days: Annotated[int, Query(ge=30, le=3650)] = 365,
) -> CorrelationReport:
    return service.correlation(portfolio_id, price_source=price_source, lookback_days=lookback_days)


@router.post(
    "/snapshots",
    dependencies=[CALCULATION],
    response_model=SnapshotRebuild,
    summary="Rebuild the stored end-of-day valuation series (also done nightly after sync)",
)
def rebuild_snapshots(
    portfolio_id: uuid.UUID, service: Service, price_source: str | None = None
) -> SnapshotRebuild:
    return service.rebuild_snapshots(portfolio_id, price_source)
