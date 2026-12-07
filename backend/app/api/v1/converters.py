"""Turn service/domain objects into API schemas (keeps routers short)."""

from __future__ import annotations

from app.engines.market_data.freshness import Freshness
from app.models import DataSyncRun
from app.schemas.market import FreshnessOut, SyncRunOut


def freshness_out(freshness: Freshness) -> FreshnessOut:
    return FreshnessOut(
        status=freshness.status,
        latest_trade_date=freshness.latest_trade_date,
        expected_trade_date=freshness.expected_trade_date,
        lag_weekdays=freshness.lag_weekdays,
        last_synced_at=freshness.last_synced_at,
        message=freshness.message,
    )


def sync_run_out(run: DataSyncRun, symbol: str) -> SyncRunOut:
    return SyncRunOut(
        id=run.id,
        symbol=symbol,
        provider=run.provider,
        trigger=run.trigger,
        status=run.status,
        requested_start=run.requested_start,
        requested_end=run.requested_end,
        rows_received=run.rows_received,
        rows_inserted=run.rows_inserted,
        rows_updated=run.rows_updated,
        rows_rejected=run.rows_rejected,
        issues=run.issues or {},
        error_code=run.error_code,
        error_message=run.error_message,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )
