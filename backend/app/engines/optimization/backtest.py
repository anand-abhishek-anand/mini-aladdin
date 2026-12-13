"""Walk-forward test of the optimiser (pure): would it have helped on data it had not seen?

Every `rebalance_days`, each strategy re-estimates its inputs from the previous `window_days`
only, picks new weights, pays for the trades, and then holds (weights drift with prices) until
the next rebalance. Day t's return never influences weights used on day t.

What this cannot remove: the list of stocks was chosen today, knowing which companies did well.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np

from app.engines.optimization import estimates as est
from app.engines.optimization import optimizer as opt

Rule = Callable[[opt.Problem, est.Estimates], np.ndarray]


@dataclass
class StrategyResult:
    name: str
    returns: np.ndarray  # daily, after trading costs
    turnovers: list[float] = field(default_factory=list)  # one per rebalance after the first
    costs: float = 0.0  # sum of the fractions of value paid in costs
    promised_return: list[float] = field(default_factory=list)  # estimate at each rebalance
    promised_volatility: list[float] = field(default_factory=list)
    relaxed_turnover: int = 0  # rebalances where drift forced more trading than the limit
    fallbacks: int = 0  # rebalances where the rule had no answer and min variance was used
    weights: list[np.ndarray] = field(default_factory=list)


def rebalance_starts(days: int, window_days: int, rebalance_days: int) -> list[int]:
    """Row numbers at which weights are renewed. The last block may be shorter."""
    return list(range(window_days, days, rebalance_days))


def run(
    returns: np.ndarray,
    problem: opt.Problem,
    rules: dict[str, Rule],
    *,
    window_days: int,
    rebalance_days: int,
    cost_rate: float,
    periods_per_year: int = 252,
) -> dict[str, StrategyResult]:
    """`returns`: days x stocks, oldest first. `cost_rate`: cost per rupee bought or sold."""
    total = len(returns)
    starts = rebalance_starts(total, window_days, rebalance_days)
    inputs = [est.estimate(returns[s - window_days : s], periods_per_year) for s in starts]
    results = {}
    for name, rule in rules.items():
        result = StrategyResult(name, np.zeros(total - window_days))
        held: np.ndarray | None = None  # weights just before the rebalance, after drift
        for start, estimate in zip(starts, inputs, strict=True):
            weights = _choose(rule, problem, estimate, held, result)
            # The first purchase costs the same for every strategy: all of the money, one way.
            traded = 1.0 if held is None else float(np.abs(weights - held).sum())
            if held is not None:
                result.turnovers.append(traded / 2)
            cost = traded * cost_rate
            result.costs += cost
            result.promised_return.append(float(estimate.expected @ weights))
            result.promised_volatility.append(opt.volatility(weights, estimate.covariance))
            result.weights.append(weights)

            block = returns[start : start + rebalance_days]
            values = weights * np.cumprod(1 + block, axis=0)  # each stock's slice of 1 rupee
            level = values.sum(axis=1)
            daily = level / np.concatenate([[1.0], level[:-1]]) - 1
            daily[0] = (1 + daily[0]) * (1 - cost) - 1
            offset = start - window_days
            result.returns[offset : offset + len(block)] = daily
            held = values[-1] / level[-1]
        results[name] = result
    return results


def _choose(
    rule: Rule,
    problem: opt.Problem,
    estimate: est.Estimates,
    held: np.ndarray | None,
    result: StrategyResult,
) -> np.ndarray:
    limits = problem.limits
    if held is None:  # the first purchase: there is nothing to turn over yet
        now = replace(problem, current=None, limits=replace(limits, max_turnover=None))
    else:
        now = replace(problem, current=held)
        if limits.max_turnover is not None:
            needed = opt.minimum_turnover(now)
            if needed > limits.max_turnover - opt.TOLERANCE:
                # Prices drifted past a cap: obeying the cap takes more trading than allowed.
                if needed > limits.max_turnover + opt.TOLERANCE:
                    result.relaxed_turnover += 1
                now = replace(now, limits=replace(limits, max_turnover=needed + opt.TOLERANCE))
    try:
        return rule(now, estimate)
    except opt.NoExcessReturnError:
        result.fallbacks += 1
        return opt.min_variance(now, estimate.covariance)


@dataclass(frozen=True)
class Performance:
    annual_return: float  # compound
    volatility: float
    sharpe: float | None
    sharpe_error: float | None  # standard error: how much of the Sharpe could be luck
    max_drawdown: float
    final_value: float  # of 1 rupee


def performance(returns: np.ndarray, risk_free: float, periods_per_year: int = 252) -> Performance:
    years = len(returns) / periods_per_year
    wealth = np.cumprod(1 + returns)
    peak = np.maximum.accumulate(np.concatenate([[1.0], wealth]))[1:]
    daily_rf = (1 + risk_free) ** (1 / periods_per_year) - 1
    sd = float(returns.std(ddof=1))
    sharpe = error = None
    if sd > 0:
        sharpe = float((returns - daily_rf).mean() / sd * math.sqrt(periods_per_year))
        error = math.sqrt((1 + sharpe**2 / (2 * periods_per_year)) / years)  # Lo (2002)
    return Performance(
        annual_return=float(wealth[-1] ** (1 / years) - 1),
        volatility=sd * math.sqrt(periods_per_year),
        sharpe=sharpe,
        sharpe_error=error,
        max_drawdown=float((wealth / peak - 1).min()),
        final_value=float(wealth[-1]),
    )
