"""Database access for instruments, prices, benchmarks and sync runs.

Repositories contain SQL and nothing else: no business rules, no HTTP. Services call them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import pandas as pd
from sqlalchemy import Select, and_, case, func, literal_column, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Benchmark, DailyPrice, DataSyncRun, Instrument
from app.models.enums import Exchange, InstrumentType, SyncStatus

_PRICE_COLUMNS = ("open", "high", "low", "close", "adj_close", "volume")
_UPSERT_CHUNK = 1_000


@dataclass(frozen=True)
class SourceCoverage:
    source: str
    is_synthetic: bool
    bar_count: int
    first_date: date
    last_date: date


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_instruments(
    session: Session,
    query: str | None,
    *,
    exchange: Exchange | None = None,
    instrument_type: InstrumentType | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Instrument], int]:
    stmt: Select[Any] = select(Instrument).where(Instrument.is_active.is_(True))
    order: list[Any] = []
    if query:
        term = query.strip().upper()
        escaped = _escape_like(term)
        stmt = stmt.where(
            or_(
                Instrument.symbol.ilike(f"{escaped}%", escape="\\"),
                Instrument.name.ilike(f"%{_escape_like(query.strip())}%", escape="\\"),
            )
        )
        # Rank: exact symbol ("TCS" matches TCS.NS) > symbol prefix > name match.
        order.append(
            case(
                (
                    or_(
                        Instrument.symbol == term,
                        Instrument.symbol.like(f"{escaped}.%", escape="\\"),
                    ),
                    0,
                ),
                (Instrument.symbol.like(f"{escaped}%", escape="\\"), 1),
                else_=2,
            )
        )
    if exchange:
        stmt = stmt.where(Instrument.exchange == exchange)
    if instrument_type:
        stmt = stmt.where(Instrument.instrument_type == instrument_type)
    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(stmt.order_by(*order, Instrument.symbol).limit(limit).offset(offset))
    return list(rows.all()), total


def get_instrument_by_symbol(session: Session, symbol: str) -> Instrument | None:
    return session.scalar(select(Instrument).where(Instrument.symbol == symbol.strip().upper()))


def list_active_instruments(session: Session) -> list[Instrument]:
    # Indices first: the NIFTY 50 calendar is then available when validating equities.
    index_first = case((Instrument.instrument_type == InstrumentType.INDEX, 0), else_=1)
    stmt = select(Instrument).where(Instrument.is_active.is_(True))
    return list(session.scalars(stmt.order_by(index_first, Instrument.symbol)))


def latest_trade_dates(
    session: Session, instrument_ids: Sequence[int], source: str
) -> dict[int, date]:
    if not instrument_ids:
        return {}
    rows = session.execute(
        select(DailyPrice.instrument_id, func.max(DailyPrice.trade_date))
        .where(DailyPrice.instrument_id.in_(instrument_ids), DailyPrice.source == source)
        .group_by(DailyPrice.instrument_id)
    )
    return {instrument_id: latest for instrument_id, latest in rows}


def source_coverage(session: Session, instrument_id: int) -> list[SourceCoverage]:
    rows = session.execute(
        select(
            DailyPrice.source,
            func.bool_or(DailyPrice.is_synthetic),
            func.count(),
            func.min(DailyPrice.trade_date),
            func.max(DailyPrice.trade_date),
        )
        .where(DailyPrice.instrument_id == instrument_id)
        .group_by(DailyPrice.source)
        .order_by(DailyPrice.source)
    )
    return [SourceCoverage(*row) for row in rows]


def get_prices(
    session: Session,
    instrument_id: int,
    source: str,
    start: date | None = None,
    end: date | None = None,
) -> list[DailyPrice]:
    stmt = select(DailyPrice).where(
        DailyPrice.instrument_id == instrument_id, DailyPrice.source == source
    )
    if start:
        stmt = stmt.where(DailyPrice.trade_date >= start)
    if end:
        stmt = stmt.where(DailyPrice.trade_date <= end)
    return list(session.scalars(stmt.order_by(DailyPrice.trade_date)))


def get_trade_dates(
    session: Session, instrument_id: int, source: str, start: date, end: date
) -> list[date]:
    return list(
        session.scalars(
            select(DailyPrice.trade_date)
            .where(
                DailyPrice.instrument_id == instrument_id,
                DailyPrice.source == source,
                DailyPrice.trade_date.between(start, end),
            )
            .order_by(DailyPrice.trade_date)
        )
    )


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value)):
        return None
    # Via str(round(...)): Decimal(2602.35) would give 2602.349999999999909050529822707176.
    return Decimal(str(round(float(value), 4)))


def _to_int(value: Any) -> int | None:
    if value is None or value is pd.NA or (isinstance(value, float) and math.isnan(value)):
        return None
    return int(value)


def upsert_prices(
    session: Session,
    *,
    instrument_id: int,
    source: str,
    is_synthetic: bool,
    bars: pd.DataFrame,
) -> tuple[int, int]:
    """Insert new bars and update changed ones. Returns (inserted, updated).

    `INSERT ... ON CONFLICT (instrument_id, trade_date, source) DO UPDATE ... WHERE <changed>`
    makes the sync **idempotent**: running it twice stores each bar once, and unchanged rows are
    not rewritten. `RETURNING (xmax = 0)` distinguishes the two cases: PostgreSQL's system column
    `xmax` is 0 for a freshly inserted row version and non-zero for an updated one.
    """
    inserted = updated = 0
    records = [
        {
            "instrument_id": instrument_id,
            "trade_date": row["trade_date"],
            "open": _to_decimal(row["open"]),
            "high": _to_decimal(row["high"]),
            "low": _to_decimal(row["low"]),
            "close": _to_decimal(row["close"]),
            "adj_close": _to_decimal(row["adj_close"]),
            "volume": _to_int(row["volume"]),
            "source": source,
            "is_synthetic": is_synthetic,
        }
        for row in bars.to_dict("records")
    ]
    for chunk_start in range(0, len(records), _UPSERT_CHUNK):
        chunk = records[chunk_start : chunk_start + _UPSERT_CHUNK]
        base = insert(DailyPrice).values(chunk)
        excluded = base.excluded
        current = tuple_(*(getattr(DailyPrice, c) for c in _PRICE_COLUMNS))
        incoming = tuple_(*(getattr(excluded, c) for c in _PRICE_COLUMNS))
        stmt: Any = base.on_conflict_do_update(
            index_elements=["instrument_id", "trade_date", "source"],
            set_={**{c: getattr(excluded, c) for c in _PRICE_COLUMNS}, "ingested_at": func.now()},
            where=current.is_distinct_from(incoming),
        ).returning(literal_column("(xmax = 0)").label("inserted"))
        for (was_inserted,) in session.execute(stmt):
            if was_inserted:
                inserted += 1
            else:
                updated += 1
    return inserted, updated


def get_benchmark_instrument(session: Session, code: str) -> Instrument | None:
    return session.scalar(
        select(Instrument)
        .join(Benchmark, Benchmark.instrument_id == Instrument.id)
        .where(Benchmark.code == code)
    )


def list_benchmarks(session: Session) -> list[tuple[Benchmark, Instrument]]:
    rows = session.execute(
        select(Benchmark, Instrument)
        .join(Instrument, Benchmark.instrument_id == Instrument.id)
        .order_by(Benchmark.code)
    )
    return [(benchmark, instrument) for benchmark, instrument in rows]


def recent_sync_runs(
    session: Session, *, instrument_id: int | None = None, limit: int = 20
) -> list[tuple[DataSyncRun, str]]:
    stmt = select(DataSyncRun, Instrument.symbol).join(
        Instrument, DataSyncRun.instrument_id == Instrument.id
    )
    if instrument_id is not None:
        stmt = stmt.where(DataSyncRun.instrument_id == instrument_id)
    rows = session.execute(
        stmt.order_by(DataSyncRun.started_at.desc(), DataSyncRun.id.desc()).limit(limit)
    )
    return [(run, symbol) for run, symbol in rows]


def last_successful_sync(session: Session, instrument_id: int, provider: str) -> DataSyncRun | None:
    return session.scalar(
        select(DataSyncRun)
        .where(
            and_(
                DataSyncRun.instrument_id == instrument_id,
                DataSyncRun.provider == provider,
                DataSyncRun.status == SyncStatus.SUCCEEDED,
            )
        )
        .order_by(DataSyncRun.finished_at.desc())
        .limit(1)
    )
