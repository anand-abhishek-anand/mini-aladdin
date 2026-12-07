"""Ledger replay: turn a list of transactions into cash, positions and P&L.

Pure functions only: no database, no clock, no floats. Everything is `Decimal`, because a ledger
must reconcile to the paisa, and binary floats cannot represent 0.1 exactly.

Cost-basis method: **weighted average cost** (what Indian brokers' P&L screens show).
* BUY adds `quantity` and `gross + fees + taxes` to the position's total cost. Brokerage, STT
  and stamp duty paid on purchase are part of what the shares cost you.
* SELL removes cost in proportion to the quantity sold. Average cost is unchanged by a sale;
  realized P&L = (gross - fees - taxes) - cost removed.
* SPLIT multiplies quantity by the ratio; total cost is unchanged, so average cost divides.
* DIVIDEND is cash income: it raises cash and `dividends`, not realized trading P&L.

The ledger must be valid **at every point in time**, not just at the end. Replaying in
(trade_date, sequence) order and checking after each event is what rejects a back-dated sell
of shares bought later, or a reversal of the deposit that funded later purchases.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.models.enums import CashEntryType, TransactionType

ZERO = Decimal(0)

CASH_ONLY = frozenset({TransactionType.DEPOSIT, TransactionType.WITHDRAWAL})


@dataclass(frozen=True)
class LedgerEvent:
    """The parts of a transaction that affect state."""

    id: uuid.UUID
    sequence: int
    trade_date: date
    txn_type: TransactionType
    instrument_id: int | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    gross_amount: Decimal = ZERO
    fees: Decimal = ZERO
    taxes: Decimal = ZERO
    split_ratio: Decimal | None = None


@dataclass
class Position:
    instrument_id: int
    quantity: Decimal = ZERO
    total_cost: Decimal = ZERO
    realized_pnl: Decimal = ZERO
    dividends: Decimal = ZERO
    fees_and_taxes: Decimal = ZERO
    last_transaction_date: date | None = None

    @property
    def average_cost(self) -> Decimal:
        return self.total_cost / self.quantity if self.quantity else ZERO

    @property
    def is_open(self) -> bool:
        return self.quantity > 0


@dataclass
class LedgerState:
    cash: Decimal = ZERO
    deposits: Decimal = ZERO
    withdrawals: Decimal = ZERO
    fees_and_taxes: Decimal = ZERO
    positions: dict[int, Position] = field(default_factory=dict)
    events_applied: int = 0

    @property
    def realized_pnl(self) -> Decimal:
        return sum((p.realized_pnl for p in self.positions.values()), ZERO)

    @property
    def dividends(self) -> Decimal:
        return sum((p.dividends for p in self.positions.values()), ZERO)

    @property
    def cost_of_open_positions(self) -> Decimal:
        return sum((p.total_cost for p in self.positions.values() if p.is_open), ZERO)

    @property
    def net_contributions(self) -> Decimal:
        return self.deposits - self.withdrawals


class LedgerViolationError(Exception):
    """Applying an event would make the ledger invalid at that point in time."""

    def __init__(self, code: str, message: str, event: LedgerEvent) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.event = event


# --- cash effects -----------------------------------------------------------------------


def net_cash_effect(
    txn_type: TransactionType, gross: Decimal, fees: Decimal = ZERO, taxes: Decimal = ZERO
) -> Decimal:
    """Signed change in cash. Outflows are negative."""
    match txn_type:
        case TransactionType.BUY | TransactionType.WITHDRAWAL:
            return -(gross + fees + taxes)
        case TransactionType.SELL | TransactionType.DEPOSIT | TransactionType.DIVIDEND:
            return gross - fees - taxes
        case TransactionType.SPLIT_ADJUSTMENT:
            return ZERO
    raise ValueError(f"unknown transaction type {txn_type}")  # pragma: no cover


def cash_entries(
    txn_type: TransactionType, gross: Decimal, fees: Decimal = ZERO, taxes: Decimal = ZERO
) -> list[tuple[CashEntryType, Decimal]]:
    """Itemised cash movements (principal, fee, tax) whose sum equals `net_cash_effect`.

    Itemising lets reports answer "how much did I pay in charges?" without re-deriving it.
    """
    principal: dict[TransactionType, tuple[CashEntryType, Decimal]] = {
        TransactionType.BUY: (CashEntryType.TRADE_PRINCIPAL, -gross),
        TransactionType.SELL: (CashEntryType.TRADE_PRINCIPAL, gross),
        TransactionType.DEPOSIT: (CashEntryType.DEPOSIT, gross),
        TransactionType.WITHDRAWAL: (CashEntryType.WITHDRAWAL, -gross),
        TransactionType.DIVIDEND: (CashEntryType.DIVIDEND, gross),
    }
    if txn_type not in principal:
        return []
    entries = [principal[txn_type], (CashEntryType.FEE, -fees), (CashEntryType.TAX, -taxes)]
    return [(kind, amount) for kind, amount in entries if amount != 0]


# --- replay -----------------------------------------------------------------------------


def _ordered(events: Iterable[LedgerEvent]) -> list[LedgerEvent]:
    return sorted(events, key=lambda e: (e.trade_date, e.sequence))


def _require(condition: bool, code: str, message: str, event: LedgerEvent) -> None:
    if not condition:
        raise LedgerViolationError(code, message, event)


def apply_event(state: LedgerState, event: LedgerEvent) -> None:
    """Apply one event in place, raising LedgerViolationError if it is impossible."""
    kind = event.txn_type
    charges = event.fees + event.taxes
    state.fees_and_taxes += charges

    if kind in CASH_ONLY:
        if kind is TransactionType.DEPOSIT:
            state.deposits += event.gross_amount
        else:
            state.withdrawals += event.gross_amount
    else:
        _require(
            event.instrument_id is not None, "INSTRUMENT_REQUIRED", "Instrument required", event
        )
        assert event.instrument_id is not None
        position = state.positions.get(event.instrument_id)
        if position is None:
            _require(
                kind is TransactionType.BUY,
                "NO_POSITION",
                f"No position in this instrument on {event.trade_date} to apply a {kind.value}",
                event,
            )
            position = state.positions[event.instrument_id] = Position(event.instrument_id)
        position.fees_and_taxes += charges
        position.last_transaction_date = event.trade_date
        quantity = event.quantity or ZERO

        if kind is TransactionType.BUY:
            position.quantity += quantity
            position.total_cost += event.gross_amount + charges
        elif kind is TransactionType.SELL:
            _require(
                quantity <= position.quantity,
                "INSUFFICIENT_HOLDINGS",
                f"Cannot sell {quantity} on {event.trade_date}: only {position.quantity} held then",
                event,
            )
            cost_removed = position.total_cost * quantity / position.quantity
            position.realized_pnl += event.gross_amount - charges - cost_removed
            position.quantity -= quantity
            position.total_cost = position.total_cost - cost_removed if position.quantity else ZERO
        elif kind is TransactionType.SPLIT_ADJUSTMENT:
            _require(
                position.is_open,
                "NO_POSITION",
                f"No shares held on {event.trade_date} to split",
                event,
            )
            assert event.split_ratio is not None
            position.quantity *= event.split_ratio
        elif kind is TransactionType.DIVIDEND:
            position.dividends += event.gross_amount - charges

    state.cash += net_cash_effect(kind, event.gross_amount, event.fees, event.taxes)
    _require(
        state.cash >= 0,
        "INSUFFICIENT_CASH",
        f"Cash would go negative on {event.trade_date} (short by {-state.cash:,.2f})",
        event,
    )
    state.events_applied += 1


def replay(events: Iterable[LedgerEvent], *, as_of: date | None = None) -> LedgerState:
    """Rebuild state from scratch. Raises LedgerViolationError at the first impossible event."""
    state = LedgerState()
    for event in _ordered(events):
        if as_of is not None and event.trade_date > as_of:
            break
        apply_event(state, event)
    return state


# --- valuation of open positions ---------------------------------------------------------


@dataclass(frozen=True)
class MarkPrice:
    price: Decimal
    price_date: date
    source: str


@dataclass(frozen=True)
class PositionValue:
    market_value: Decimal | None
    unrealized_pnl: Decimal | None
    unrealized_pct: Decimal | None


def value_position(position: Position, mark: MarkPrice | None) -> PositionValue:
    """Mark-to-market. Without a price we return None, never a guessed value."""
    if mark is None or not position.is_open:
        return PositionValue(None if position.is_open else ZERO, None, None)
    market_value = position.quantity * mark.price
    unrealized = market_value - position.total_cost
    pct = unrealized / position.total_cost if position.total_cost else None
    return PositionValue(market_value, unrealized, pct)


def value_positions(
    positions: Mapping[int, Position], marks: Mapping[int, MarkPrice]
) -> dict[int, PositionValue]:
    return {iid: value_position(p, marks.get(iid)) for iid, p in positions.items()}
