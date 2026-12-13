"""Optimiser: known closed-form answers, optimality against random portfolios, limits, clear
errors for impossible limits, shrinkage, and a backtest that cannot see the future."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.engines.optimization import backtest as bt
from app.engines.optimization import estimates as est
from app.engines.optimization import optimizer as opt
from app.engines.optimization.optimizer import InfeasibleError, Limits, Problem

SECTORS = ("IT", "IT", "Banks", "Banks", "Energy", "Pharma")
MU = np.array([0.1, 0.16, 0.12, 0.09, 0.14, 0.11])
RF = 0.065


def covariance(n: int = 6, seed: int = 3) -> np.ndarray:
    """Annual covariance of one common factor plus each stock's own risk."""
    rng = np.random.default_rng(seed)
    beta, own = rng.uniform(0.6, 1.4, n), rng.uniform(0.1, 0.3, n)
    return np.outer(beta, beta) * 0.15**2 + np.diag(own**2)


def problem(limits: Limits | None = None, current: np.ndarray | None = None) -> Problem:
    return Problem(tuple("ABCDEF"), SECTORS, current, limits or Limits())


def sector_weights(w: np.ndarray) -> dict[str, float]:
    return {
        sector: float(sum(v for v, s in zip(w, SECTORS, strict=True) if s == sector))
        for sector in set(SECTORS)
    }


def allowed(w: np.ndarray, limits: Limits, current: np.ndarray, slack: float = 0.0) -> bool:
    """The limits, checked independently of the optimiser's matrices."""
    if w.max() > limits.max_weight + slack or w.min() < limits.min_weight - slack:
        return False
    if limits.max_sector is not None and max(sector_weights(w).values()) > (
        limits.max_sector + slack
    ):
        return False
    return limits.max_turnover is None or (
        np.abs(w - current).sum() / 2 <= limits.max_turnover + slack
    )


def random_allowed(limits: Limits, current: np.ndarray, count: int = 300) -> list[np.ndarray]:
    rng = np.random.default_rng(0)
    kept: list[np.ndarray] = []
    while len(kept) < count:
        mix = rng.uniform(0, 1)
        w = mix * rng.dirichlet(np.ones(6)) + (1 - mix) * current
        if allowed(w, limits, current):
            kept.append(w)
    return kept


CURRENT = np.array([0.25, 0.15, 0.2, 0.15, 0.15, 0.1])
CASES = [
    Limits(),
    Limits(max_weight=0.3),
    Limits(max_weight=0.4, min_weight=0.05, max_sector=0.45),
    Limits(max_weight=0.35, max_sector=0.5, max_turnover=0.1),
]


# ---------------------------------------------------------------- exact answers
def test_two_stocks_match_the_textbook_formulas() -> None:
    s1, s2, rho = 0.2, 0.3, 0.25
    cov = np.array([[s1**2, rho * s1 * s2], [rho * s1 * s2, s2**2]])
    two = Problem(("A", "B"), ("X", "Y"), None, Limits())
    w1 = (s2**2 - rho * s1 * s2) / (s1**2 + s2**2 - 2 * rho * s1 * s2)
    assert opt.min_variance(two, cov) == pytest.approx([w1, 1 - w1], abs=1e-6)
    # Two stocks, risk parity: weights are inversely proportional to volatility.
    inverse = np.array([1 / s1, 1 / s2])
    assert opt.risk_parity(two, cov) == pytest.approx(inverse / inverse.sum(), abs=1e-6)
    mu = np.array([0.12, 0.15])
    raw = np.linalg.solve(cov, mu - RF)
    assert opt.max_sharpe(two, cov, mu, RF) == pytest.approx(raw / raw.sum(), abs=1e-5)


def test_risk_parity_gives_every_stock_the_same_risk_share() -> None:
    cov = covariance()
    w = opt.equal_risk_weights(cov)
    assert w.sum() == pytest.approx(1)
    assert opt.risk_shares(w, cov) == pytest.approx(np.full(6, 1 / 6), abs=1e-9)
    assert opt.risk_parity(problem(), cov) == pytest.approx(w, abs=1e-5)


