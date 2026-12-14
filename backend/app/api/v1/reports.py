"""Dashboard, portfolio reports and the ledger download (owner only)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import CALCULATION, AppSettings, CurrentUser, DbSession
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.schemas.report import Dashboard, ReportContents, ReportFormat
from app.services.report_service import MEDIA, ReportService

router = APIRouter(tags=["reports"])


def get_report_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> ReportService:
    return ReportService(db, settings, registry, user)


Service = Annotated[ReportService, Depends(get_report_service)]


def _file(download: tuple[str, str, bytes]) -> Response:
    name, media_type, body = download
    return Response(
        content=body,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",  # private figures must not stay in a shared cache
        },
    )


@router.get("/dashboard", response_model=Dashboard, summary="All portfolios at a glance")
def dashboard(service: Service) -> Dashboard:
    return service.dashboard()


@router.get(
    "/portfolios/{portfolio_id}/report/contents",
    response_model=ReportContents,
    summary="What a report would contain",
)
def contents(portfolio_id: uuid.UUID, service: Service) -> ReportContents:
    return service.contents(portfolio_id)


@router.get(
    "/portfolios/{portfolio_id}/report",
    dependencies=[CALCULATION],
    summary="Download the report as PDF, Excel or CSV files (zip)",
    response_class=Response,
    responses={200: {"content": {media: {} for media in MEDIA.values()}}},
)
def report(portfolio_id: uuid.UUID, service: Service, format: ReportFormat = "pdf") -> Response:
    return _file(service.download(portfolio_id, format))


@router.get(
    "/portfolios/{portfolio_id}/transactions/export",
    summary="Download the full ledger as CSV",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def ledger(portfolio_id: uuid.UUID, service: Service) -> Response:
    return _file(service.ledger(portfolio_id))
