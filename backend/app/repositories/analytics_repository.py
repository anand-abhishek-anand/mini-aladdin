"""Price loading for valuation and analytics, and the valuation-snapshot projection."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal

import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import DailyPrice, PortfolioSnapshot


def closes(
    session: Session, instrument_ids: Iterable[int], source: str, start: date, end: date
) -> dict[int, list[tuple[date, Decimal]]]:
    """Traded closes (`close`, not `adj_close`) for marking positions to market.

    Valuation uses the traded close because the ledger already books dividends as cash: an
    adjusted close would count each dividend a second time.
    """
    ids = list(instrument_ids)
    result: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    if not ids:
        return result
    rows = session.execute(
        select(DailyPrice.instrument_id, DailyPrice.trade_date, DailyPrice.close)
        .where(
            DailyPrice.instrument_id.in_(ids),
            DailyPrice.source == source,
            DailyPrice.trade_date.between(start, end),
        )
        .order_by(DailyPrice.instrument_id, DailyPrice.trade_date)
    )
    for iid, day, close in rows:
        result[iid].append((day, close))
    return result


def return_prices(
    session: Session, instrument_ids: Sequence[int], source: str, start: date, end: date
) -> pd.DataFrame:
    """Total-return prices (adjusted close, falling back to close) as a date x instrument table.

    For *asset* returns (correlation, benchmark) the adjusted close is right: it includes the
    dividend, as a holder would have earned it. Missing days stay NaN, never filled.
    """
    if not instrument_ids:
        return pd.DataFrame()
    rows = session.execute(
        select(
            DailyPrice.trade_date,
            DailyPrice.instrument_id,
            func.coalesce(DailyPrice.adj_close, DailyPrice.close),
        ).where(
            DailyPrice.instrument_id.in_(list(instrument_ids)),
            DailyPrice.source == source,
            DailyPrice.trade_date.between(start, end),
        )
    ).all()
    if not rows:
        return pd.DataFrame(columns=list(instrument_ids), dtype=float)
    frame = pd.DataFrame(rows, columns=["trade_date", "instrument_id", "price"])
    frame["price"] = frame["price"].astype(float)
    table = frame.pivot(index="trade_date", columns="instrument_id", values="price").sort_index()
    table.index = pd.DatetimeIndex(table.index)
    return table


def trading_days(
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


def any_trading_days(
    session: Session, instrument_ids: Sequence[int], source: str, start: date, end: date
) -> list[date]:
    """Fallback calendar: every date on which any of the instruments traded."""
    if not instrument_ids:
        return []
    return list(
        session.scalars(
            select(DailyPrice.trade_date)
            .where(
                DailyPrice.instrument_id.in_(list(instrument_ids)),
                DailyPrice.source == source,
                DailyPrice.trade_date.between(start, end),
            )
            .distinct()
            .order_by(DailyPrice.trade_date)
        )
    )


def replace_snapshots(
    session: Session, portfolio_id: uuid.UUID, rows: Sequence[PortfolioSnapshot]
) -> None:
    """Snapshots are a projection of ledger + prices: rebuilt whole, like holdings."""
    session.execute(delete(PortfolioSnapshot).where(PortfolioSnapshot.portfolio_id == portfolio_id))
    session.add_all(rows)
    session.flush()
