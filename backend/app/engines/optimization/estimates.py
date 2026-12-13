"""Inputs of the optimiser, estimated from a window of daily returns (pure).

An optimiser trusts its inputs completely: it puts the most weight exactly where an estimate is
most flattering, which is often where it is most *wrong*. So both inputs are shrunk:

* **Covariance**: Ledoit-Wolf. A blend of the sample covariance and a plain diagonal one, with
  the blend chosen from the data. Always invertible, even with more stocks than days.
* **Expected returns**: Jorion's (1986) version of James-Stein. Each stock's average is pulled
  towards the group's average; the noisier the data, the stronger the pull.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.covariance import ledoit_wolf


@dataclass(frozen=True)
class Estimates:
    """All annualised. Arrays follow the column order of the returns."""

    expected: np.ndarray  # shrunk expected returns (simple, arithmetic)
    sample_mean: np.ndarray  # what plain history says
    standard_error: np.ndarray  # of the sample mean: how little history pins it down
    covariance: np.ndarray
    mean_shrinkage: float  # 0 = plain history, 1 = the same return for every stock
    covariance_shrinkage: float
    observations: int

    @property
    def volatility(self) -> np.ndarray:
        return np.asarray(np.sqrt(np.diag(self.covariance)))


def estimate(returns: np.ndarray, periods_per_year: int = 252) -> Estimates:
    """Estimates from a (days x stocks) table of simple daily returns without gaps."""
    t, n = returns.shape
    sample_mean = returns.mean(axis=0)
    daily_cov, cov_shrinkage = ledoit_wolf(returns)
    group_mean = float(sample_mean.mean())
    gap = sample_mean - group_mean
    # How far apart the averages are, measured in units of their own noise (a chi-square-like
    # distance). Far apart relative to the noise -> believe the differences more.
    distance = t * float(gap @ np.linalg.solve(daily_cov, gap))
    shrinkage = (n + 2) / (n + 2 + distance)
    expected = group_mean + (1 - shrinkage) * gap
    return Estimates(
        expected=expected * periods_per_year,
        sample_mean=sample_mean * periods_per_year,
        standard_error=np.sqrt(np.diag(daily_cov) / t) * periods_per_year,
        covariance=daily_cov * periods_per_year,
        mean_shrinkage=float(shrinkage),
        covariance_shrinkage=float(cov_shrinkage),
        observations=t,
    )
