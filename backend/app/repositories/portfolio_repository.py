"""Database access for portfolios, the ledger and its projections.

Every portfolio lookup takes the owner's id. There is deliberately no "get portfolio by id"
without an owner: the authorization check cannot be forgotten because the query cannot be
written without it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, joinedload

from app.engines.portfolio.ledger import LedgerEvent, LedgerState, MarkPrice
from app.models import (
    Benchmark,
    CashLedgerEntry,
    DailyPrice,
    Holding,
    Instrument,
    Portfolio,
    Transaction,
)
from app.models.enums import PortfolioStatus, TransactionStatus, TransactionType

MONEY_STEP = Decimal("0.0001")
COST_STEP = Decimal("0.000001")


# --- portfolios ------------------------------------------------------------------------------


def get_owned_portfolio(
    session: Session, portfolio_id: uuid.UUID, owner_id: uuid.UUID, *, lock: bool = False
) -> Portfolio | None:
    stmt = select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.owner_id == owner_id)
    if lock:
        # Row lock until commit: two simultaneous "buy" requests for the same portfolio are
        # applied one after the other, so both cannot spend the same cash. `of=Portfolio`
        # locks only the portfolio row: PostgreSQL refuses to lock the optional side of the
        # outer join that loads the benchmark.
        stmt = stmt.with_for_update(of=Portfolio)
    return session.scalar(stmt.options(joinedload(Portfolio.benchmark)))


def list_portfolios(
    session: Session, owner_id: uuid.UUID, *, include_archived: bool = False
) -> list[tuple[Portfolio, int]]:
    counts = (
        select(Transaction.portfolio_id, func.count().label("n"))
        .group_by(Transaction.portfolio_id)
        .subquery()
    )
    stmt = (
        select(Portfolio, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.portfolio_id == Portfolio.id)
        .where(Portfolio.owner_id == owner_id)
        .options(joinedload(Portfolio.benchmark))
        .order_by(Portfolio.created_at, Portfolio.name)
    )
    if not include_archived:
        stmt = stmt.where(Portfolio.status == PortfolioStatus.ACTIVE)
    return [(p, int(n)) for p, n in session.execute(stmt).all()]


def portfolio_count(session: Session, owner_id: uuid.UUID) -> int:
    query = select(func.count()).select_from(Portfolio).where(Portfolio.owner_id == owner_id)
    return session.scalar(query) or 0


def portfolio_name_taken(
    session: Session, owner_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None
) -> bool:
    stmt = select(Portfolio.id).where(
        Portfolio.owner_id == owner_id, func.lower(Portfolio.name) == name.lower()
    )
    if exclude is not None:
        stmt = stmt.where(Portfolio.id != exclude)
    return session.scalar(stmt) is not None


def get_benchmark_by_code(session: Session, code: str) -> Benchmark | None:
    return session.scalar(select(Benchmark).where(Benchmark.code == code.upper()))


def transaction_count(session: Session, portfolio_id: uuid.UUID) -> int:
    stmt = select(func.count()).where(Transaction.portfolio_id == portfolio_id)
    return int(session.scalar(stmt) or 0)


# --- ledger ----------------------------------------------------------------------------------


def _effective(stmt: Select[Transaction]) -> Select[Transaction]:
    """Transactions that still count: not reversed, and not themselves a reversal entry."""
    return stmt.where(
        Transaction.status == TransactionStatus.ACTIVE,
        Transaction.reverses_transaction_id.is_(None),
    )


def to_event(txn: Transaction) -> LedgerEvent:
    return LedgerEvent(
        id=txn.id,
        sequence=txn.sequence,
        trade_date=txn.trade_date,
        txn_type=txn.txn_type,
        instrument_id=txn.instrument_id,
        quantity=txn.quantity,
        price=txn.price,
        gross_amount=txn.gross_amount,
        fees=txn.fees,
        taxes=txn.taxes,
        split_ratio=txn.split_ratio,
    )


def ledger_events(
    session: Session, portfolio_id: uuid.UUID, *, exclude: uuid.UUID | None = None
) -> list[LedgerEvent]:
    stmt = _effective(select(Transaction).where(Transaction.portfolio_id == portfolio_id))
    if exclude is not None:
        stmt = stmt.where(Transaction.id != exclude)
    rows = session.scalars(stmt.order_by(Transaction.trade_date, Transaction.sequence))
    return [to_event(t) for t in rows]


def list_transactions(
    session: Session,
    portfolio_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
    txn_type: TransactionType | None = None,
    instrument_id: int | None = None,
) -> tuple[list[Transaction], int]:
    where = [Transaction.portfolio_id == portfolio_id]
    if txn_type is not None:
        where.append(Transaction.txn_type == txn_type)
    if instrument_id is not None:
        where.append(Transaction.instrument_id == instrument_id)
    total = int(session.scalar(select(func.count()).where(*where)) or 0)
    rows = session.scalars(
        select(Transaction)
        .where(*where)
        .options(joinedload(Transaction.instrument))
        .order_by(Transaction.trade_date.desc(), Transaction.sequence.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def get_transaction(
    session: Session, portfolio_id: uuid.UUID, txn_id: uuid.UUID
) -> Transaction | None:
    return session.scalar(
        select(Transaction)
        .where(Transaction.id == txn_id, Transaction.portfolio_id == portfolio_id)
        .options(joinedload(Transaction.instrument))
    )


def cash_entries_for(session: Session, txn_id: uuid.UUID) -> list[CashLedgerEntry]:
    stmt = select(CashLedgerEntry).where(CashLedgerEntry.transaction_id == txn_id)
    return list(session.scalars(stmt.order_by(CashLedgerEntry.id)))


def list_cash_entries(
    session: Session, portfolio_id: uuid.UUID, *, limit: int, offset: int
) -> list[CashLedgerEntry]:
    stmt = (
        select(CashLedgerEntry)
        .where(CashLedgerEntry.portfolio_id == portfolio_id)
        .order_by(CashLedgerEntry.entry_date.desc(), CashLedgerEntry.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(session.scalars(stmt))


def cash_balance(session: Session, portfolio_id: uuid.UUID) -> Decimal:
    stmt = select(func.coalesce(func.sum(CashLedgerEntry.amount), 0)).where(
        CashLedgerEntry.portfolio_id == portfolio_id
    )
    return Decimal(session.scalar(stmt) or 0)


# --- holdings projection -------------------------------------------------------------------


def replace_holdings(session: Session, portfolio_id: uuid.UUID, state: LedgerState) -> None:
    """Rewrite the holdings projection from a fresh replay.

    Rebuilding from scratch (instead of patching one row) cannot accumulate drift: a back-dated
    transaction changes average cost and realized P&L for everything after it.
    """
    session.execute(delete(Holding).where(Holding.portfolio_id == portfolio_id))
    for position in state.positions.values():
        session.add(
            Holding(
                portfolio_id=portfolio_id,
                instrument_id=position.instrument_id,
                quantity=position.quantity.quantize(COST_STEP),
                average_cost=position.average_cost.quantize(COST_STEP),
                total_cost=position.total_cost.quantize(MONEY_STEP),
                realized_pnl=position.realized_pnl.quantize(MONEY_STEP),
                dividends_received=position.dividends.quantize(MONEY_STEP),
                last_transaction_date=position.last_transaction_date,
            )
        )
    session.flush()


def list_holdings(session: Session, portfolio_id: uuid.UUID) -> list[Holding]:
    stmt = (
        select(Holding)
        .where(Holding.portfolio_id == portfolio_id)
        .options(joinedload(Holding.instrument))
    )
    return list(session.scalars(stmt))


# --- prices ----------------------------------------------------------------------------------


def latest_marks(
    session: Session, instrument_ids: Iterable[int], source: str
) -> dict[int, MarkPrice]:
    ids = list(instrument_ids)
    if not ids:
        return {}
    # DISTINCT ON keeps the first row per instrument in ORDER BY order: the latest date.
    stmt = (
        select(DailyPrice.instrument_id, DailyPrice.close, DailyPrice.trade_date)
        .where(DailyPrice.instrument_id.in_(ids), DailyPrice.source == source)
        .ext(distinct_on(DailyPrice.instrument_id))
        .order_by(DailyPrice.instrument_id, DailyPrice.trade_date.desc())
    )
    return {
        iid: MarkPrice(price=close, price_date=day, source=source)
        for iid, close, day in session.execute(stmt).all()
    }


def close_on(session: Session, instrument_id: int, source: str, day: date) -> Decimal | None:
    stmt = select(DailyPrice.close).where(
        DailyPrice.instrument_id == instrument_id,
        DailyPrice.source == source,
        DailyPrice.trade_date == day,
    )
    return session.scalar(stmt)


def instruments_by_id(session: Session, ids: Sequence[int]) -> dict[int, Instrument]:
    if not ids:
        return {}
    return {i.id: i for i in session.scalars(select(Instrument).where(Instrument.id.in_(ids)))}
