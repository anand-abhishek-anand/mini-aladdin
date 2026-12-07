"""Portfolios and the transaction ledger with its projections (cash entries, holdings)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, CreatedAtMixin, TimestampMixin, enum_column
from app.models.enums import CashEntryType, PortfolioStatus, TransactionStatus, TransactionType

if TYPE_CHECKING:
    from app.models.market import Benchmark, Instrument
    from app.models.user import User

MONEY = Numeric(20, 4)
QUANTITY = Numeric(20, 6)
PRICE = Numeric(18, 4)
COST = Numeric(20, 6)


class Portfolio(TimestampMixin, Base):
    __tablename__ = "portfolios"
    __table_args__ = (
        UniqueConstraint("owner_id", "name"),
        Index("ix_portfolios_owner_status", "owner_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    base_currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    benchmark_id: Mapped[int | None] = mapped_column(
        ForeignKey("benchmarks.id", ondelete="SET NULL")
    )
    status: Mapped[PortfolioStatus] = mapped_column(
        enum_column(PortfolioStatus, "portfolio_status", 16),
        default=PortfolioStatus.ACTIVE,
        server_default="ACTIVE",
    )
    inception_date: Mapped[date | None]
    archived_at: Mapped[datetime | None]

    owner: Mapped[User] = relationship(back_populates="portfolios")
    benchmark: Mapped[Benchmark | None] = relationship()
    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="portfolio", lazy="raise", foreign_keys="Transaction.portfolio_id"
    )
    holdings: Mapped[list[Holding]] = relationship(back_populates="portfolio", lazy="raise")


class Transaction(TimestampMixin, Base):
    """One row of the ledger: the single source of truth for positions and cash.

    Rows are never deleted or edited in place. A correction adds a reversing row that points
    back through `reverses_transaction_id`; the original is flagged REVERSED.
    """

    __tablename__ = "transactions"
    __table_args__ = (
        # Cash-only types have no instrument; every other type must have one.
        CheckConstraint(
            "(txn_type IN ('DEPOSIT', 'WITHDRAWAL')) = (instrument_id IS NULL)",
            name="instrument_matches_type",
        ),
        CheckConstraint(
            "txn_type NOT IN ('BUY', 'SELL') OR (quantity > 0 AND price >= 0)",
            name="trade_quantity_price",
        ),
        CheckConstraint(
            "txn_type <> 'SPLIT_ADJUSTMENT' OR split_ratio > 0", name="split_ratio_positive"
        ),
        CheckConstraint(
            "fees >= 0 AND taxes >= 0 AND gross_amount >= 0", name="amounts_non_negative"
        ),
        Index("ix_transactions_portfolio_trade_date", "portfolio_id", "trade_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Global insertion order. Replay sorts by (trade_date, sequence): same-day transactions
    # apply in the order they were entered. UUIDs and timestamps cannot give that order
    # (now() is identical for every row written in one database transaction).
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(), unique=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("portfolios.id", ondelete="RESTRICT")
    )
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), index=True
    )
    txn_type: Mapped[TransactionType] = mapped_column(enum_column(TransactionType, "txn_type", 20))
    trade_date: Mapped[date]
    settlement_date: Mapped[date | None]
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    gross_amount: Mapped[Decimal] = mapped_column(MONEY)  # unsigned: qty*price, or cash amount
    fees: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0), server_default="0")
    taxes: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0), server_default="0")
    net_cash_amount: Mapped[Decimal] = mapped_column(MONEY)  # signed effect on cash
    split_ratio: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[TransactionStatus] = mapped_column(
        enum_column(TransactionStatus, "txn_status", 16),
        default=TransactionStatus.ACTIVE,
        server_default="ACTIVE",
    )
    reverses_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"), unique=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    portfolio: Mapped[Portfolio] = relationship(
        back_populates="transactions", foreign_keys=[portfolio_id]
    )
    instrument: Mapped[Instrument | None] = relationship()


class CashLedgerEntry(CreatedAtMixin, Base):
    """Itemised cash movement. Cash balance = SUM(amount); no stored running balance."""

    __tablename__ = "cash_ledger_entries"
    __table_args__ = (
        CheckConstraint("amount <> 0", name="amount_non_zero"),
        Index("ix_cash_ledger_entries_portfolio_date", "portfolio_id", "entry_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("portfolios.id", ondelete="RESTRICT")
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"), index=True
    )
    entry_date: Mapped[date]
    entry_type: Mapped[CashEntryType] = mapped_column(
        enum_column(CashEntryType, "cash_entry_type", 20)
    )
    amount: Mapped[Decimal] = mapped_column(MONEY)  # + inflow, - outflow
    currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    description: Mapped[str | None] = mapped_column(String(255))


class Holding(Base):
    """Projection of the ledger: current position per portfolio and instrument."""

    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "instrument_id"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
        CheckConstraint("average_cost >= 0", name="average_cost_non_negative"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="RESTRICT"))
    quantity: Mapped[Decimal] = mapped_column(QUANTITY)
    average_cost: Mapped[Decimal] = mapped_column(COST)
    total_cost: Mapped[Decimal] = mapped_column(MONEY)
    realized_pnl: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0), server_default="0")
    dividends_received: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal(0), server_default="0"
    )
    last_transaction_date: Mapped[date | None]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    portfolio: Mapped[Portfolio] = relationship(back_populates="holdings")
    instrument: Mapped[Instrument] = relationship()
