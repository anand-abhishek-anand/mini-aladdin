"""Value at Risk (VaR) and Conditional VaR (CVaR, also called Expected Shortfall).

Definitions used everywhere in the app:

* A **loss** is a positive number: `L = -R`, where `R` is the portfolio's simple return over the
  horizon. VaR and CVaR are returned as **fractions of portfolio value** (0.021 = 2.1% of the
  value); the service multiplies by the value to get rupees.
* **VaR at confidence c over h days** is the loss that is exceeded with probability `1 - c`.
  It is a *threshold*, **not the maximum loss**: on the worst `1 - c` of days the loss is larger,
  sometimes much larger.
* **CVaR** is the *average* loss on those worst `1 - c` outcomes. It is always >= VaR and says
  how bad the tail is once you are in it.

Three models, each with different assumptions (they are reported side by side on purpose):

* **Historical simulation**: re-run the last N days' asset returns on today's holdings. No
  distribution assumed; limited to what actually happened in the window.
* **Parametric (variance-covariance, normal)**: `VaR = z_c * sigma * sqrt(h) - mu * h`. Fast and
  smooth, but the normal distribution understates fat tails.
* **Monte Carlo**: draw many scenarios from a fitted distribution (multivariate normal, or a
  fatter-tailed Student-t) and read off the quantile. Sampling error shrinks as 1/sqrt(sims).

Weights are fractions of *total* portfolio value, so cash (which has zero return) is the part of
1 that the weights do not cover. All functions are pure: same inputs, same outputs (Monte Carlo
takes an explicit seed).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Literal

import numpy as np
import pandas as pd

Method = Literal["historical", "parametric", "monte_carlo"]
Distribution = Literal["normal", "student_t"]

_STANDARD_NORMAL = NormalDist()
CHUNK_DRAWS = 4_000_000  # random numbers per Monte Carlo chunk (~32 MB of float64)


def z_score(confidence: float) -> float:
    """The standard normal quantile: 1.2816 at 90%, 1.6449 at 95%, 2.3263 at 99%."""
    _check_confidence(confidence)
    return _STANDARD_NORMAL.inv_cdf(confidence)


def normal_pdf(x: float) -> float:
    return _STANDARD_NORMAL.pdf(x)


def _check_confidence(confidence: float) -> None:
    if not 0.5 < confidence < 1:
        raise ValueError(f"confidence must be between 0.5 and 1, got {confidence}")


def _check_horizon(horizon_days: int) -> None:
    if horizon_days < 1:
        raise ValueError(f"horizon must be at least 1 day, got {horizon_days}")


@dataclass(frozen=True)
class VaRResult:
    method: Method
    confidence: float
    horizon_days: int
    var: float  # fraction of portfolio value, positive = loss
    cvar: float
    observations: int  # historical windows, or Monte Carlo simulations; 0 for parametric
    tail_count: int  # outcomes beyond VaR that CVaR averages over (0 for parametric)
    details: dict[str, float] = field(default_factory=dict)


# --- helpers -------------------------------------------------------------------------------


def _aligned(returns: pd.DataFrame, weights: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    missing = [str(c) for c in weights.index if c not in returns.columns]
    if missing:
        raise ValueError(f"no returns for: {', '.join(missing)}")
    frame = returns[list(weights.index)]
    if frame.isna().to_numpy().any():
        raise ValueError("asset returns contain gaps; pass complete rows only")
    return frame.to_numpy(dtype=float), weights.to_numpy(dtype=float)


def horizon_asset_returns(returns: pd.DataFrame, horizon_days: int) -> pd.DataFrame:
    """Each asset's compounded return over every overlapping `h`-day window:
    `prod(1 + r) - 1` over days t-h+1..t. With h = 1 this is the input unchanged.

    Overlapping windows reuse each day h times, so neighbouring windows are not independent:
    250 days give 241 ten-day windows, but far fewer than 241 independent observations."""
    _check_horizon(horizon_days)
    if horizon_days == 1:
        return returns
    growth = np.log1p(returns).rolling(horizon_days).sum()
    return np.expm1(growth).iloc[horizon_days - 1 :]


def portfolio_returns(returns: pd.DataFrame, weights: pd.Series) -> pd.Series:
    """`R_p = sum(w_i * R_i)`: simple returns aggregate linearly across assets for one period,
    holding today's weights fixed (no rebalancing inside the period)."""
    matrix, w = _aligned(returns, weights)
    return pd.Series(matrix @ w, index=returns.index, name="portfolio")


