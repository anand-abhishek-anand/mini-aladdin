"""Daily valuation: replay the ledger one trading day at a time and mark positions to market.

Pure: ledger events and stored closes in, one `DayValuation` per calendar date out.

**Time-weighted return (TWR).** Deposits and withdrawals are the *investor's* decisions, not the
portfolio's performance, so each day's return removes them. Valuations happen at the close, and
a deposit is typically invested at (or near) that close, so the default assumes an external
flow arrives at the **end** of its day:

    r_t = (V_t - F_t) / V_{t-1} - 1        (end-of-day flow)

where `V` is total value (cash + holdings) and `F_t` the net deposit on day t. Example: holding
₹1,100 of a stock that falls 10%, plus a ₹1,000 deposit invested at the close: V_t = 990 + 1,000,
so r_t = (1,990 - 1,000) / 1,100 - 1 = -10%, exactly the stock's move, whatever the deposit size.
Chaining `prod(1 + r_t)` therefore measures the investments, not the investor's timing.

Two cases cannot use that denominator, so the flow is treated as arriving at the **start** of
the day instead, `r_t = V_t / (V_{t-1} + F_t) - 1`:
* the first day (or after everything was withdrawn): `V_{t-1} = 0`;
* a deposit larger than the existing capital: with ₹1,000 already invested, a ₹5,00,000 deposit
  bought 2% below the close would otherwise turn ₹10,000 of gain into a "+1,000% day".

Dividends and charges are *not* external flows: they are income and costs of the portfolio.

**Missing prices.** A position without a close on a day uses the last close up to
`max_stale_days` calendar entries old (holidays, a provider gap) and is reported as stale. Older
than that, or no price yet, the day's value is unknown (`total_value = None`) and never guessed.
Returns are then measured across the gap from the last fully valued day, with the flows in
between, so the gap's return is not silently lost.

**Splits.** Stored closes from Yahoo are split-adjusted backwards in time (the whole history is
divided by the split ratio). The ledger, however, holds the shares you really had on each date.
To mark old dates consistently we express quantities in post-split units: on a date before a
recorded 1:2 split, 10 shares are valued as 20 x the adjusted close (= 10 x the real close).
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.engines.portfolio.ledger import (
    ZERO,
    LedgerEvent,
    LedgerState,
    apply_event,
    net_cash_effect,
)
from app.models.enums import TransactionType

CASH_BUCKET = 0  # instrument id 0 = charges on deposits/withdrawals (instrument ids start at 1)


@dataclass(frozen=True)
class PositionMark:
    quantity: Decimal  # shares actually held
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None


@dataclass
class DayValuation:
    day: date
    cash: Decimal
    market_value: Decimal | None
    total_value: Decimal | None
    external_flow: Decimal  # deposits - withdrawals booked on this day
    net_contributions: Decimal  # cumulative deposits - withdrawals
    positions: dict[int, PositionMark] = field(default_factory=dict)
    # Profit on each instrument today: change in market value + trade/dividend cash.
    # Sums (with the cash bucket) to V_t - V_{t-1} - F_t exactly.
    pnl: dict[int, Decimal] = field(default_factory=dict)
    stale: list[int] = field(default_factory=list)
    missing: list[int] = field(default_factory=list)
    # Return since the previous fully valued day (None on unvalued days or with no capital).
    daily_return: float | None = None
    # Denominator used for the return (V_{prev} + flows since); weights contributions.
    capital_base: Decimal | None = None

    @property
    def is_complete(self) -> bool:
        return self.total_value is not None


class PriceBook:
    """Closes per instrument, looked up by binary search."""

    def __init__(self, closes: Mapping[int, Sequence[tuple[date, Decimal]]]) -> None:
        self._dates = {iid: [d for d, _ in rows] for iid, rows in closes.items()}
        self._closes = {iid: [c for _, c in rows] for iid, rows in closes.items()}

    def lookup(self, instrument_id: int, day: date) -> tuple[Decimal, date] | None:
        """Latest close on or before `day`, with its date."""
        dates = self._dates.get(instrument_id)
        if not dates:
            return None
        i = bisect_right(dates, day)
        return (self._closes[instrument_id][i - 1], dates[i - 1]) if i else None


def _split_factors(events: Sequence[LedgerEvent]) -> dict[int, list[tuple[date, Decimal]]]:
    splits: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    for e in events:
        if e.txn_type is TransactionType.SPLIT_ADJUSTMENT and e.instrument_id and e.split_ratio:
            splits[e.instrument_id].append((e.trade_date, e.split_ratio))
    return splits


def _future_split_factor(splits: list[tuple[date, Decimal]], day: date) -> Decimal:
    factor = Decimal(1)
    for split_day, ratio in splits:
        if split_day > day:
            factor *= ratio
    return factor


def value_daily(
    events: Sequence[LedgerEvent],
    calendar: Sequence[date],
    prices: PriceBook,
    *,
    max_stale_days: int = 5,
) -> list[DayValuation]:
    """One valuation per date in `calendar` (sorted). Events dated between two calendar days
    (a weekend deposit) are booked on the next calendar day."""
    ordered = sorted(events, key=lambda e: (e.trade_date, e.sequence))
    splits = _split_factors(ordered)

    state = LedgerState()
    cursor = 0
    prev_mv: dict[int, Decimal | None] = {}
    last_complete_total: Decimal | None = None
    flows_since_complete = ZERO
    result: list[DayValuation] = []

    for day_index, day in enumerate(calendar):
        flow = ZERO
        trade_cash: dict[int, Decimal] = defaultdict(lambda: ZERO)
        while cursor < len(ordered) and ordered[cursor].trade_date <= day:
            event = ordered[cursor]
            apply_event(state, event)
            cursor += 1
            cash_change = net_cash_effect(
                event.txn_type, event.gross_amount, event.fees, event.taxes
            )
            if event.txn_type is TransactionType.DEPOSIT:
                flow += event.gross_amount
                trade_cash[CASH_BUCKET] += cash_change - event.gross_amount  # charges only
            elif event.txn_type is TransactionType.WITHDRAWAL:
                flow -= event.gross_amount
                trade_cash[CASH_BUCKET] += cash_change + event.gross_amount
            elif event.instrument_id is not None:
                trade_cash[event.instrument_id] += cash_change

        positions: dict[int, PositionMark] = {}
        mv_today: dict[int, Decimal | None] = {}
        stale: list[int] = []
        missing: list[int] = []
        for iid, position in state.positions.items():
            if not position.is_open:
                mv_today[iid] = ZERO
                continue
            found = prices.lookup(iid, day)
            if found is not None:
                price, price_day = found
                # Calendar days after the price date, up to today: 0 = priced today.
                age = day_index + 1 - bisect_right(calendar, price_day)
                if age > max_stale_days:
                    found = None
                elif price_day != day:
                    stale.append(iid)
            if found is None:
                missing.append(iid)
                mv_today[iid] = None
                positions[iid] = PositionMark(position.quantity, None, None, None)
                continue
            price, price_day = found
            units = position.quantity * _future_split_factor(splits.get(iid, []), day)
            mv = units * price
            mv_today[iid] = mv
            positions[iid] = PositionMark(position.quantity, price, price_day, mv)

        market_value: Decimal | None = None
        if not missing:
            market_value = sum((v for v in mv_today.values() if v is not None), ZERO)
        total = state.cash + market_value if market_value is not None else None

        pnl: dict[int, Decimal] = {}
        for iid in set(mv_today) | set(trade_cash):
            if iid == CASH_BUCKET:
                continue
            now_mv, before = mv_today.get(iid, ZERO), prev_mv.get(iid, ZERO)
            if now_mv is not None and before is not None:
                pnl[iid] = now_mv - before + trade_cash.get(iid, ZERO)
        if trade_cash.get(CASH_BUCKET):
            pnl[CASH_BUCKET] = trade_cash[CASH_BUCKET]

        flows_since_complete += flow
        valuation = DayValuation(
            day=day,
            cash=state.cash,
            market_value=market_value,
            total_value=total,
            external_flow=flow,
            net_contributions=state.net_contributions,
            positions=positions,
            pnl=pnl,
            stale=sorted(stale),
            missing=sorted(missing),
        )
        if total is not None:
            previous = last_complete_total or ZERO
            flows = flows_since_complete
            if previous > 0 and flows <= previous:
                base, gain = previous, total - flows - previous  # end-of-day flow
            else:
                base, gain = previous + flows, total - flows - previous  # start-of-day flow
            if base > 0:
                valuation.daily_return = float(gain / base)
                valuation.capital_base = base
            last_complete_total = total
            flows_since_complete = ZERO
        result.append(valuation)
        prev_mv = {k: v for k, v in mv_today.items()}

    return result


def events_after(events: Sequence[LedgerEvent], last_day: date) -> int:
    """How many transactions fall after the last valued day (not yet in the series)."""
    return sum(1 for e in events if e.trade_date > last_day)
