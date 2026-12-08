from __future__ import annotations

from dataclasses import asdict
from typing import Any

from sqlalchemy.orm import Session

from app.core.cache import get_cache
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.enums import SyncTrigger
from app.providers.registry import get_provider_registry
from app.services.market_data_service import MarketDataService
from app.tasks.celery_app import celery_app


def run_sync_all(session: Session, provider: str | None, trigger: SyncTrigger) -> dict[str, Any]:
    """Plain function (testable without Celery) wrapped by the task below."""
    service = MarketDataService(
        session, registry=get_provider_registry(), cache=get_cache(), settings=get_settings()
    )
    return asdict(service.sync_all(provider_name=provider, trigger=trigger))


@celery_app.task(name="market.sync_all")
def sync_all_task(
    provider: str | None = None, trigger: str = SyncTrigger.SCHEDULED.value
) -> dict[str, Any]:
    """Beat calls this with no arguments (a scheduled run); the API passes trigger=MANUAL.

    Fresh prices change every portfolio's valuation, so the snapshot rebuild is queued next,
    and so is the forecast refresh when these are the prices the models learn from.
    """
    with get_session_factory()() as session:
        result = run_sync_all(session, provider, SyncTrigger(trigger))
    celery_app.send_task("portfolio.snapshot_all", kwargs={"provider": provider})
    if get_provider_registry().get(provider).name == get_settings().ml_price_source:
        celery_app.send_task("ml.predict_all")
    return result
