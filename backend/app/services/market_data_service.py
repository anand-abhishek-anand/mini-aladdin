"""Market-data orchestration: sync, read, quality and freshness.

Flow of a sync:

    provider.fetch_daily_bars  ->  validate_bars  ->  upsert_prices  ->  update instrument
         (adapter)                 (pure engine)       (repository)      + sync run + audit log
                                                                          + cache invalidation

Every attempt is recorded in `data_sync_runs`, including failures. A provider failure never
deletes or overwrites good data already stored.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from app.core.cache import Cache
from app.core.config import Settings
from app.core.errors import (
    AppError,
    DomainValidationError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.logging import request_id_ctx
from app.engines.market_data.calendar import IST, weekdays_between
from app.engines.market_data.freshness import Freshness, assess_freshness
from app.engines.market_data.validation import ValidationRules, validate_bars
from app.models import AuditLog, DailyPrice, DataSyncRun, Instrument
from app.models.enums import InstrumentType, SyncStatus, SyncTrigger
from app.providers.base import (
    MarketDataProvider,
    NoDataError,
    ProviderError,
    SymbolNotFoundError,
)
from app.providers.registry import ProviderRegistry
from app.repositories import market_repository as repo

logger = logging.getLogger(__name__)
CALENDAR_BENCHMARK = "NIFTY50"


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class PriceHistory:
    instrument: Instrument
    source: str
    is_synthetic: bool
    start: date | None
    end: date | None
    bars: list[dict[str, Any]]
    freshness: Freshness
    served_from_cache: bool


@dataclass(frozen=True)
class DataStatus:
    instrument: Instrument
    source: str
    is_synthetic: bool
    freshness: Freshness
    coverage: list[repo.SourceCoverage]
    quality: dict[str, Any]
    recent_runs: list[tuple[DataSyncRun, str]]


@dataclass(frozen=True)
class BulkSyncSummary:
    provider: str
    attempted: int
    succeeded: int
    failed: int
    failures: dict[str, str]


class MarketDataService:
    def __init__(
        self,
        session: Session,
        *,
        registry: ProviderRegistry,
        cache: Cache,
        settings: Settings,
        now: Callable[[], datetime] = _utcnow,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.session = session
        self.registry = registry
        self.cache = cache
        self.settings = settings
        self.now = now
        self.sleep = sleep

    # ------------------------------------------------------------------ lookups

    def get_instrument(self, symbol: str) -> Instrument:
        instrument = repo.get_instrument_by_symbol(self.session, symbol)
        if instrument is None:
            raise NotFoundError(
                f"Instrument {symbol.upper()!r} is not in the instrument universe",
                code="INSTRUMENT_NOT_FOUND",
            )
        return instrument

    def today_ist(self) -> date:
        return self.now().astimezone(IST).date()

    def freshness_for(self, instrument: Instrument, latest: date | None, source: str) -> Freshness:
        last_ok = repo.last_successful_sync(self.session, instrument.id, source)
        return assess_freshness(
            latest,
            last_ok.finished_at if last_ok else None,
            now=self.now(),
            available_after=self.settings.market_data_available_after_ist,
        )

    # ------------------------------------------------------------------ sync

    def _rules_for(self, instrument: Instrument) -> ValidationRules:
        is_index = instrument.instrument_type is InstrumentType.INDEX
        return ValidationRules(
            max_daily_move=(
                self.settings.market_data_max_daily_move_index
                if is_index
                else self.settings.market_data_max_daily_move_equity
            ),
            stale_run_days=self.settings.market_data_stale_run_days,
            expect_volume=not is_index,
        )

    def _expected_dates(
        self, instrument: Instrument, source: str, start: date, end: date
    ) -> tuple[list[date], str]:
        """Use NIFTY 50's stored trading days as the calendar when they cover the range."""
        benchmark = repo.get_benchmark_instrument(self.session, CALENDAR_BENCHMARK)
        if benchmark is not None and benchmark.id != instrument.id:
            dates = repo.get_trade_dates(self.session, benchmark.id, source, start, end)
            if dates and dates[0] <= start + timedelta(days=7) and dates[-1] >= end - timedelta(7):
                return dates, "benchmark"
        return weekdays_between(start, end), "weekdays"

    def _default_range(
        self, instrument: Instrument, source: str, start: date | None, end: date | None
    ) -> tuple[date, date]:
        end = end or self.today_ist()
        if start is None:
            latest = repo.latest_trade_dates(self.session, [instrument.id], source).get(
                instrument.id
            )
            if latest is not None:
                start = latest - timedelta(days=self.settings.market_data_resync_overlap_days)
            else:
                start = end - timedelta(days=365 * self.settings.market_data_default_history_years)
        if start > end:
            raise DomainValidationError(
                "start must be on or before end", details={"start": str(start), "end": str(end)}
            )
        if end > self.today_ist():
            raise DomainValidationError("end cannot be in the future", details={"end": str(end)})
        return start, end

    def sync_instrument(
        self,
        symbol: str,
        *,
        provider_name: str | None = None,
        start: date | None = None,
        end: date | None = None,
        trigger: SyncTrigger = SyncTrigger.MANUAL,
        user_id: Any = None,
    ) -> DataSyncRun:
        instrument = self.get_instrument(symbol)
        provider = self.registry.get(provider_name)
        start, end = self._default_range(instrument, provider.name, start, end)

        run = DataSyncRun(
            instrument_id=instrument.id,
            provider=provider.name,
            trigger=trigger,
            status=SyncStatus.RUNNING,
            requested_start=start,
            requested_end=end,
            started_at=self.now(),
        )
        self.session.add(run)
        self.session.commit()  # the attempt is recorded even if everything below fails

        try:
            return self._run_sync(run, instrument, provider, start, end, trigger, user_id)
        except AppError:
            raise  # expected failures already marked the run FAILED
        except Exception as exc:
            self.session.rollback()
            self._finish_failed(run, "INTERNAL_ERROR", exc.__class__.__name__)
            raise

    def _run_sync(
        self,
        run: DataSyncRun,
        instrument: Instrument,
        provider: MarketDataProvider,
        start: date,
        end: date,
        trigger: SyncTrigger,
        user_id: Any,
    ) -> DataSyncRun:
        try:
            frame = provider.fetch_daily_bars(instrument.symbol, start, end)
        except NoDataError:
            # Not a failure: e.g. re-syncing over a weekend or holiday finds nothing new.
            frame = pd.DataFrame()
        except ProviderError as exc:
            self._finish_failed(run, exc.code, str(exc))
            if isinstance(exc, SymbolNotFoundError):
                raise DomainValidationError(str(exc), code=exc.code) from exc
            raise ExternalServiceError(
                f"{provider.info.label} is unavailable: {exc}",
                code=exc.code,
                details={"provider": provider.name, "previous_data_kept": True},
            ) from exc

        inserted = updated = 0
        if frame.empty:
            run.issues = {"note": "Provider returned no bars for the requested range"}
        else:
            expected, calendar_source = self._expected_dates(instrument, provider.name, start, end)
            report = validate_bars(
                frame,
                rules=self._rules_for(instrument),
                today=self.today_ist(),
                expected_dates=expected,
                calendar_source=calendar_source,
            )
            run.rows_received = report.rows_received
            run.rows_rejected = report.rows_rejected
            run.issues = report.summary()
            if report.rows_accepted == 0:
                self._finish_failed(run, "ALL_ROWS_REJECTED", "Every bar failed validation")
                raise DomainValidationError(
                    "The provider returned data, but every bar failed validation",
                    code="ALL_ROWS_REJECTED",
                    details=run.issues,
                )
            inserted, updated = repo.upsert_prices(
                self.session,
                instrument_id=instrument.id,
                source=provider.name,
                is_synthetic=provider.info.is_synthetic,
                bars=report.accepted,
            )

        run.rows_inserted, run.rows_updated = inserted, updated
        run.status = SyncStatus.SUCCEEDED
        run.finished_at = self.now()
        instrument.last_synced_at = run.finished_at
        instrument.data_provider = provider.name
        self.session.add(
            AuditLog(
                user_id=user_id,
                action="market_data.sync",
                entity_type="instrument",
                entity_id=instrument.symbol,
                details={
                    "provider": provider.name,
                    "trigger": trigger.value,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "inserted": inserted,
                    "updated": updated,
                    "rejected": run.rows_rejected,
                },
                request_id=request_id_ctx.get(),
            )
        )
        self.session.commit()
        self.cache.incr(self._version_key(instrument.symbol))
        logger.info(
            "synced %s from %s: +%d new, %d updated, %d rejected",
            instrument.symbol,
            provider.name,
            inserted,
            updated,
            run.rows_rejected,
        )
        return run

    def _finish_failed(self, run: DataSyncRun, code: str, message: str) -> None:
        run.status = SyncStatus.FAILED
        run.error_code = code
        run.error_message = message[:1000]
        run.finished_at = self.now()
        self.session.commit()
        logger.warning("sync run %s failed: %s %s", run.id, code, message)

    def sync_all(
        self, *, provider_name: str | None = None, trigger: SyncTrigger = SyncTrigger.SCHEDULED
    ) -> BulkSyncSummary:
        provider = self.registry.get(provider_name)
        failures: dict[str, str] = {}
        instruments = repo.list_active_instruments(self.session)
        for position, instrument in enumerate(instruments):
            try:
                self.sync_instrument(
                    instrument.symbol, provider_name=provider.name, trigger=trigger
                )
            except (DomainValidationError, ExternalServiceError) as exc:
                failures[instrument.symbol] = exc.code
                self.session.rollback()
            if position < len(instruments) - 1:
                self.sleep(self.settings.market_sync_pause_seconds)
        return BulkSyncSummary(
            provider=provider.name,
            attempted=len(instruments),
            succeeded=len(instruments) - len(failures),
            failed=len(failures),
            failures=failures,
        )

    # ------------------------------------------------------------------ reads

    @staticmethod
    def _version_key(symbol: str) -> str:
        return f"prices:ver:{symbol}"

    def resolve_source(self, source: str | None) -> str:
        return self.registry.get(source).name

    def price_history(
        self, symbol: str, *, source: str | None, start: date | None, end: date | None
    ) -> PriceHistory:
        if start and end and start > end:
            raise DomainValidationError("start must be on or before end")
        instrument = self.get_instrument(symbol)
        source_name = self.resolve_source(source)
        version = self.cache.get(self._version_key(instrument.symbol)) or "0"
        key = f"prices:v{version}:{instrument.symbol}:{source_name}:{start}:{end}"

        cached = self.cache.get(key)
        if cached is not None:
            bars: list[dict[str, Any]] = json.loads(cached)
            from_cache = True
        else:
            rows = repo.get_prices(self.session, instrument.id, source_name, start, end)
            bars = [_bar_dict(row) for row in rows]
            self.cache.set(key, json.dumps(bars), self.settings.cache_ttl_seconds)
            from_cache = False

        latest = repo.latest_trade_dates(self.session, [instrument.id], source_name).get(
            instrument.id
        )
        return PriceHistory(
            instrument=instrument,
            source=source_name,
            is_synthetic=self.registry.is_synthetic(source_name),
            start=start,
            end=end,
            bars=bars,
            freshness=self.freshness_for(instrument, latest, source_name),
            served_from_cache=from_cache,
        )

    def data_status(self, symbol: str, *, source: str | None) -> DataStatus:
        instrument = self.get_instrument(symbol)
        source_name = self.resolve_source(source)
        rows = repo.get_prices(self.session, instrument.id, source_name)
        quality: dict[str, Any] = {"note": "No stored data to assess"}
        latest = rows[-1].trade_date if rows else None
        if rows:
            frame = pd.DataFrame([_bar_dict(row) for row in rows])
            frame["trade_date"] = [row.trade_date for row in rows]
            frame["volume"] = frame["volume"].astype("Int64")
            frame["split_ratio"] = float("nan")
            frame["dividend"] = float("nan")
            expected, calendar_source = self._expected_dates(
                instrument, source_name, rows[0].trade_date, rows[-1].trade_date
            )
            quality = validate_bars(
                frame,
                rules=self._rules_for(instrument),
                today=self.today_ist(),
                expected_dates=expected,
                calendar_source=calendar_source,
            ).summary()
        return DataStatus(
            instrument=instrument,
            source=source_name,
            is_synthetic=self.registry.is_synthetic(source_name),
            freshness=self.freshness_for(instrument, latest, source_name),
            coverage=repo.source_coverage(self.session, instrument.id),
            quality=quality,
            recent_runs=repo.recent_sync_runs(self.session, instrument_id=instrument.id, limit=10),
        )


def _bar_dict(row: DailyPrice) -> dict[str, Any]:
    """Stored as exact NUMERIC; sent as JSON numbers for charting (4 decimal places max)."""
    return {
        "trade_date": row.trade_date.isoformat(),
        "open": float(row.open),
        "high": float(row.high),
        "low": float(row.low),
        "close": float(row.close),
        "adj_close": float(row.adj_close) if row.adj_close is not None else None,
        "volume": row.volume,
    }
