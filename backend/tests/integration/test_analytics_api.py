"""Analytics API on deterministic datasets: stored prices → ledger → valuation → metrics.

The expected numbers are recomputed here from the *stored* (4-decimal) prices with plain
Python, independently of the pandas engine, and must agree within 1e-9.
"""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PortfolioSnapshot
from app.services.reference_data import seed_reference_data
from tests.auth_helpers import signup
from tests.portfolio_helpers import Book, add_close

D = Decimal
TOL = 1e-9
RIL, TCS, NIFTY = "RELIANCE.NS", "TCS.NS", "^NSEI"
RF = 0.065
RF_D = (1 + RF) ** (1 / 252) - 1


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    day = start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def q4(value: float) -> D:
    return D(str(round(value, 4)))


def returns_of(levels: list[D]) -> list[float]:
    return [float(b / a - 1) for a, b in pairwise(levels)]


class Market:
    """A deterministic market: NIFTY moves randomly, RELIANCE = 1.5 x NIFTY + 0.05%/day,
    TCS = 0.6 x NIFTY + its own noise. Prices are rounded to 4 decimals, as stored."""

    def __init__(self, session: Session, days: list[date]) -> None:
        rng = np.random.default_rng(42)
        rb = rng.normal(0.0004, 0.01, len(days) - 1)
        noise = rng.normal(0, 0.008, len(days) - 1)
        self.days = days
        self.nifty, self.ril, self.tcs = [D(20000)], [D(1000)], [D(3500)]
        for b, e in zip(rb, noise, strict=True):
            self.nifty.append(q4(float(self.nifty[-1]) * (1 + b)))
            self.ril.append(q4(float(self.ril[-1]) * (1 + 0.0005 + 1.5 * b)))
            self.tcs.append(q4(float(self.tcs[-1]) * (1 + 0.6 * b + e)))
        for symbol, levels in ((NIFTY, self.nifty), (RIL, self.ril), (TCS, self.tcs)):
            for day, level in zip(days, levels, strict=True):
                add_close(session, symbol, day, str(level))


@pytest.fixture
def seeded(db_session: Session) -> Session:
    seed_reference_data(db_session)
    return db_session


@pytest.fixture
def asha(client: TestClient, seeded: Session) -> dict[str, str]:
    return signup(client, "asha@example.com")


@pytest.fixture
def market(seeded: Session) -> Market:
    return Market(seeded, weekdays(date(2024, 1, 1), 40))


def performance(book: Book, **params: Any) -> dict[str, Any]:
    response = book.get("/analytics/performance", **params)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def metric(report: dict[str, Any], key: str) -> Any:
    return next(m for m in report["metrics"] if m["key"] == key)


def fully_invested(client: TestClient, headers: dict[str, str], market: Market) -> Book:
    """Deposit exactly the cost of 100 RELIANCE at the first close and buy them."""
    book = Book(client, headers)
    cost = 100 * market.ril[0]
    book.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=cost)
    book.ok(
        txn_type="BUY", trade_date=market.days[0], symbol=RIL, quantity=100, price=market.ril[0]
    )
    return book


