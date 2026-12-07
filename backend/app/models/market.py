"""Reference and market data: instruments, daily OHLCV prices, benchmarks."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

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
    false,
    func,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, enum_column, json_default
from app.models.enums import Exchange, InstrumentType, SyncStatus, SyncTrigger

PRICE = Numeric(18, 4)


class Instrument(TimestampMixin, Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)  # provider symbol: TCS.NS
    exchange: Mapped[Exchange] = mapped_column(enum_column(Exchange, "exchange", 8))
    name: Mapped[str] = mapped_column(String(200), index=True)
    isin: Mapped[str | None] = mapped_column(String(12), index=True)  # same ISIN on NSE and BSE
    instrument_type: Mapped[InstrumentType] = mapped_column(
        enum_column(InstrumentType, "instrument_type", 16)
    )
    sector: Mapped[str | None] = mapped_column(String(100), index=True)
    industry: Mapped[str | None] = mapped_column(String(150))
    currency: Mapped[str] = mapped_column(String(3), default="INR", server_default="INR")
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())
    data_provider: Mapped[str | None] = mapped_column(String(50))
    last_synced_at: Mapped[datetime | None]

    prices: Mapped[list[DailyPrice]] = relationship(
        back_populates="instrument", lazy="raise", passive_deletes=True
    )

    def __repr__(self) -> str:
        return f"Instrument({self.symbol})"


class DailyPrice(Base):
    __tablename__ = "daily_prices"
    __table_args__ = (
        # Re-syncing upserts on this key; real and synthetic series stay separate.
        UniqueConstraint("instrument_id", "trade_date", "source"),
        CheckConstraint("open > 0 AND high > 0 AND low > 0 AND close > 0", name="prices_positive"),
        CheckConstraint("high >= low", name="high_gte_low"),
        CheckConstraint("adj_close IS NULL OR adj_close > 0", name="adj_close_positive"),
        CheckConstraint("volume IS NULL OR volume >= 0", name="volume_non_negative"),
        Index("ix_daily_prices_trade_date", "trade_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    trade_date: Mapped[date]
    open: Mapped[Decimal] = mapped_column(PRICE)
    high: Mapped[Decimal] = mapped_column(PRICE)
    low: Mapped[Decimal] = mapped_column(PRICE)
    close: Mapped[Decimal] = mapped_column(PRICE)
    adj_close: Mapped[Decimal | None] = mapped_column(PRICE)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(50))
    is_synthetic: Mapped[bool] = mapped_column(default=False, server_default=false())
    ingested_at: Mapped[datetime] = mapped_column(server_default=func.now())

    instrument: Mapped[Instrument] = relationship(back_populates="prices")


class Benchmark(TimestampMixin, Base):
    __tablename__ = "benchmarks"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)  # NIFTY50, SENSEX
    name: Mapped[str] = mapped_column(String(100))
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="RESTRICT"), unique=True
    )
    description: Mapped[str | None] = mapped_column(Text)

    instrument: Mapped[Instrument] = relationship()


class DataSyncRun(Base):
    """One attempt to pull prices for one instrument from one provider.

    Failed runs are kept too: they explain gaps and stale data ("Yahoo was rate-limiting on
    2026-12-07"), and the last *successful* run is what freshness is measured against.
    """

    __tablename__ = "data_sync_runs"
    __table_args__ = (
        Index("ix_data_sync_runs_instrument_started", "instrument_id", "started_at"),
        CheckConstraint(
            "rows_received >= 0 AND rows_inserted >= 0 AND rows_updated >= 0"
            " AND rows_rejected >= 0",
            name="row_counts_non_negative",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(50))
    trigger: Mapped[SyncTrigger] = mapped_column(enum_column(SyncTrigger, "sync_trigger", 16))
    status: Mapped[SyncStatus] = mapped_column(enum_column(SyncStatus, "sync_status", 16))
    requested_start: Mapped[date]
    requested_end: Mapped[date]
    rows_received: Mapped[int] = mapped_column(default=0, server_default="0")
    rows_inserted: Mapped[int] = mapped_column(default=0, server_default="0")
    rows_updated: Mapped[int] = mapped_column(default=0, server_default="0")
    rows_rejected: Mapped[int] = mapped_column(default=0, server_default="0")
    # Validation summary: counts by issue code plus the first few issues (capped).
    issues: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default, server_default="{}")
    error_code: Mapped[str | None] = mapped_column(String(50))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None]