@pytest.mark.parametrize("limits", CASES)
def test_optimum_is_at_least_as_good_as_any_allowed_portfolio(limits: Limits) -> None:
    cov = covariance()
    prob = problem(limits, CURRENT)
    others = random_allowed(limits, CURRENT)
    best_vol = opt.volatility(opt.min_variance(prob, cov), cov)
    assert best_vol <= min(opt.volatility(w, cov) for w in others) + 1e-7
    best = opt.max_sharpe(prob, cov, MU, RF)
    sharpes = [(MU @ w - RF) / opt.volatility(w, cov) for w in others]
    assert (MU @ best - RF) / opt.volatility(best, cov) >= max(sharpes) - 1e-6


@pytest.mark.parametrize("limits", CASES)
def test_every_method_sums_to_one_and_respects_the_limits(limits: Limits) -> None:
    cov = covariance()
    prob = problem(limits, CURRENT)
    opt.check_feasible(prob)
    portfolios = [
        opt.equal_weight(prob, cov),
        opt.min_variance(prob, cov),
        opt.risk_parity(prob, cov),
        opt.max_sharpe(prob, cov, MU, RF),
        *opt.efficient_frontier(prob, cov, MU, points=8),
    ]
    for w in portfolios:
        assert w.sum() == pytest.approx(1, abs=1e-9)
        assert allowed(w, limits, CURRENT, slack=1e-5)


def test_equal_weight_is_exactly_one_over_n_when_no_limit_interferes() -> None:
    assert opt.equal_weight(problem(), covariance()) == pytest.approx(np.full(6, 1 / 6), abs=1e-6)


def test_frontier_risk_rises_with_return_and_touches_the_max_sharpe_portfolio() -> None:
    cov = covariance()
    prob = problem(Limits(max_weight=0.4))
    frontier = opt.efficient_frontier(prob, cov, MU, points=40)
    vols = np.array([opt.volatility(w, cov) for w in frontier])
    rets = np.array([float(MU @ w) for w in frontier])
    assert (np.diff(vols) >= -1e-9).all()
    assert (np.diff(rets) > 0).all()
    best = opt.max_sharpe(prob, cov, MU, RF)
    sharpe = (MU @ best - RF) / opt.volatility(best, cov)
    on_curve = float(((rets - RF) / vols).max())
    assert on_curve == pytest.approx(sharpe, rel=1e-3)
    assert on_curve <= sharpe + 1e-6


# ---------------------------------------------------------------- impossible requests
@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (Limits(max_weight=0.1), "at most 60% of the money"),
        (Limits(min_weight=0.2), "need 120% of the money"),
        (Limits(min_weight=0.3, max_weight=0.2), "minimum weight per stock is above"),
        (Limits(max_sector=0.2), "can hold at most 80%"),
        (Limits(min_weight=0.12, max_sector=0.2), "exceed the sector cap"),
        (Limits(max_weight=0.2, max_turnover=0.01), "at least 5% of the portfolio"),
    ],
)
def test_impossible_limits_are_explained(limits: Limits, message: str) -> None:
    with pytest.raises(InfeasibleError, match=message):
        opt.check_feasible(problem(limits, CURRENT))


def test_max_sharpe_needs_a_stock_that_beats_the_risk_free_rate() -> None:
    with pytest.raises(opt.NoExcessReturnError, match=r"risk-free rate \(6.5%\)"):
        opt.max_sharpe(problem(), covariance(), np.full(6, 0.05), RF)


# ---------------------------------------------------------------- estimates
def test_more_stocks_than_days_still_gives_a_usable_covariance() -> None:
    rng = np.random.default_rng(1)
    returns = rng.normal(0.0005, 0.01, (20, 30))  # 30 stocks, 20 days: sample matrix singular
    assert np.linalg.matrix_rank(np.cov(returns.T)) < 30
    e = est.estimate(returns)
    assert np.linalg.eigvalsh(e.covariance).min() > 0
    assert 0 < e.covariance_shrinkage <= 1
    many = Problem(tuple(map(str, range(30))), ("X",) * 30, None, Limits(max_weight=0.1))
    assert opt.min_variance(many, e.covariance).sum() == pytest.approx(1)