def test_metrics_match_hand_calculations(
    client: TestClient, asha: dict[str, str], market: Market
) -> None:
    book = fully_invested(client, asha, market)
    report = performance(book)

    # Fully invested in one stock: the portfolio's daily returns are the stock's.
    r = returns_of(market.ril)
    b = returns_of(market.nifty)
    assert report["observations"] == len(r) + 1  # + the first day (0% at the close)
    daily = [p["daily_return"] for p in report["series"]]
    assert daily[0] == pytest.approx(0.0, abs=TOL)
    assert daily[1:] == pytest.approx(r, abs=TOL)

    growth = float(market.ril[-1] / market.ril[0])
    assert metric(report, "twr")["value"] == pytest.approx(growth - 1, abs=TOL)
    rr = [0.0, *r]  # the series the engine sees
    assert metric(report, "volatility")["value"] == pytest.approx(
        statistics.stdev(rr) * math.sqrt(252), abs=TOL
    )
    excess = [x - RF_D for x in rr]
    assert metric(report, "sharpe")["value"] == pytest.approx(
        statistics.mean(excess) / statistics.stdev(excess) * math.sqrt(252), abs=TOL
    )
    # Beta on the days both have a return (the benchmark has none on day 0).
    cov = statistics.covariance(r, b)
    beta = cov / statistics.variance(b)
    assert metric(report, "beta")["value"] == pytest.approx(beta, abs=TOL)
    assert beta == pytest.approx(1.5, abs=0.01)  # rounding to 4 decimals moves it only a hair
    jensen = ((statistics.mean(r) - RF_D) - beta * (statistics.mean(b) - RF_D)) * 252
    assert metric(report, "jensens_alpha")["value"] == pytest.approx(jensen, abs=TOL)
    assert metric(report, "benchmark_return")["value"] == pytest.approx(
        float(market.nifty[-1] / market.nifty[0]) - 1, abs=TOL
    )

    # Maximum drawdown from the price path itself.
    peak, worst = market.ril[0], 0.0
    for level in market.ril:
        peak = max(peak, level)
        worst = min(worst, float(level / peak - 1))
    assert metric(report, "max_drawdown")["value"] == pytest.approx(worst, abs=TOL)

    # One deposit and no withdrawals: money-weighted (period) return = growth - 1.
    mwrr = metric(report, "mwrr")
    assert mwrr["annualised"] is False
    assert mwrr["value"] == pytest.approx(growth - 1, abs=TOL)

    # Money.
    assert D(report["start_value"]) == 0
    assert D(report["net_external_flows"]) == 100 * market.ril[0]
    assert D(report["end_value"]) == 100 * market.ril[-1]
    assert D(report["investment_gain"]) == 100 * (market.ril[-1] - market.ril[0])


def test_under_a_year_cagr_and_short_series_are_unavailable_with_reasons(
    client: TestClient, asha: dict[str, str], market: Market
) -> None:
    book = fully_invested(client, asha, market)
    report = performance(book, end=market.days[5].isoformat())
    cagr = metric(report, "cagr")
    assert cagr["value"] is None
    assert "at least one year" in cagr["unavailable_reason"]
    vol = metric(report, "volatility")
    assert vol["value"] is None
    assert vol["unavailable_reason"] == "Volatility needs 20 observations, but only 6 available"
    assert metric(report, "twr")["value"] is not None  # a total return is always meaningful


def test_twr_ignores_deposits_but_mwrr_does_not(
    client: TestClient, asha: dict[str, str], market: Market
) -> None:
    plain = fully_invested(client, asha, market)
    topped_up = fully_invested(client, signup(client, "ravi@example.com"), market)
    mid = 20
    extra = 50 * market.ril[mid]  # deposited and invested at the close of day 20
    topped_up.ok(txn_type="DEPOSIT", trade_date=market.days[mid], amount=extra)
    topped_up.ok(
        txn_type="BUY", trade_date=market.days[mid], symbol=RIL, quantity=50, price=market.ril[mid]
    )

    a, b = performance(plain), performance(topped_up)
    assert metric(b, "twr")["value"] == pytest.approx(metric(a, "twr")["value"], abs=TOL)
    assert metric(b, "volatility")["value"] == pytest.approx(
        metric(a, "volatility")["value"], abs=TOL
    )
    # The investor's money-weighted result differs (the top-up saw only the second half).
    assert metric(b, "mwrr")["value"] != pytest.approx(metric(a, "mwrr")["value"], abs=1e-6)
    # And MWRR is the rate that makes NPV zero, on the actual flows.
    flows = [(market.days[0], -float(100 * market.ril[0])), (market.days[mid], -float(extra))]
    flows.append((market.days[-1], float(D(b["end_value"]))))
    days_total = (market.days[-1] - market.days[0]).days
    rate = (1 + metric(b, "mwrr")["value"]) ** (365 / days_total) - 1  # de-annualise back
    npv = sum(cf / (1 + rate) ** ((d - market.days[0]).days / 365) for d, cf in flows)
    assert abs(npv) < 1e-6


