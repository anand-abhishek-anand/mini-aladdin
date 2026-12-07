"""Daily valuation and time-weighted returns, checked by hand."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest

from app.engines.portfolio.ledger import LedgerEvent
from app.engines.portfolio.valuation import CASH_BUCKET, PriceBook, value_daily
from app.models.enums import TransactionType as T

D = Decimal
STOCK, OTHER = 1, 2
DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(6)]  # calendar entries d0..d5
_seq = iter(range(1, 10_000))


def ev(day: int, kind: T, **kw: object) -> LedgerEvent:
    fields: dict[str, object] = {"gross_amount": D(0), **kw}
    if kind in (T.BUY, T.SELL):
        fields["gross_amount"] = D(str(kw["quantity"])) * D(str(kw["price"]))
        fields["quantity"] = D(str(kw["quantity"]))
        fields["price"] = D(str(kw["price"]))
    return LedgerEvent(
        id=uuid.uuid4(),
        sequence=next(_seq),
        trade_date=DAYS[day],
        txn_type=kind,
        **fields,  # type: ignore[arg-type]
    )


def deposit(day: int, amount: str) -> LedgerEvent:
    return ev(day, T.DEPOSIT, gross_amount=D(amount))


def book(prices: Mapping[int, Sequence[str | None]]) -> PriceBook:
    return PriceBook(
        {
            iid: [(DAYS[i], D(p)) for i, p in enumerate(values) if p is not None]
            for iid, values in prices.items()
        }
    )


STOCK_PRICES = {STOCK: ["100", "110", "99", "108.9"]}


def returns(days: list) -> list[float | None]:  # type: ignore[type-arg]
    return [d.daily_return for d in days]


def test_values_cash_and_holdings_each_day() -> None:
    events = [deposit(0, "1000"), ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=100)]
    days = value_daily(events, DAYS[:4], book(STOCK_PRICES))
    assert [d.total_value for d in days] == [D(1000), D(1100), D(990), D("1089.0")]
    assert days[2].cash == 0 and days[2].market_value == D(990)
    assert days[0].external_flow == D(1000) and days[1].external_flow == 0


def test_twr_ignores_deposits_and_withdrawals() -> None:
    """The stock goes 100 -> 110 -> 99 -> 108.9. Adding money (invested at the close) or
    taking it out must not change the time-weighted returns."""
    base = [deposit(0, "1000"), ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=100)]
    plain = value_daily(base, DAYS[:4], book(STOCK_PRICES))

    with_flows = [
        *base,
        deposit(2, "990"),  # +10 shares bought at the day-2 close
        ev(2, T.BUY, instrument_id=STOCK, quantity=10, price=99),
        ev(3, T.SELL, instrument_id=STOCK, quantity=5, price="108.9"),
        ev(3, T.WITHDRAWAL, gross_amount=D("544.5")),
    ]
    flowed = value_daily(with_flows, DAYS[:4], book(STOCK_PRICES))

    assert returns(plain) == pytest.approx([0.0, 0.1, -0.1, 0.1], abs=1e-12)
    assert returns(flowed) == pytest.approx(returns(plain), abs=1e-12)
    # Same TWR, but very different money: the investor's (money-weighted) result differs.
    assert flowed[-1].total_value != plain[-1].total_value


def test_first_day_return_includes_charges_and_the_gap_to_the_close() -> None:
    # Bought 10 at 98 with ₹20 fees; the close is 100. Gain to the close (+20) pays the fees.
    events = [
        deposit(0, "1000"),
        ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=98, fees=D(20)),
    ]
    days = value_daily(events, DAYS[:1], book(STOCK_PRICES))
    # cash 1000 - 980 - 20 = 0; holdings 10 x 100 = 1000 → V = 1000 on 1000 deposited.
    assert days[0].daily_return == pytest.approx(0.0)
    events = [
        deposit(0, "1100"),
        ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=98, fees=D(50)),
    ]
    days = value_daily(events, DAYS[:1], book(STOCK_PRICES))
    # cash 1100 - 980 - 50 = 70; holdings 1000 → V = 1070 on 1100 deposited.
    assert days[0].daily_return == pytest.approx(1070 / 1100 - 1)


def test_a_deposit_bigger_than_the_portfolio_counts_from_the_start_of_the_day() -> None:
    events = [
        deposit(0, "1000"),
        deposit(1, "100000"),
        ev(1, T.BUY, instrument_id=STOCK, quantity=1000, price=100),  # close is 110
    ]
    days = value_daily(events, DAYS[:2], book(STOCK_PRICES))
    # V_1 = 1000 + 1000 x 110 = 111,000. Start-of-day base: 1000 + 100,000.
    assert days[1].daily_return == pytest.approx(111_000 / 101_000 - 1)
    # (End-of-day would have said (111,000 - 100,000) / 1000 - 1 = +1,000%.)


def test_dividends_and_charges_are_returns_not_flows() -> None:
    events = [
        deposit(0, "1000"),
        ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=100),
        ev(1, T.DIVIDEND, instrument_id=STOCK, gross_amount=D(50), taxes=D(5)),
    ]
    days = value_daily(events, DAYS[:2], book({STOCK: ["100", "100"]}))
    assert days[1].external_flow == 0
    assert days[1].daily_return == pytest.approx(0.045)  # 45 net dividend on 1000


def test_missing_price_is_unknown_and_the_return_spans_the_gap() -> None:
    events = [deposit(0, "1000"), ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=100)]
    prices = book({STOCK: ["100", None, None, "121"]})
    days = value_daily(events, DAYS[:4], prices, max_stale_days=1)
    assert days[1].total_value == D(1000) and days[1].stale == [STOCK]  # carried 1 day
    assert days[2].total_value is None and days[2].missing == [STOCK]  # too old: unknown
    assert days[2].daily_return is None
    # Day 3 is measured from the last valued day (day 1, ₹1000): +21%, not lost.
    assert days[3].daily_return == pytest.approx(0.21)


def test_no_price_yet_is_never_guessed() -> None:
    events = [deposit(0, "1000"), ev(0, T.BUY, instrument_id=OTHER, quantity=1, price=500)]
    days = value_daily(events, DAYS[:2], book(STOCK_PRICES))
    assert all(d.total_value is None for d in days)
    assert all(d.daily_return is None for d in days)


def test_split_adjusted_history_is_marked_in_post_split_units() -> None:
    # Real prices 200, 220, then a 1:2 split → 110. Yahoo-style history divides the past by 2.
    adjusted = book({STOCK: ["100", "110", "110"]})
    events = [
        deposit(0, "2000"),
        ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=200),
        ev(2, T.SPLIT_ADJUSTMENT, instrument_id=STOCK, split_ratio=D(2)),
    ]
    days = value_daily(events, DAYS[:3], adjusted)
    assert [d.total_value for d in days] == [D(2000), D(2200), D(2200)]
    assert days[0].positions[STOCK].quantity == D(10)  # shares really held on day 0
    assert returns(days) == pytest.approx([0.0, 0.1, 0.0])


def test_instrument_pnl_sums_to_the_days_gain() -> None:
    events = [
        deposit(0, "5000"),
        ev(0, T.BUY, instrument_id=STOCK, quantity=10, price=100, fees=D(7)),
        ev(0, T.BUY, instrument_id=OTHER, quantity=4, price=500),
        ev(1, T.SELL, instrument_id=OTHER, quantity=2, price=520, taxes=D(3)),
        deposit(2, "100"),
    ]
    prices = book({STOCK: ["100", "110", "99"], OTHER: ["505", "515", "530"]})
    days = value_daily(events, DAYS[:3], prices)
    for previous, day in pairwise(days):
        assert day.total_value is not None and previous.total_value is not None
        gain = day.total_value - previous.total_value - day.external_flow
        assert sum(day.pnl.values()) == gain
        assert day.daily_return == pytest.approx(float(gain / previous.total_value))
    # Day 0: fees are a loss on STOCK, OTHER gained 4 x 5 = 20.
    assert days[0].pnl[STOCK] == D(-7)
    assert days[0].pnl[OTHER] == D(20)
    assert CASH_BUCKET not in days[0].pnl
