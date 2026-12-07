"""Ledger replay against hand-computed numbers.

The worked example (see docs/learning/03-portfolio-ledger.md for the same numbers on paper):

| # | date       | event                                      | cash   | qty | total cost  |
|---|------------|--------------------------------------------|--------|-----|-------------|
| 1 | 2024-01-01 | deposit 1,00,000                           | 100000 |     |             |
| 2 | 2024-01-02 | buy 10 @ 2500, fees 20 -> cost 25020       |  74980 | 10  | 25020       |
| 3 | 2024-01-03 | buy 10 @ 2600, fees 20 -> cost 26020       |  48960 | 20  | 51040 (2552)|
| 4 | 2024-02-01 | sell 5 @ 2800, fees 15, taxes 14           |  62931 | 15  | 38280 (2552)|
|   |            | proceeds 13971 - cost 12760 = +1211        |        |     |             |
| 5 | 2024-03-01 | dividend 150, TDS 15 -> net 135            |  63066 |     |             |
| 6 | 2024-04-01 | split 1:2 (ratio 2)                        |        | 30  | 38280 (1276)|
| 7 | 2024-05-01 | withdraw 10,000                            |  53066 |     |             |
(average cost in brackets)
Mark at 1300: market value 39000, unrealized 720.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.engines.portfolio.ledger import (
    LedgerEvent,
    LedgerViolationError,
    MarkPrice,
    cash_entries,
    net_cash_effect,
    replay,
    value_position,
)
from app.models.enums import CashEntryType
from app.models.enums import TransactionType as T

D = Decimal

RIL = 1
_seq = iter(range(1, 10_000))


def ev(kind: T, day: date, **kw: object) -> LedgerEvent:
    return LedgerEvent(id=uuid.uuid4(), sequence=next(_seq), trade_date=day, txn_type=kind, **kw)  # type: ignore[arg-type]


def buy(day: date, qty: str, price: str, fees: str = "0", taxes: str = "0") -> LedgerEvent:
    q, p = D(qty), D(price)
    return ev(
        T.BUY,
        day,
        instrument_id=RIL,
        quantity=q,
        price=p,
        gross_amount=q * p,
        fees=D(fees),
        taxes=D(taxes),
    )


def sell(day: date, qty: str, price: str, fees: str = "0", taxes: str = "0") -> LedgerEvent:
    q, p = D(qty), D(price)
    return ev(
        T.SELL,
        day,
        instrument_id=RIL,
        quantity=q,
        price=p,
        gross_amount=q * p,
        fees=D(fees),
        taxes=D(taxes),
    )


def deposit(day: date, amount: str) -> LedgerEvent:
    return ev(T.DEPOSIT, day, gross_amount=D(amount))


WORKED = [
    deposit(date(2024, 1, 1), "100000"),
    buy(date(2024, 1, 2), "10", "2500", fees="20"),
    buy(date(2024, 1, 3), "10", "2600", fees="20"),
    sell(date(2024, 2, 1), "5", "2800", fees="15", taxes="14"),
    ev(T.DIVIDEND, date(2024, 3, 1), instrument_id=RIL, gross_amount=D("150"), taxes=D("15")),
    ev(T.SPLIT_ADJUSTMENT, date(2024, 4, 1), instrument_id=RIL, split_ratio=D("2")),
    ev(T.WITHDRAWAL, date(2024, 5, 1), gross_amount=D("10000")),
]


def test_worked_example_matches_hand_calculation() -> None:
    state = replay(WORKED)
    pos = state.positions[RIL]
    assert state.cash == D("53066")
    assert pos.quantity == D("30")
    assert pos.total_cost == D("38280")
    assert pos.average_cost == D("1276")
    assert pos.realized_pnl == D("1211")
    assert pos.dividends == D("135")
    assert state.deposits == D("100000") and state.withdrawals == D("10000")
    assert state.fees_and_taxes == D("20") + D("20") + D("29") + D("15")


def test_unrealized_pnl_at_mark() -> None:
    pos = replay(WORKED).positions[RIL]
    value = value_position(pos, MarkPrice(D("1300"), date(2024, 5, 2), "yfinance"))
    assert value.market_value == D("39000")
    assert value.unrealized_pnl == D("720")
    assert value.unrealized_pct == D("720") / D("38280")


def test_no_price_means_no_value_not_a_guess() -> None:
    pos = replay(WORKED).positions[RIL]
    value = value_position(pos, None)
    assert value.market_value is None and value.unrealized_pnl is None


def test_cash_equals_sum_of_itemised_entries() -> None:
    total = sum(
        (
            amount
            for e in WORKED
            for _, amount in cash_entries(e.txn_type, e.gross_amount, e.fees, e.taxes)
        ),
        D(0),
    )
    assert total == replay(WORKED).cash


def test_itemised_entries_match_net_effect_and_skip_zero() -> None:
    entries = cash_entries(T.SELL, D("14000"), D("15"), D("14"))
    assert entries == [
        (CashEntryType.TRADE_PRINCIPAL, D("14000")),
        (CashEntryType.FEE, D("-15")),
        (CashEntryType.TAX, D("-14")),
    ]
    assert sum(a for _, a in entries) == net_cash_effect(T.SELL, D("14000"), D("15"), D("14"))
    assert cash_entries(T.DEPOSIT, D("500")) == [(CashEntryType.DEPOSIT, D("500"))]
    assert cash_entries(T.SPLIT_ADJUSTMENT, D(0)) == []


def test_selling_everything_zeroes_cost_and_keeps_realized() -> None:
    state = replay(
        [
            deposit(date(2024, 1, 1), "10000"),
            buy(date(2024, 1, 2), "3", "1000"),
            sell(date(2024, 1, 3), "3", "1100"),
        ]
    )
    pos = state.positions[RIL]
    assert pos.quantity == 0 and pos.total_cost == 0 and not pos.is_open
    assert pos.realized_pnl == D("300")
    assert state.cost_of_open_positions == 0


def test_average_cost_does_not_drift_over_many_partial_sells() -> None:
    # 1/3 cannot be written exactly in decimal; proportional cost removal must still end at 0.
    events = [deposit(date(2024, 1, 1), "10000"), buy(date(2024, 1, 2), "3", "1000", fees="1")]
    events += [sell(date(2024, 1, 3), "1", "1000") for _ in range(3)]
    pos = replay(events).positions[RIL]
    assert pos.quantity == 0 and pos.total_cost == 0
    assert pos.realized_pnl == D("-1")  # exactly the fee, no rounding residue


def test_buy_without_cash_is_rejected() -> None:
    with pytest.raises(LedgerViolationError) as err:
        replay([deposit(date(2024, 1, 1), "1000"), buy(date(2024, 1, 2), "1", "999", fees="2")])
    assert err.value.code == "INSUFFICIENT_CASH"


def test_overselling_is_rejected() -> None:
    with pytest.raises(LedgerViolationError) as err:
        replay(
            [
                deposit(date(2024, 1, 1), "5000"),
                buy(date(2024, 1, 2), "2", "100"),
                sell(date(2024, 1, 3), "3", "100"),
            ]
        )
    assert err.value.code == "INSUFFICIENT_HOLDINGS"


def test_backdated_sell_before_the_buy_is_rejected() -> None:
    # Entered after the buy, but dated before it: at that date nothing was held.
    events = [
        deposit(date(2024, 1, 1), "5000"),
        buy(date(2024, 1, 10), "2", "100"),
        sell(date(2024, 1, 5), "1", "100"),
    ]
    with pytest.raises(LedgerViolationError) as err:
        replay(events)
    assert err.value.code == "NO_POSITION"


def test_same_day_events_apply_in_entry_order() -> None:
    day = date(2024, 1, 2)
    funded = [deposit(day, "1000"), buy(day, "1", "1000")]
    assert replay(funded).cash == 0
    unfunded = [buy(day, "1", "1000"), deposit(day, "1000")]  # sequence says buy came first
    with pytest.raises(LedgerViolationError):
        replay(unfunded)


def test_split_and_dividend_need_a_position() -> None:
    with pytest.raises(LedgerViolationError) as err:
        replay([ev(T.SPLIT_ADJUSTMENT, date(2024, 1, 1), instrument_id=RIL, split_ratio=D("2"))])
    assert err.value.code == "NO_POSITION"
    with pytest.raises(LedgerViolationError):
        replay([ev(T.DIVIDEND, date(2024, 1, 1), instrument_id=RIL, gross_amount=D("10"))])


def test_as_of_replays_history() -> None:
    state = replay(WORKED, as_of=date(2024, 1, 31))
    assert state.positions[RIL].quantity == 20 and state.cash == D("48960")