def test_contributions_explain_the_return(
    client: TestClient, asha: dict[str, str], market: Market
) -> None:
    book = Book(client, asha)
    book.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=500000)
    book.ok(
        txn_type="BUY", trade_date=market.days[0], symbol=RIL, quantity=100, price=market.ril[0]
    )
    book.ok(
        txn_type="BUY",
        trade_date=market.days[0],
        symbol=TCS,
        quantity=50,
        price=market.tcs[0],
        fees=20,
    )
    report = performance(book)
    contributions = {c["symbol"]: c for c in report["contributions"]}
    pnl = sum(D(c["pnl"]) for c in report["contributions"])
    assert pnl == D(report["investment_gain"])  # every rupee of gain is attributed
    assert D(contributions[RIL]["pnl"]) == 100 * (market.ril[-1] - market.ril[0])
    assert D(contributions[TCS]["pnl"]) == 50 * (market.tcs[-1] - market.tcs[0]) - 20
    summed = sum(c["contribution"] for c in report["contributions"])
    assert summed + report["contribution_residual"] == pytest.approx(
        metric(report, "twr")["value"], abs=TOL
    )

    allocation = report["allocation"]
    weights = {s["label"]: s["weight"] for s in allocation["by_holding"]}
    total = float(D(report["end_value"]))
    assert weights[RIL] == pytest.approx(float(100 * market.ril[-1]) / total, abs=TOL)
    assert sum(s["weight"] for s in allocation["by_sector"]) == pytest.approx(1.0, abs=TOL)
    assert "Cash" in weights


def test_monthly_returns_compound_daily_returns(
    client: TestClient, asha: dict[str, str], market: Market
) -> None:
    book = fully_invested(client, asha, market)
    report = performance(book)
    january = next(m for m in report["monthly_returns"] if m["period"] == "2024-01")
    last_jan = max(i for i, d in enumerate(market.days) if d.month == 1)
    assert january["portfolio"] == pytest.approx(
        float(market.ril[last_jan] / market.ril[0]) - 1, abs=TOL
    )
    assert january["partial"] is True
    assert report["annual_returns"][0]["period"] == "2024"


