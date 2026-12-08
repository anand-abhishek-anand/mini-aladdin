"""Stored risk runs (VaR, decomposition, stress tests). SQL only; no risk logic here."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Instrument, RiskAnalysisResult
from app.models.enums import InstrumentType, RiskAnalysisType


def add_runs(session: Session, rows: Iterable[RiskAnalysisResult]) -> None:
    session.add_all(list(rows))
    session.flush()


def latest_of_type(
    session: Session, portfolio_id: uuid.UUID, analysis_type: RiskAnalysisType
) -> RiskAnalysisResult | None:
    return session.scalars(
        select(RiskAnalysisResult)
        .where(
            RiskAnalysisResult.portfolio_id == portfolio_id,
            RiskAnalysisResult.analysis_type == analysis_type,
        )
        .order_by(RiskAnalysisResult.created_at.desc())
        .limit(1)
    ).first()


def list_runs(
    session: Session,
    portfolio_id: uuid.UUID,
    types: Sequence[RiskAnalysisType],
    limit: int,
) -> list[RiskAnalysisResult]:
    return list(
        session.scalars(
            select(RiskAnalysisResult)
            .where(
                RiskAnalysisResult.portfolio_id == portfolio_id,
                RiskAnalysisResult.analysis_type.in_(list(types)),
            )
            .order_by(RiskAnalysisResult.created_at.desc())
            .limit(limit)
        )
    )


def get_run(
    session: Session, portfolio_id: uuid.UUID, run_id: uuid.UUID
) -> RiskAnalysisResult | None:
    return session.scalars(
        select(RiskAnalysisResult).where(
            RiskAnalysisResult.id == run_id, RiskAnalysisResult.portfolio_id == portfolio_id
        )
    ).first()


def all_sectors(session: Session) -> list[str]:
    return [
        s
        for s in session.scalars(
            select(Instrument.sector)
            .where(
                Instrument.sector.is_not(None), Instrument.instrument_type != InstrumentType.INDEX
            )
            .distinct()
            .order_by(Instrument.sector)
        )
        if s
    ]
