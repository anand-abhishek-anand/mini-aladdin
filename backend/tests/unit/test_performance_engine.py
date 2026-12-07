"""Performance statistics against hand calculations (tolerance 1e-9).

Expected values are written out with plain arithmetic (the `statistics` module, explicit
loops), independently of the pandas code under test.
"""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from app.engines.analytics import performance as perf
from app.engines.analytics.performance import InsufficientHistoryError

TOL = 1e-9
P = 252


def series(values: list[float], start: date = date(2024, 1, 1)) -> pd.Series:
    index = pd.DatetimeIndex([pd.Timestamp(start + timedelta(days=i)) for i in range(len(values))])
    return pd.Series(values, index=index, dtype=float)


def approx(value: float) -> object:
    return pytest.approx(value, abs=TOL, rel=0)


# A small, irregular return series used by several tests.
R = [0.012, -0.007, 0.004, 0.021, -0.015, 0.003, -0.002, 0.009, -0.011, 0.006]


# --- returns --------------------------------------------------------------------------------


def test_simple_log_and_cumulative_returns() -> None:
    prices = series([100.0, 110.0, 99.0, 108.9])
    simple = perf.simple_returns(prices)
    assert simple.tolist() == pytest.approx([0.1, -0.1, 0.1], abs=TOL)
    assert perf.log_returns(prices).tolist() == pytest.approx(
        [math.log(1.1), math.log(0.9), math.log(1.1)], abs=TOL
    )
    # Compounded, not summed: 1.1 x 0.9 x 1.1 - 1 = 0.089 (the sum would say +10%).
    assert perf.cumulative_returns(simple).iloc[-1] == approx(0.089)
    assert perf.total_return(series([0.1, -0.1])) == approx(-0.01)
    # Log returns add up to the log of total growth.
    assert perf.log_returns(prices).sum() == approx(math.log(108.9 / 100))


def test_monthly_and_annual_returns_compound_and_flag_partial_periods() -> None:
    r = pd.Series(
        [0.01, 0.02, -0.01, 0.03],
        index=pd.DatetimeIndex(["2024-01-30", "2024-01-31", "2024-02-01", "2025-03-03"]),
    )
    monthly = perf.period_returns(r, "M")
    assert [m.period for m in monthly] == ["2024-01", "2024-02", "2025-03"]
    assert monthly[0].value == approx(1.01 * 1.02 - 1)
    assert monthly[0].observations == 2
    assert [m.partial for m in monthly] == [True, False, True]
    annual = perf.period_returns(r, "Y")
    assert [(a.period, a.value) for a in annual] == [
        ("2024", approx(1.01 * 1.02 * 0.99 - 1)),
        ("2025", approx(0.03)),
    ]


def test_cagr_uses_calendar_time_and_refuses_under_a_year() -> None:
    r = series([0.1, 0.1])  # growth 1.21
    start, end = date(2023, 1, 1), date(2025, 1, 1)  # 731 days (2024 is a leap year)
    assert perf.cagr(r, start, end) == approx(1.21 ** (365.25 / 731) - 1)
    with pytest.raises(InsufficientHistoryError, match="at least one year"):
        perf.cagr(r, date(2024, 1, 1), date(2024, 6, 1))


# --- risk -----------------------------------------------------------------------------------


def test_volatility_is_sample_std_times_sqrt_252() -> None:
    expected = statistics.stdev(R) * math.sqrt(P)
    assert perf.annualised_volatility(series(R), min_obs=10) == approx(expected)


def test_risk_free_rate_is_converted_geometrically() -> None:
    assert perf.per_period_rate(0.065, P) == approx(1.065 ** (1 / 252) - 1)
    # Compounding the daily rate for a year gives back the annual rate.
    assert (1 + perf.per_period_rate(0.065, P)) ** P - 1 == approx(0.065)


def test_sharpe_ratio() -> None:
    rf = 0.065
    rf_d = 1.065 ** (1 / 252) - 1
    excess = [x - rf_d for x in R]
    expected = statistics.mean(excess) / statistics.stdev(excess) * math.sqrt(P)
    assert perf.sharpe_ratio(series(R), rf, P, min_obs=10) == approx(expected)


def test_sortino_ratio_and_downside_deviation_by_hand() -> None:
    r = [0.02, -0.01, 0.03, -0.02]
    # Target 0: shortfalls 0, -0.01, 0, -0.02 over all 4 days.
    dd = math.sqrt((0.01**2 + 0.02**2) / 4) * math.sqrt(P)
    assert perf.downside_deviation(series(r), 0.0, P, min_obs=4) == approx(dd)
    assert perf.sortino_ratio(series(r), 0.0, P, min_obs=4) == approx(0.005 * P / dd)


def test_drawdowns_by_hand() -> None:
    # Wealth 100 -> 120 -> 90 -> 108 -> 130 -> 117
    prices = series([100.0, 120.0, 90.0, 108.0, 130.0, 117.0])
    r = perf.simple_returns(prices)
    days = list(r.index.date)
    worst = perf.max_drawdown(r)
    assert worst.depth == approx(90 / 120 - 1)  # -25%
    assert (worst.peak, worst.trough, worst.recovered) == (days[0], days[1], days[3])
    # Second episode: 130 -> 117 = -10%, not recovered. Average of the two depths.
    episodes = perf.drawdown_episodes(r)
    assert [e.depth for e in episodes] == [approx(-0.25), approx(-0.1)]
    assert episodes[1].recovered is None
    assert perf.average_drawdown(r) == approx(-0.175)
    assert perf.calmar_ratio(0.12, worst.depth) == approx(0.12 / 0.25)