def test_cagr_over_more_than_a_year(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    market = Market(seeded, weekdays(date(2023, 1, 2), 290))
    book = fully_invested(client, asha, market)
    report = performance(book)
    growth = float(market.ril[-1] / market.ril[0])
    days = (market.days[-1] - market.days[0]).days
    assert days >= 365
    assert metric(report, "cagr")["value"] == pytest.approx(growth ** (365.25 / days) - 1, abs=TOL)
    mwrr = metric(report, "mwrr")
    assert mwrr["annualised"] is True
    assert mwrr["value"] == pytest.approx(growth ** (365 / days) - 1, abs=1e-9)
    assert metric(report, "calmar")["value"] is not None
    rolling = [p["rolling_volatility"] for p in report["series"]]
    assert all(v is None for v in rolling[:62]) and rolling[62] is not None


def test_missing_prices_and_errors(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    book = Book(client, asha)
    response = book.get("/analytics/performance")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "NO_TRANSACTIONS"

    book.ok(txn_type="DEPOSIT", trade_date=date(2024, 1, 1), amount=1000)
    response = book.get("/analytics/performance")
    assert response.json()["error"]["code"] == "NO_PRICE_HISTORY"

    response = book.get("/analytics/performance", start="2024-02-01", end="2024-01-01")
    assert response.json()["error"]["code"] == "INVALID_WINDOW"

    response = book.get("/analytics/correlation")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "TOO_FEW_HOLDINGS"


def test_correlation_matrix(client: TestClient, asha: dict[str, str], market: Market) -> None:
    book = Book(client, asha)
    book.ok(txn_type="DEPOSIT", trade_date=market.days[0], amount=500000)
    book.ok(txn_type="BUY", trade_date=market.days[0], symbol=RIL, quantity=10, price=market.ril[0])
    book.ok(txn_type="BUY", trade_date=market.days[0], symbol=TCS, quantity=10, price=market.tcs[0])
    response = book.get("/analytics/correlation", lookback_days=3650)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["symbols"] == [RIL, TCS]
    r1, r2 = returns_of(market.ril), returns_of(market.tcs)
    assert report["correlation"][0][1] == pytest.approx(statistics.correlation(r1, r2), abs=TOL)
    assert report["correlation"][0][0] == pytest.approx(1.0, abs=TOL)
    assert report["covariance"][0][1] == pytest.approx(statistics.covariance(r1, r2) * 252, abs=TOL)
    assert report["volatility"][1] == pytest.approx(statistics.stdev(r2) * math.sqrt(252), abs=TOL)


def test_snapshots_are_stored(
    client: TestClient, asha: dict[str, str], market: Market, seeded: Session
) -> None:
    book = fully_invested(client, asha, market)
    response = client.post(f"{book.base}/analytics/snapshots", headers=book.headers)
    assert response.status_code == 200, response.text
    assert response.json()["snapshots"] == len(market.days)
    rows = seeded.scalars(select(PortfolioSnapshot).order_by(PortfolioSnapshot.snapshot_date)).all()
    assert len(rows) == len(market.days)
    assert rows[-1].total_value == 100 * market.ril[-1]
    assert rows[0].net_external_flow == 100 * market.ril[0]
    assert all(r.is_complete for r in rows)
    # Rebuilding replaces rather than duplicates.
    client.post(f"{book.base}/analytics/snapshots", headers=book.headers)
    assert len(seeded.scalars(select(PortfolioSnapshot)).all()) == len(market.days)


def test_other_users_get_404(client: TestClient, asha: dict[str, str], market: Market) -> None:
    book = fully_invested(client, asha, market)
    intruder = signup(client, "eve@example.com")
    for method, path in (
        ("get", "/analytics/performance"),
        ("get", "/analytics/correlation"),
        ("post", "/analytics/snapshots"),
    ):
        response = getattr(client, method)(f"{book.base}{path}", headers=intruder)
        assert response.status_code == 404, path
    assert client.get(f"{book.base}/analytics/performance").status_code == 401


def test_benchmark_starts_the_day_after_inception(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    """Money enters during day one, so the benchmark's day-one move (from the previous
    close) must not be compared with it."""
    days = weekdays(date(2024, 1, 1), 4)
    for day, level in zip(days, ["20000", "20400", "20604", "20398"], strict=True):
        add_close(seeded, NIFTY, day, level)
    add_close(seeded, NIFTY, date(2023, 12, 29), "10000")  # a huge "day-one" move
    for day in days:
        add_close(seeded, RIL, day, "1000")
    book = Book(client, asha)
    book.ok(txn_type="DEPOSIT", trade_date=days[0], amount=1000)
    report = performance(book)
    assert metric(report, "benchmark_return")["value"] == pytest.approx(20398 / 20000 - 1, abs=TOL)
    # The benchmark line is anchored at 0% on day one, like the portfolio's.
    assert report["series"][0]["benchmark_cumulative_return"] == 0.0
    assert report["series"][1]["benchmark_cumulative_return"] == pytest.approx(0.02, abs=TOL)


def test_synthetic_prices_are_flagged(
    client: TestClient, asha: dict[str, str], seeded: Session
) -> None:
    days = weekdays(date(2024, 1, 1), 5)
    for i, day in enumerate(days):
        add_close(seeded, RIL, day, str(1000 + i), source="demo")
        add_close(seeded, NIFTY, day, str(20000 + i), source="demo")
    book = Book(client, asha)
    book.ok(txn_type="DEPOSIT", trade_date=days[0], amount=10000)
    book.ok(txn_type="BUY", trade_date=days[0], symbol=RIL, quantity=5, price=1000)
    report = performance(book, price_source="demo")
    assert report["prices_synthetic"] is True
    assert any("SYNTHETIC" in w for w in report["warnings"])


def test_nightly_snapshot_job_builds_every_active_portfolio(
    client: TestClient, asha: dict[str, str], market: Market, seeded: Session
) -> None:
    from app.tasks.portfolio_tasks import run_snapshot_all

    fully_invested(client, asha, market)
    Book(client, asha, name="Empty")  # nothing to value: skipped, not a failure
    result = run_snapshot_all(seeded, "yfinance")
    assert result == {"source": "yfinance", "built": 1, "skipped": 1}
    assert len(seeded.scalars(select(PortfolioSnapshot)).all()) == len(market.days)
