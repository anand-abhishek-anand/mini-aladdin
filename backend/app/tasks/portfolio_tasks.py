"""Nightly valuation snapshots: after prices are synced, rebuild every active portfolio's
end-of-day series so stored valuations always reflect the latest ledger and prices."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.errors import AppError
from app.engines.market_data.calendar import IST
from app.providers.registry import get_provider_registry
from app.services.analytics_service import active_portfolios, build_snapshots
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


def run_snapshot_all(session: Session, provider: str | None = None) -> dict[str, Any]:
    """Plain function (testable without Celery). One bad portfolio does not stop the rest."""
    settings = get_settings()
    source = get_provider_registry().get(provider).name
    today = datetime.now(IST).date()
    built = skipped = 0
    for portfolio in active_portfolios(session):
        try:
            build_snapshots(session, portfolio, source, settings, today)
            session.commit()
            built += 1
        except AppError as err:  # no transactions / no prices yet: nothing to value
            session.rollback()
            skipped += 1
            logger.info("snapshot skipped for %s: %s", portfolio.id, err.message)
    return {"source": source, "built": built, "skipped": skipped}


@celery_app.task(name="portfolio.snapshot_all")
def snapshot_all_task(provider: str | None = None) -> dict[str, Any]:
    with get_session_factory()() as session:
        return run_snapshot_all(session, provider)