def test_a_loss_on_the_first_day_is_a_drawdown() -> None:
    r = series([-0.1, 0.05])
    assert perf.max_drawdown(r).depth == approx(-0.1)
    assert perf.max_drawdown(r).peak is None  # the starting value was the peak


def test_a_series_that_only_rises_has_no_drawdown() -> None:
    r = series([0.01, 0.02, 0.01])
    assert perf.max_drawdown(r).depth == 0.0
    assert perf.average_drawdown(r) == 0.0
    with pytest.raises(InsufficientHistoryError):
        perf.calmar_ratio(0.1, 0.0)


# --- versus a benchmark -------------------------------------------------------------------------


def test_beta_alpha_treynor_information_ratio_on_an_exact_linear_relationship() -> None:
    rng = np.random.default_rng(7)
    rb = rng.normal(0.0004, 0.01, 60).tolist()
    rp = [0.0005 + 1.5 * x for x in rb]  # exactly beta 1.5, daily intercept 0.0005
    p, b = series(rp), series(rb)
    rf = 0.065
    rf_d = 1.065 ** (1 / 252) - 1
    m = statistics.mean(rb)

    assert perf.beta(p, b) == approx(1.5)
    # (mean rp - rf) - beta (mean rb - rf) = 0.0005 + 0.5 rf_d, annualised.
    assert perf.jensens_alpha(p, b, rf, P) == approx((0.0005 + 0.5 * rf_d) * P)
    # Active return rp - rb = 0.0005 + 0.5 rb.
    assert perf.active_return(p, b, P) == approx((0.0005 + 0.5 * m) * P)
    te = 0.5 * statistics.stdev(rb) * math.sqrt(P)
    assert perf.tracking_error(p, b, P) == approx(te)
    assert perf.information_ratio(p, b, P) == approx((0.0005 + 0.5 * m) * P / te)
    assert perf.treynor_ratio(p, b, rf, P) == approx((statistics.mean(rp) - rf_d) * P / 1.5)


def test_beta_against_itself_is_one_and_alignment_drops_unmatched_days() -> None:
    b = series(R)
    p = b.drop(b.index[[2, 5]])  # portfolio missing two days
    aligned_p, aligned_b = perf.align(p, b)
    assert len(aligned_p) == len(aligned_b) == len(R) - 2  # dropped, never filled with 0%
    assert perf.beta(p, b, min_obs=5) == approx(1.0)


def test_insufficient_history_is_an_error_not_a_number() -> None:
    short = series([0.01, -0.02, 0.01])
    with pytest.raises(InsufficientHistoryError, match="needs 20 observations, but only 3"):
        perf.annualised_volatility(short)
    with pytest.raises(InsufficientHistoryError):
        perf.sharpe_ratio(short, 0.065)
    with pytest.raises(InsufficientHistoryError):
        perf.beta(short, short)


# --- rolling and matrices -------------------------------------------------------------------------


def test_rolling_volatility_waits_for_a_full_window() -> None:
    rolled = perf.rolling_volatility(series(R), window=5)
    assert rolled.iloc[:4].isna().all()
    assert rolled.iloc[4] == approx(statistics.stdev(R[:5]) * math.sqrt(P))
    sharpe = perf.rolling_sharpe(series(R), window=5, risk_free_annual=0.0)
    assert sharpe.iloc[-1] == approx(
        statistics.mean(R[-5:]) / statistics.stdev(R[-5:]) * math.sqrt(P)
    )


def test_correlation_and_covariance_matrices() -> None:
    a = R * 3
    frame = pd.DataFrame(
        {"A": a, "B": [2 * x for x in a], "C": [-x for x in a]},
        index=series(a).index,
    )
    corr = perf.correlation_matrix(frame)
    assert corr.loc["A", "B"] == approx(1.0)
    assert corr.loc["A", "C"] == approx(-1.0)
    cov = perf.covariance_matrix(frame, P)
    assert cov.loc["A", "A"] == approx(statistics.variance(a) * P)
    assert cov.loc["A", "B"] == approx(2 * statistics.variance(a) * P)


# --- money-weighted return ------------------------------------------------------------------------


def test_xirr_single_period() -> None:
    flows = [(date(2024, 1, 1), -1000.0), (date(2025, 1, 1), 1100.0)]  # 366 days
    rate = perf.xirr(flows)
    assert rate == approx(1.1 ** (365 / 366) - 1)
    assert perf.xnpv(rate, flows) == approx(0.0)


def test_xirr_solves_npv_zero_with_several_flows() -> None:
    flows = [
        (date(2023, 1, 2), -100_000.0),
        (date(2023, 7, 3), -50_000.0),
        (date(2024, 3, 15), 20_000.0),
        (date(2024, 12, 31), 160_000.0),
    ]
    rate = perf.xirr(flows)
    # Independent check of the definition, written out longhand.
    npv = sum(cf / (1 + rate) ** ((d - flows[0][0]).days / 365) for d, cf in flows)
    assert abs(npv) < 1e-6  # rupees, on flows of lakhs
    assert 0.1 < rate < 0.2


def test_xirr_handles_losses_and_rejects_one_sided_flows() -> None:
    loss = perf.xirr([(date(2024, 1, 1), -1000.0), (date(2025, 1, 1), 500.0)])
    assert loss == approx(0.5 ** (365 / 366) - 1)
    with pytest.raises(InsufficientHistoryError):
        perf.xirr([(date(2024, 1, 1), -1000.0), (date(2025, 1, 1), -10.0)])
    with pytest.raises(InsufficientHistoryError):
        perf.xirr([(date(2024, 1, 1), -1000.0), (date(2024, 1, 1), 1000.0)])
