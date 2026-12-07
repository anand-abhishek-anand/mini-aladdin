"""Request/response models for portfolios and the ledger.

Money and quantities are `Decimal` and travel as JSON **strings** ("1341.5000"). A JSON number
becomes a binary float in JavaScript and in many other clients; a string keeps every paisa.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import CashEntryType, PortfolioStatus, TransactionStatus, TransactionType

Quantity = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=6)]
Price = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=4)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]
Charge = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
Ratio = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=6)]


# --- portfolios ---------------------------------------------------------------------------


class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    benchmark_code: str | None = Field(default="NIFTY50", max_length=32)


class PortfolioUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    benchmark_code: str | None = Field(default=None, max_length=32)


class PortfolioOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    base_currency: str
    benchmark_code: str | None
    status: PortfolioStatus
    inception_date: date | None
    created_at: datetime
    transaction_count: int


# --- transactions ---------------------------------------------------------------------------

_FIELDS_BY_TYPE: dict[TransactionType, tuple[set[str], set[str]]] = {
    # type: (required, allowed-but-optional). Anything else must be absent.
    TransactionType.BUY: ({"symbol", "quantity", "price"}, {"fees", "taxes"}),
    TransactionType.SELL: ({"symbol", "quantity", "price"}, {"fees", "taxes"}),
    TransactionType.DEPOSIT: ({"amount"}, set()),
    TransactionType.WITHDRAWAL: ({"amount"}, set()),
    TransactionType.DIVIDEND: ({"symbol", "amount"}, {"taxes"}),
    TransactionType.SPLIT_ADJUSTMENT: ({"symbol", "split_ratio"}, set()),
}
_OPTIONAL_FIELDS = ("symbol", "quantity", "price", "amount", "split_ratio", "fees", "taxes")


class TransactionCreate(BaseModel):
    """One ledger entry. Which fields apply depends on `txn_type`:

    * BUY / SELL: symbol, quantity, price, optional fees (brokerage, exchange, GST) and taxes
      (STT, stamp duty).
    * DEPOSIT / WITHDRAWAL: amount.
    * DIVIDEND: symbol, amount (gross), optional taxes (TDS deducted).
    * SPLIT_ADJUSTMENT: symbol, split_ratio = new shares per old share (1:2 split → 2;
      1:1 bonus → 2; 5:1 consolidation → 0.2).
    """

    txn_type: TransactionType
    trade_date: date
    symbol: str | None = Field(default=None, max_length=32)
    quantity: Quantity | None = None
    price: Price | None = None
    amount: Amount | None = None
    split_ratio: Ratio | None = None
    fees: Charge | None = None
    taxes: Charge | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _fields_match_type(self) -> Self:
        required, optional = _FIELDS_BY_TYPE[self.txn_type]
        present = {name for name in _OPTIONAL_FIELDS if getattr(self, name) is not None}
        if missing := required - present:
            raise ValueError(f"{self.txn_type.value} needs: {', '.join(sorted(missing))}")
        if extra := present - required - optional:
            raise ValueError(f"{self.txn_type.value} does not take: {', '.join(sorted(extra))}")
        if self.split_ratio == 1:
            raise ValueError("A split ratio of 1 changes nothing")
        return self


class TransactionReverse(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    sequence: int
    txn_type: TransactionType
    trade_date: date
    settlement_date: date | None
    symbol: str | None
    instrument_name: str | None
    quantity: Decimal | None
    price: Decimal | None
    gross_amount: Decimal
    fees: Decimal
    taxes: Decimal
    net_cash_amount: Decimal
    split_ratio: Decimal | None
    notes: str | None
    status: TransactionStatus
    reverses_transaction_id: uuid.UUID | None
    created_at: datetime


class TransactionResult(BaseModel):
    transaction: TransactionOut
    warnings: list[str] = []


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    limit: int
    offset: int


class CashEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    transaction_id: uuid.UUID
    entry_date: date
    entry_type: CashEntryType
    amount: Decimal
    description: str | None


# --- holdings and summary ---------------------------------------------------------------------


class HoldingOut(BaseModel):
    symbol: str
    name: str
    sector: str | None
    quantity: Decimal
    average_cost: Decimal
    total_cost: Decimal
    realized_pnl: Decimal
    dividends: Decimal
    last_transaction_date: date | None
    last_price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_pnl: Decimal | None
    unrealized_pct: Decimal | None
    weight: Decimal | None = Field(description="Share of invested market value (excl. cash)")


class PortfolioSummary(BaseModel):
    portfolio_id: uuid.UUID
    price_source: str
    prices_synthetic: bool
    oldest_price_date: date | None
    cash: Decimal
    net_contributions: Decimal
    invested_cost: Decimal
    market_value: Decimal | None = Field(
        description="None when any open holding has no stored price: we do not guess"
    )
    total_value: Decimal | None
    unrealized_pnl: Decimal | None
    realized_pnl: Decimal
    dividends: Decimal
    fees_and_taxes: Decimal
    total_pnl: Decimal | None
    missing_prices: list[str]
    holdings: list[HoldingOut]
    closed_positions: list[HoldingOut]


class ReconcileReport(BaseModel):
    """Rebuild everything from the raw ledger and compare it with the stored projections."""

    ok: bool
    cash_from_entries: Decimal
    cash_from_replay: Decimal
    holdings_checked: int
    differences: list[str]
