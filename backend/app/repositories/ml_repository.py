"""Queries for the ML service: price panels, the stock universe, model and prediction rows."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

import pandas as pd
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.models import DailyPrice, Instrument, MLModel, MLPrediction
from app.models.enums import Exchange, InstrumentType, MLModelStatus


def company_key(instrument: Instrument) -> str:
    """The same for both listings of one company (RELIANCE.NS and RELIANCE.BO)."""
    return instrument.isin or instrument.symbol.rsplit(".", 1)[0]


def equity_universe(session: Session, source: str) -> tuple[list[Instrument], list[Instrument]]:
    """(included, duplicates): active equities with prices from `source`, one listing per company.

    A company listed on both NSE and BSE would otherwise be counted twice, so the NSE listing is
    kept (larger volume, longer stored history). The company key is the ISIN when known, else
    the symbol without its exchange suffix (RELIANCE.NS and RELIANCE.BO -> RELIANCE).
    """
    with_prices = select(DailyPrice.instrument_id).where(DailyPrice.source == source).distinct()
    rows = session.scalars(
        select(Instrument)
        .where(
            Instrument.instrument_type == InstrumentType.EQUITY,
            Instrument.is_active.is_(True),
            Instrument.id.in_(with_prices),
        )
        .order_by(Instrument.symbol)
    ).all()
    by_company: dict[str, Instrument] = {}
    duplicates: list[Instrument] = []
    for inst in sorted(rows, key=lambda i: (i.exchange is not Exchange.NSE, i.symbol)):
        key = company_key(inst)
        if key in by_company:
            duplicates.append(inst)
        else:
            by_company[key] = inst
    included = sorted(by_company.values(), key=lambda i: i.symbol)
    return included, duplicates


def price_panels(
    session: Session, instrument_ids: Sequence[int], source: str
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(total-return prices, volumes) as date x instrument_id tables, all stored history."""
    rows = session.execute(
        select(
            DailyPrice.trade_date,
            DailyPrice.instrument_id,
            func.coalesce(DailyPrice.adj_close, DailyPrice.close),
            DailyPrice.volume,
        ).where(DailyPrice.instrument_id.in_(list(instrument_ids)), DailyPrice.source == source)
    ).all()
    frame = pd.DataFrame(rows, columns=["trade_date", "instrument_id", "price", "volume"])
    if frame.empty:
        return pd.DataFrame(), pd.DataFrame()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    frame["price"] = frame["price"].astype(float)
    frame["volume"] = frame["volume"].astype(float)
    prices = frame.pivot(index="trade_date", columns="instrument_id", values="price").sort_index()
    volumes = frame.pivot(index="trade_date", columns="instrument_id", values="volume").sort_index()
    return prices, volumes


def any_synthetic(session: Session, instrument_ids: Sequence[int], source: str) -> bool:
    return bool(
        session.scalar(
            select(func.bool_or(DailyPrice.is_synthetic)).where(
                DailyPrice.instrument_id.in_(list(instrument_ids)), DailyPrice.source == source
            )
        )
    )


def lock_training(session: Session) -> None:
    """Serialise training runs (version numbers, deploy/retire) until this transaction ends."""
    session.execute(text("SELECT pg_advisory_xact_lock(6060606)"))


def next_version(session: Session, name: str) -> int:
    current = session.scalar(select(func.max(MLModel.version)).where(MLModel.name == name))
    return int(current or 0) + 1


def deployed(session: Session, name: str) -> MLModel | None:
    return session.scalar(
        select(MLModel).where(MLModel.name == name, MLModel.status == MLModelStatus.DEPLOYED)
    )


def latest_model(session: Session, name: str) -> MLModel | None:
    return session.scalar(
        select(MLModel).where(MLModel.name == name).order_by(MLModel.version.desc()).limit(1)
    )


def list_models(session: Session, name: str | None = None, limit: int = 50) -> list[MLModel]:
    query = select(MLModel).order_by(MLModel.created_at.desc(), MLModel.version.desc())
    if name:
        query = query.where(MLModel.name == name)
    return list(session.scalars(query.limit(limit)))


def get_model(session: Session, model_id: uuid.UUID) -> MLModel | None:
    return session.get(MLModel, model_id)


def replace_predictions(
    session: Session, model_id: uuid.UUID, as_of: date, rows: list[MLPrediction]
) -> None:
    """Idempotent: re-running the forecast for the same day replaces that day's rows."""
    session.execute(
        delete(MLPrediction).where(
            MLPrediction.model_id == model_id, MLPrediction.as_of_date == as_of
        )
    )
    session.add_all(rows)


def latest_prediction(
    session: Session, model_id: uuid.UUID, symbol: str
) -> tuple[MLPrediction, Instrument] | None:
    """The stock's forecast from the model's newest forecast date, if it has one."""
    newest = (
        select(func.max(MLPrediction.as_of_date))
        .where(MLPrediction.model_id == model_id)
        .scalar_subquery()
    )
    row = session.execute(
        select(MLPrediction, Instrument)
        .join(Instrument, Instrument.id == MLPrediction.instrument_id)
        .where(
            MLPrediction.model_id == model_id,
            MLPrediction.as_of_date == newest,
            func.upper(Instrument.symbol) == symbol.upper(),
        )
    ).first()
    return None if row is None else (row[0], row[1])


def latest_predictions(
    session: Session, model_id: uuid.UUID
) -> list[tuple[MLPrediction, Instrument]]:
    newest = (
        select(func.max(MLPrediction.as_of_date))
        .where(MLPrediction.model_id == model_id)
        .scalar_subquery()
    )
    return [
        (pred, inst)
        for pred, inst in session.execute(
            select(MLPrediction, Instrument)
            .join(Instrument, Instrument.id == MLPrediction.instrument_id)
            .where(MLPrediction.model_id == model_id, MLPrediction.as_of_date == newest)
            .order_by(Instrument.symbol)
        )
    ]