def tail_statistics(losses: np.ndarray, confidence: float) -> tuple[float, float, int]:
    """Empirical VaR and CVaR from a sample of losses.

    With `n` outcomes, the tail holds `k = ceil(n * (1 - c))` of them. VaR is the smallest loss
    in the tail (the k-th largest) and CVaR is the mean of the tail, so CVaR >= VaR always."""
    _check_confidence(confidence)
    n = len(losses)
    if n == 0:
        raise ValueError("no outcomes to take a quantile of")
    k = max(1, math.ceil(n * (1 - confidence) - 1e-9))
    tail = np.sort(losses)[::-1][:k]
    return float(tail[-1]), float(tail.mean()), k


# --- the three models ----------------------------------------------------------------------


def empirical_var(
    method: Method, outcomes: np.ndarray, confidence: float, horizon_days: int
) -> VaRResult:
    """VaR and CVaR read off a sample of portfolio returns (historical or simulated). One
    sample serves every confidence level, so 90/95/99% come from the same scenarios."""
    losses = -np.asarray(outcomes, dtype=float)
    var, cvar, k = tail_statistics(losses, confidence)
    details = {"worst_loss_in_sample": float(losses.max())}
    if method == "monte_carlo":
        details["sampling_band"] = _quantile_band(losses, confidence)
    return VaRResult(
        method=method,
        confidence=confidence,
        horizon_days=horizon_days,
        var=var,
        cvar=cvar,
        observations=len(losses),
        tail_count=k,
        details=details,
    )


def historical_outcomes(
    returns: pd.DataFrame, weights: pd.Series, horizon_days: int = 1
) -> np.ndarray:
    """Portfolio returns over every overlapping h-day window, at today's weights."""
    window = horizon_asset_returns(returns, horizon_days)
    outcomes: np.ndarray = portfolio_returns(window, weights).to_numpy()
    return outcomes


def historical_var(
    returns: pd.DataFrame, weights: pd.Series, confidence: float, horizon_days: int = 1
) -> VaRResult:
    """Historical simulation on overlapping h-day windows of the assets' actual returns."""
    outcomes = historical_outcomes(returns, weights, horizon_days)
    return empirical_var("historical", outcomes, confidence, horizon_days)


def portfolio_moments(
    mean: pd.Series, covariance: pd.DataFrame, weights: pd.Series
) -> tuple[float, float]:
    """Portfolio mean `w . mu` and standard deviation `sqrt(w' Sigma w)` per period."""
    w = weights.to_numpy(dtype=float)
    cov = covariance.loc[weights.index, weights.index].to_numpy(dtype=float)
    mu = float(mean.loc[weights.index].to_numpy(dtype=float) @ w)
    variance = float(w @ cov @ w)
    return mu, math.sqrt(max(variance, 0.0))


def normal_var(
    mu: float, sigma: float, confidence: float, horizon_days: int = 1
) -> tuple[float, float]:
    """Closed-form normal VaR and CVaR as fractions of value.

    * `VaR = z * sigma * sqrt(h) - mu * h`
    * `CVaR = sigma * sqrt(h) * phi(z) / (1 - c) - mu * h`

    (`phi` is the standard normal density.) Mean and variance both scale with h, so the
    standard deviation scales with sqrt(h): the square-root-of-time rule."""
    _check_horizon(horizon_days)
    z = z_score(confidence)
    scale = sigma * math.sqrt(horizon_days)
    drift = mu * horizon_days
    return z * scale - drift, scale * normal_pdf(z) / (1 - confidence) - drift


def parametric_var(
    mean: pd.Series,
    covariance: pd.DataFrame,
    weights: pd.Series,
    confidence: float,
    horizon_days: int = 1,
    *,
    include_mean: bool = False,
) -> VaRResult:
    """Variance-covariance VaR assuming normally distributed portfolio returns.

    The mean is left out by default: over days to weeks it is tiny next to the volatility, and
    a sample mean from a year of data is mostly noise (a lucky year would *reduce* VaR)."""
    mu, sigma = portfolio_moments(mean, covariance, weights)
    var, cvar = normal_var(mu if include_mean else 0.0, sigma, confidence, horizon_days)
    return VaRResult(
        method="parametric",
        confidence=confidence,
        horizon_days=horizon_days,
        var=var,
        cvar=cvar,
        observations=0,
        tail_count=0,
        details={"daily_sigma": sigma, "daily_mean": mu, "z": z_score(confidence)},
    )


def nearest_psd(covariance: np.ndarray) -> tuple[np.ndarray, bool]:
    """Clip negative eigenvalues to zero. A sample covariance is positive semi-definite in
    exact arithmetic, but rounding (or estimating from incomplete data) can produce tiny
    negative eigenvalues that make the simulation impossible. Returns (matrix, was_changed)."""
    symmetric = (covariance + covariance.T) / 2
    values, vectors = np.linalg.eigh(symmetric)
    if values.min() >= 0:
        return symmetric, False
    clipped = np.clip(values, 0, None)
    return (vectors * clipped) @ vectors.T, True


