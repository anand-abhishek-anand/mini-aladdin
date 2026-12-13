"""Stored optimisation runs. SQL only; no optimisation logic here.

A run writes one row per method, sharing `run_group`. The equal-weight row always exists (it has
an answer whenever the limits are possible) and also carries the full report.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Instrument, OptimizationResult
from app.models.enums import InstrumentType, OptimizationMethod


def add_run(session: Session, rows: Sequence[OptimizationResult]) -> None:
    session.add_all(rows)
    session.flush()


def reports(session: Session, portfolio_id: uuid.UUID, limit: int) -> list[OptimizationResult]:
    """The rows that carry a full report, newest first."""
    return list(
        session.scalars(
            select(OptimizationResult)
            .where(
                OptimizationResult.portfolio_id == portfolio_id,
                OptimizationResult.method == OptimizationMethod.EQUAL_WEIGHT,
            )
            .order_by(OptimizationResult.created_at.desc())
            .limit(limit)
        )
    )


def report(
    session: Session, portfolio_id: uuid.UUID, run_group: uuid.UUID
) -> OptimizationResult | None:
    return session.scalar(
        select(OptimizationResult).where(
            OptimizationResult.portfolio_id == portfolio_id,
            OptimizationResult.run_group == run_group,
            OptimizationResult.method == OptimizationMethod.EQUAL_WEIGHT,
        )
    )


def instruments_by_symbol(session: Session, symbols: Sequence[str]) -> dict[str, Instrument]:
    """Active, investable instruments by upper-case symbol."""
    rows = session.scalars(
        select(Instrument).where(
            func.upper(Instrument.symbol).in_([s.upper() for s in symbols]),
            Instrument.is_active.is_(True),
            Instrument.instrument_type != InstrumentType.INDEX,
        )
    )
    return {row.symbol.upper(): row for row in rows}
