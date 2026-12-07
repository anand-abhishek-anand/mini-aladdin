"""Provider info, benchmarks, sync history and background bulk sync."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from kombu.exceptions import OperationalError as BrokerError

from app.api.deps import AdminUser, AppSettings, DbSession, MarketService
from app.api.v1.converters import sync_run_out
from app.core.errors import ServiceUnavailableError
from app.models.enums import SyncTrigger
from app.repositories import market_repository as repo
from app.schemas.market import BenchmarkOut, JobAccepted, JobStatus, ProviderOut, SyncRunOut

router = APIRouter(prefix="/market-data", tags=["market data"])


@router.get("/providers", response_model=list[ProviderOut], summary="Available data providers")
def providers(market: MarketService) -> list[ProviderOut]:
    default = market.registry.default_name
    return [
        ProviderOut(**vars(info), is_default=info.name == default)
        for info in market.registry.infos()
    ]


@router.get("/benchmarks", response_model=list[BenchmarkOut], summary="Benchmark indices")
def benchmarks(db: DbSession) -> list[BenchmarkOut]:
    return [
        BenchmarkOut(code=b.code, name=b.name, symbol=instrument.symbol, description=b.description)
        for b, instrument in repo.list_benchmarks(db)
    ]


@router.get("/sync-runs", response_model=list[SyncRunOut], summary="Recent sync attempts")
def sync_runs(
    db: DbSession,
    market: MarketService,
    symbol: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SyncRunOut]:
    instrument_id = market.get_instrument(symbol).id if symbol else None
    return [
        sync_run_out(run, sym)
        for run, sym in repo.recent_sync_runs(db, instrument_id=instrument_id, limit=limit)
    ]


def _require_queue(settings: AppSettings) -> None:
    if not settings.redis_url:
        raise ServiceUnavailableError(
            "Background jobs need Redis (set REDIS_URL and run a Celery worker)",
            code="QUEUE_UNAVAILABLE",
        )


@router.post(
    "/sync-all",
    response_model=JobAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a sync of every active instrument (admin; runs in the Celery worker)",
)
def sync_all(
    _admin: AdminUser, settings: AppSettings, market: MarketService, provider: str | None = None
) -> JobAccepted:
    _require_queue(settings)
    provider_name = market.resolve_source(provider)  # validate before queueing
    from app.tasks.market_tasks import sync_all_task

    try:
        result = sync_all_task.apply_async(
            kwargs={"provider": provider_name, "trigger": SyncTrigger.MANUAL.value}, retry=False
        )
    except BrokerError as exc:
        raise ServiceUnavailableError(
            "Could not reach the job queue (is Redis running?)", code="QUEUE_UNAVAILABLE"
        ) from exc
    return JobAccepted(task_id=result.id)


@router.get("/jobs/{task_id}", response_model=JobStatus, summary="Background job status")
def job_status(task_id: str, settings: AppSettings) -> JobStatus:
    _require_queue(settings)
    from app.tasks.celery_app import celery_app

    result = celery_app.AsyncResult(task_id)
    payload: dict[str, Any] | None = None
    if result.successful():
        payload = result.result if isinstance(result.result, dict) else {"value": result.result}
    elif result.failed():
        payload = {"error": result.result.__class__.__name__}
    return JobStatus(task_id=task_id, state=result.state, result=payload)