def simulate_asset_returns(
    mean: np.ndarray,
    covariance: np.ndarray,
    horizon_days: int,
    simulations: int,
    seed: int,
    distribution: Distribution = "normal",
    degrees_of_freedom: int = 5,
) -> np.ndarray:
    """`simulations x assets` compounded h-day asset returns.

    Each day is drawn independently from N(mean, Sigma) or from a multivariate Student-t
    rescaled to the *same* covariance (so only the tail shape changes, not the volatility).
    Days are then compounded, so a -60% day followed by another cannot lose more than 100%."""
    _check_horizon(horizon_days)
    if simulations < 100:
        raise ValueError("Monte Carlo needs at least 100 simulations")
    rng = np.random.default_rng(seed)
    matrix, _ = nearest_psd(covariance)
    values, vectors = np.linalg.eigh(matrix)
    factor = vectors * np.sqrt(np.clip(values, 0, None))  # factor @ factor.T == matrix
    if distribution == "student_t" and degrees_of_freedom <= 2:
        raise ValueError("Student-t needs more than 2 degrees of freedom for a variance")
    n_assets = len(mean)
    # Simulate in chunks so memory stays bounded (200k paths x 20 days x 30 assets would be
    # ~1 GB at once). The chunks draw from one generator in order, so the seed still fixes
    # the result.
    chunk = max(1, CHUNK_DRAWS // (horizon_days * max(n_assets, 1)))
    parts = []
    for start in range(0, simulations, chunk):
        size = min(chunk, simulations - start)
        shocks = rng.standard_normal((size, horizon_days, n_assets)) @ factor.T
        if distribution == "student_t":
            chi2 = rng.chisquare(degrees_of_freedom, (size, horizon_days, 1))
            shocks *= np.sqrt((degrees_of_freedom - 2) / chi2)
        daily = np.clip(shocks + mean, -0.99, None)
        parts.append(np.expm1(np.log1p(daily).sum(axis=1)))
    compounded: np.ndarray = np.concatenate(parts)
    return compounded


def monte_carlo_outcomes(
    mean: pd.Series,
    covariance: pd.DataFrame,
    weights: pd.Series,
    horizon_days: int = 1,
    *,
    simulations: int = 10_000,
    seed: int = 0,
    distribution: Distribution = "normal",
    degrees_of_freedom: int = 5,
    include_mean: bool = False,
) -> np.ndarray:
    """Simulated h-day portfolio returns at today's weights."""
    names = list(weights.index)
    mu = mean.loc[names].to_numpy(dtype=float) if include_mean else np.zeros(len(names))
    cov = covariance.loc[names, names].to_numpy(dtype=float)
    assets = simulate_asset_returns(
        mu, cov, horizon_days, simulations, seed, distribution, degrees_of_freedom
    )
    outcomes: np.ndarray = assets @ weights.to_numpy(dtype=float)
    return outcomes


def monte_carlo_var(
    mean: pd.Series,
    covariance: pd.DataFrame,
    weights: pd.Series,
    confidence: float,
    horizon_days: int = 1,
    *,
    simulations: int = 10_000,
    seed: int = 0,
    distribution: Distribution = "normal",
    degrees_of_freedom: int = 5,
    include_mean: bool = False,
) -> VaRResult:
    """Simulate portfolio returns and read VaR/CVaR off the simulated losses."""
    outcomes = monte_carlo_outcomes(
        mean,
        covariance,
        weights,
        horizon_days,
        simulations=simulations,
        seed=seed,
        distribution=distribution,
        degrees_of_freedom=degrees_of_freedom,
        include_mean=include_mean,
    )
    return empirical_var("monte_carlo", outcomes, confidence, horizon_days)


def _quantile_band(losses: np.ndarray, confidence: float) -> float:
    """Half-width of an approximate 95% band for the VaR estimate from sampling alone: the
    losses at ranks `n c +/- 1.96 sqrt(n c (1-c))` (the binomial spread of the tail count)."""
    n = len(losses)
    ordered = np.sort(losses)
    spread = 1.96 * math.sqrt(n * confidence * (1 - confidence))
    centre = n * confidence
    low = ordered[max(0, int(centre - spread))]
    high = ordered[min(n - 1, int(centre + spread))]
    return float((high - low) / 2)


def histogram(values: np.ndarray, bins: int = 40) -> list[tuple[float, float, int]]:
    """(left edge, right edge, count) for charting a distribution of outcomes."""
    counts, edges = np.histogram(values, bins=bins)
    return [(float(edges[i]), float(edges[i + 1]), int(counts[i])) for i in range(len(counts))]