def test_returns_shrink_to_the_group_unless_the_evidence_is_strong() -> None:
    rng = np.random.default_rng(2)
    noise = rng.normal(0.0005, 0.015, (500, 8))  # the same true return for all
    e = est.estimate(noise)
    assert e.mean_shrinkage > 0.4
    assert np.ptp(e.expected) == pytest.approx((1 - e.mean_shrinkage) * np.ptp(e.sample_mean))
    assert e.expected.mean() == pytest.approx(e.sample_mean.mean())
    # 24% volatility over 2 years: the average return is known only to about +/-17%.
    assert e.standard_error.mean() == pytest.approx(0.015 * math.sqrt(252 / (500 / 252)), rel=0.1)
    real = noise + np.linspace(-0.01, 0.01, 8)  # differences far larger than the noise
    assert est.estimate(real).mean_shrinkage < 0.1


# ---------------------------------------------------------------- walk-forward
def market(days: int = 400, seed: int = 4) -> np.ndarray:
    rng = np.random.default_rng(seed)
    factor = rng.normal(0.0005, 0.009, days)[:, None]
    return np.asarray(factor * np.linspace(0.7, 1.3, 6) + rng.normal(0, 0.01, (days, 6)))


RULES: dict[str, bt.Rule] = {
    "equal": lambda p, e: opt.equal_weight(p, e.covariance),
    "min_variance": lambda p, e: opt.min_variance(p, e.covariance),
    "max_sharpe": lambda p, e: opt.max_sharpe(p, e.covariance, e.expected, RF),
}


def test_backtest_weights_never_depend_on_later_returns() -> None:
    returns = market()
    changed = returns.copy()
    changed[300:] *= -3  # a different future from row 300 on
    runs = [
        bt.run(data, problem(), RULES, window_days=200, rebalance_days=50, cost_rate=0.001)
        for data in (returns, changed)
    ]
    for name in RULES:
        a, b = runs[0][name], runs[1][name]
        for i in range(3):  # rebalances at rows 200, 250 and 300 see only rows before them
            np.testing.assert_allclose(a.weights[i], b.weights[i], atol=1e-9)
        np.testing.assert_allclose(a.returns[:100], b.returns[:100], atol=1e-12)
    later = [r["min_variance"].weights[3] for r in runs]
    assert not np.allclose(later[0], later[1], atol=1e-3)


def test_backtest_drift_turnover_and_costs_match_a_hand_replay() -> None:
    returns = market()
    result = bt.run(returns, problem(), RULES, window_days=250, rebalance_days=60, cost_rate=0.002)[
        "equal"
    ]
    value, held = 1.0, np.zeros(6)
    replay, turnovers = [], []
    for day in range(250, 400):
        before = value
        if (day - 250) % 60 == 0:
            traded = float(np.abs(np.full(6, value / 6) - held).sum())
            if day > 250:
                turnovers.append(traded / value / 2)
            value -= 0.002 * traded
            held = np.full(6, value / 6)
        held = held * (1 + returns[day])
        value = float(held.sum())
        replay.append(value / before - 1)
    np.testing.assert_allclose(result.returns, replay, atol=1e-6)
    np.testing.assert_allclose(result.turnovers, turnovers, atol=1e-5)
    p = bt.performance(result.returns, RF)
    assert p.final_value == pytest.approx(value, abs=1e-5)
    assert p.max_drawdown < 0
    assert p.sharpe_error is not None and p.sharpe_error > 1.2  # 150 days prove very little


def test_backtest_exceeds_the_turnover_limit_only_when_drift_breaks_a_cap() -> None:
    returns = market()
    returns[:, 0] += 0.004  # one stock keeps running past its cap
    tight = problem(Limits(max_weight=0.17, max_turnover=0.001))
    result = bt.run(
        returns,
        tight,
        {"equal": RULES["equal"]},
        window_days=250,
        rebalance_days=60,
        cost_rate=0.0,
    )["equal"]
    assert result.relaxed_turnover == 2
    assert all(w.max() <= 0.17 + 1e-5 for w in result.weights)


def test_max_sharpe_falls_back_when_nothing_beats_the_risk_free_rate() -> None:
    falling = market() - 0.004
    results = bt.run(falling, problem(), RULES, window_days=250, rebalance_days=75, cost_rate=0.001)
    assert results["max_sharpe"].fallbacks == 2
    np.testing.assert_allclose(
        results["max_sharpe"].weights[0], results["min_variance"].weights[0], atol=1e-6
    )
