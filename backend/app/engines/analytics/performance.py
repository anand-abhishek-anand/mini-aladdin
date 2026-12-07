"""Return and performance statistics. Pure functions over pandas Series of *periodic* returns.

Conventions (every number in the app follows these; they are also returned by the API):

* A **return series** holds simple per-period returns `r_t = V_t / V_{t-1} - 1`, indexed by date.
  Daily returns are never summed to get a multi-day return: they are **compounded**,
  `prod(1 + r_t) - 1`.
* **Annualisation** uses `periods_per_year` trading days (252 for NSE/BSE): mean returns scale
  by `P`, standard deviations by `sqrt(P)` (the square-root-of-time rule, which assumes returns
  are independent from day to day).
* **CAGR** uses calendar time (actual days / 365.25), and is not reported for spans under one
  year: annualising three good weeks into "+400% a year" is misleading (GIPS forbids it).
* The **risk-free rate** is an annual rate, converted to a per-period rate geometrically:
  `rf_p = (1 + rf)^(1/P) - 1`.
* Sample statistics use `ddof=1` (divide by n - 1).
* Floats are deliberate here: these are statistical estimates whose uncertainty is many orders
  of magnitude larger than float rounding. Ledger money stays `Decimal` elsewhere.

Too little history raises `InsufficientHistoryError` instead of returning a meaningless number.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
DAYS_PER_YEAR = 365.25


class InsufficientHistoryError(ValueError):
    """Not enough observations for a statistic to mean anything."""

    def __init__(self, metric: str, required: int | str, available: int | str) -> None:
        super().__init__(f"{metric} needs {required}, but only {available} available")
        self.metric = metric
        self.required = required
        self.available = available


def _need(r: pd.Series, n: int, metric: str) -> None:
    if len(r) < n:
        raise InsufficientHistoryError(metric, f"{n} observations", len(r))


def per_period_rate(annual_rate: float, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    return float((1 + annual_rate) ** (1 / periods_per_year) - 1)


# --- returns --------------------------------------------------------------------------------


def simple_returns(prices: pd.Series) -> pd.Series:
    """`P_t / P_{t-1} - 1`. The first observation has no return and is dropped."""
    values = prices.astype(float)
    return (values / values.shift(1) - 1).iloc[1:]


def log_returns(prices: pd.Series) -> pd.Series:
    """`ln(P_t / P_{t-1})`. Log returns *add* over time (handy for statistics); simple returns
    *aggregate across assets* (a portfolio's return is the weighted sum of simple returns)."""
    values = prices.astype(float)
    return np.log(values / values.shift(1)).iloc[1:]


def cumulative_returns(returns: pd.Series) -> pd.Series:
    """Growth since the start: `prod(1 + r) - 1` up to each date."""
    return (1 + returns).cumprod() - 1


def total_return(returns: pd.Series) -> float:
    return float((1 + returns).prod() - 1)


@dataclass(frozen=True)
class PeriodReturn:
    period: str  # "2025-03" or "2025"
    start: date
    end: date
    value: float
    observations: int
    partial: bool  # the window starts or ends inside this period


def period_returns(returns: pd.Series, freq: str) -> list[PeriodReturn]:
    """Compound daily returns into calendar months (`"M"`) or years (`"Y"`).

    The first and last periods usually cover only part of the month/year: they are flagged
    `partial` so a "+2% in December" is not mistaken for a full month.
    """
    if freq not in {"M", "Y"}:
        raise ValueError("freq must be 'M' or 'Y'")
    if returns.empty:
        return []
    index = pd.DatetimeIndex(returns.index)
    keys = index.to_period(freq)
    result: list[PeriodReturn] = []
    for i, (key, group) in enumerate(returns.groupby(keys)):
        group_index = pd.DatetimeIndex(group.index)
        result.append(
            PeriodReturn(
                period=str(key),
                start=group_index[0].date(),
                end=group_index[-1].date(),
                value=total_return(group),
                observations=len(group),
                partial=i == 0 or i == keys.nunique() - 1,
            )
        )
    return result


def cagr(returns: pd.Series, start: date, end: date) -> float:
    """Compound annual growth rate over [start, end] in calendar time."""
    days = (end - start).days
    if days < 365:
        raise InsufficientHistoryError("CAGR", "at least one year", f"{days} days")
    growth = 1 + total_return(returns)
    if growth <= 0:
        return -1.0
    return float(growth ** (DAYS_PER_YEAR / days) - 1)


def annualised_return(returns: pd.Series, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    """Arithmetic mean return x P. Used inside ratios (Sharpe, Treynor, alpha)."""
    return float(returns.mean() * periods_per_year)


# --- risk -----------------------------------------------------------------------------------


def annualised_volatility(
    returns: pd.Series, periods_per_year: int = TRADING_DAYS_PER_YEAR, *, min_obs: int = 20
) -> float:
    _need(returns, min_obs, "Volatility")
    return float(returns.std(ddof=1) * math.sqrt(periods_per_year))


def downside_deviation(
    returns: pd.Series,
    target_per_period: float = 0.0,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """`sqrt(mean(min(r - target, 0)^2)) x sqrt(P)`, over *all* periods (not just the bad ones):
    a fund that loses rarely should score better than one that loses often by the same amount."""
    _need(returns, min_obs, "Downside deviation")
    shortfall = np.minimum(returns.to_numpy(dtype=float) - target_per_period, 0.0)
    return float(math.sqrt(np.mean(shortfall**2)) * math.sqrt(periods_per_year))


def sharpe_ratio(
    returns: pd.Series,
    risk_free_annual: float,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """Annualised mean excess return / annualised volatility."""
    _need(returns, min_obs, "Sharpe ratio")
    excess = returns - per_period_rate(risk_free_annual, periods_per_year)
    sd = excess.std(ddof=1)
    if sd == 0:
        raise InsufficientHistoryError("Sharpe ratio", "non-zero volatility", "zero")
    return float(excess.mean() / sd * math.sqrt(periods_per_year))


def sortino_ratio(
    returns: pd.Series,
    risk_free_annual: float,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """Like Sharpe, but only returns below the risk-free target count as risk."""
    _need(returns, min_obs, "Sortino ratio")
    rf = per_period_rate(risk_free_annual, periods_per_year)
    dd = downside_deviation(returns, rf, periods_per_year, min_obs=min_obs)
    if dd == 0:
        raise InsufficientHistoryError("Sortino ratio", "at least one below-target day", "none")
    return float((returns.mean() - rf) * periods_per_year / dd)


# --- drawdowns --------------------------------------------------------------------------------


def wealth_index(returns: pd.Series) -> pd.Series:
    return (1 + returns).cumprod()


def drawdown_series(returns: pd.Series) -> pd.Series:
    """Distance below the running peak of the wealth index (0 at a new high, negative below).

    The starting wealth of 1.0 counts as a peak, so a loss on day one is a drawdown.
    """
    wealth = wealth_index(returns)
    peak = np.maximum.accumulate(np.concatenate([[1.0], wealth.to_numpy(dtype=float)]))[1:]
    return pd.Series(wealth.to_numpy(dtype=float) / peak - 1, index=returns.index)


@dataclass(frozen=True)
class Drawdown:
    depth: float  # negative, e.g. -0.23
    peak: date | None  # last high before the fall (None: the starting value)
    trough: date
    recovered: date | None  # first date back at the old high; None = not yet


def drawdown_episodes(returns: pd.Series) -> list[Drawdown]:
    """Each fall from a high until the next new high (or the end of the data)."""
    dd = drawdown_series(returns)
    dates = [pd.Timestamp(d).date() for d in dd.index]
    episodes: list[Drawdown] = []
    peak: date | None = None
    start: int | None = None
    for i, value in enumerate(dd.to_numpy()):
        if value < 0 and start is None:
            start = i
        elif value >= 0:
            if start is not None:
                episodes.append(_episode(dd, dates, start, i, peak, recovered=dates[i]))
                start = None
            peak = dates[i]
    if start is not None:
        episodes.append(_episode(dd, dates, start, len(dates), peak, recovered=None))
    return episodes


def _episode(
    dd: pd.Series,
    dates: list[date],
    start: int,
    stop: int,
    peak: date | None,
    recovered: date | None,
) -> Drawdown:
    window = dd.iloc[start:stop]
    trough_pos = int(np.argmin(window.to_numpy()))
    return Drawdown(
        depth=float(window.iloc[trough_pos]),
        peak=peak,
        trough=dates[start + trough_pos],
        recovered=recovered,
    )


def max_drawdown(returns: pd.Series, *, min_obs: int = 2) -> Drawdown:
    _need(returns, min_obs, "Maximum drawdown")
    episodes = drawdown_episodes(returns)
    if not episodes:
        last = pd.Timestamp(returns.index[-1]).date()
        return Drawdown(0.0, None, last, last)
    return min(episodes, key=lambda e: e.depth)


def average_drawdown(returns: pd.Series, *, min_obs: int = 2) -> float:
    """Mean depth of the distinct drawdown episodes (0 if the series never fell)."""
    _need(returns, min_obs, "Average drawdown")
    episodes = drawdown_episodes(returns)
    return float(np.mean([e.depth for e in episodes])) if episodes else 0.0


def calmar_ratio(cagr_value: float, max_dd: float) -> float:
    """CAGR / |maximum drawdown|: return per unit of worst pain."""
    if max_dd == 0:
        raise InsufficientHistoryError("Calmar ratio", "a drawdown", "none")
    return cagr_value / abs(max_dd)


# --- versus a benchmark -------------------------------------------------------------------------


def align(portfolio: pd.Series, benchmark: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Keep only dates where both have a return. Never forward-fill a *return*: a missing
    day is not a 0% day."""
    joined = pd.concat([portfolio.rename("p"), benchmark.rename("b")], axis=1, join="inner")
    joined = joined.dropna()
    return joined["p"], joined["b"]


def beta(portfolio: pd.Series, benchmark: pd.Series, *, min_obs: int = 20) -> float:
    """`cov(rp, rb) / var(rb)` on aligned returns. Subtracting a constant risk-free rate from
    both would not change it, so raw returns are used."""
    p, b = align(portfolio, benchmark)
    _need(p, min_obs, "Beta")
    var_b = b.var(ddof=1)
    if var_b == 0:
        raise InsufficientHistoryError("Beta", "a benchmark that moves", "flat benchmark")
    return float(p.cov(b, ddof=1) / var_b)


def jensens_alpha(
    portfolio: pd.Series,
    benchmark: pd.Series,
    risk_free_annual: float,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """CAPM alpha, annualised: `(mean(rp) - rf) - beta x (mean(rb) - rf)`, times P.
    The return left over after paying for the market risk taken."""
    p, b = align(portfolio, benchmark)
    _need(p, min_obs, "Jensen's alpha")
    rf = per_period_rate(risk_free_annual, periods_per_year)
    bt = beta(p, b, min_obs=min_obs)
    return float(((p.mean() - rf) - bt * (b.mean() - rf)) * periods_per_year)


def active_return(
    portfolio: pd.Series,
    benchmark: pd.Series,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """Simple alpha: annualised mean of (rp - rb). Ignores how much market risk was taken."""
    p, b = align(portfolio, benchmark)
    _need(p, min_obs, "Alpha")
    return float((p - b).mean() * periods_per_year)


def tracking_error(
    portfolio: pd.Series,
    benchmark: pd.Series,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    p, b = align(portfolio, benchmark)
    _need(p, min_obs, "Tracking error")
    return float((p - b).std(ddof=1) * math.sqrt(periods_per_year))


def information_ratio(
    portfolio: pd.Series,
    benchmark: pd.Series,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """Active return per unit of active risk (tracking error)."""
    te = tracking_error(portfolio, benchmark, periods_per_year, min_obs=min_obs)
    if te == 0:
        raise InsufficientHistoryError("Information ratio", "non-zero tracking error", "zero")
    return active_return(portfolio, benchmark, periods_per_year, min_obs=min_obs) / te


def treynor_ratio(
    portfolio: pd.Series,
    benchmark: pd.Series,
    risk_free_annual: float,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
    *,
    min_obs: int = 20,
) -> float:
    """Annualised excess return per unit of *market* risk (beta) rather than total risk."""
    p, b = align(portfolio, benchmark)
    bt = beta(p, b, min_obs=min_obs)
    if abs(bt) < 1e-12:
        raise InsufficientHistoryError("Treynor ratio", "non-zero beta", "zero")
    rf = per_period_rate(risk_free_annual, periods_per_year)
    return float((p.mean() - rf) * periods_per_year / bt)


# --- rolling windows ------------------------------------------------------------------------


def rolling_volatility(
    returns: pd.Series, window: int, periods_per_year: int = TRADING_DAYS_PER_YEAR
) -> pd.Series:
    """NaN until `window` observations exist (never a statistic from a half-empty window)."""
    return returns.rolling(window, min_periods=window).std(ddof=1) * math.sqrt(periods_per_year)


def rolling_sharpe(
    returns: pd.Series,
    window: int,
    risk_free_annual: float,
    periods_per_year: int = TRADING_DAYS_PER_YEAR,
) -> pd.Series:
    excess = returns - per_period_rate(risk_free_annual, periods_per_year)
    rolling = excess.rolling(window, min_periods=window)
    sd = rolling.std(ddof=1).replace(0.0, np.nan)
    return rolling.mean() / sd * math.sqrt(periods_per_year)


# --- matrices -------------------------------------------------------------------------------


def covariance_matrix(
    returns: pd.DataFrame, periods_per_year: int = TRADING_DAYS_PER_YEAR, *, min_obs: int = 20
) -> pd.DataFrame:
    """Annualised sample covariance on dates where *every* asset has a return."""
    complete = returns.dropna()
    _need(
        complete.iloc[:, 0] if complete.shape[1] else pd.Series(dtype=float), min_obs, "Covariance"
    )
    return complete.cov(ddof=1) * periods_per_year


def correlation_matrix(returns: pd.DataFrame, *, min_obs: int = 20) -> pd.DataFrame:
    complete = returns.dropna()
    _need(
        complete.iloc[:, 0] if complete.shape[1] else pd.Series(dtype=float), min_obs, "Correlation"
    )
    return complete.corr()


# --- money-weighted return (IRR) --------------------------------------------------------------


def xnpv(rate: float, flows: Sequence[tuple[date, float]]) -> float:
    t0 = flows[0][0]
    return float(sum(cf / (1 + rate) ** ((d - t0).days / 365.0) for d, cf in flows))


def xirr(flows: Sequence[tuple[date, float]], *, tol: float = 1e-12, max_iter: int = 500) -> float:
    """Annual rate `r` with NPV = sum(cf / (1 + r)^(days/365)) = 0 (Excel's XIRR convention).

    Sign convention, investor's view: money put in is negative, money taken out (and the final
    value) is positive. Solved by bisection on a bracket where NPV changes sign: slower than
    Newton's method but it cannot diverge, and NPV is monotonic in `r` for the usual
    "invest first, value later" pattern.
    """
    ordered = sorted(flows, key=lambda f: f[0])
    amounts = [cf for _, cf in ordered]
    if not any(a < 0 for a in amounts) or not any(a > 0 for a in amounts):
        raise InsufficientHistoryError("Money-weighted return", "inflows and outflows", "one sign")
    if (ordered[-1][0] - ordered[0][0]).days == 0:
        raise InsufficientHistoryError(
            "Money-weighted return", "flows on different days", "one day"
        )

    low, high = -0.999999, 1.0
    f_low = xnpv(low, ordered)
    f_high = xnpv(high, ordered)
    while f_low * f_high > 0 and high < 1e6:
        high *= 4
        f_high = xnpv(high, ordered)
    if f_low * f_high > 0:
        raise InsufficientHistoryError(
            "Money-weighted return", "a solvable cash-flow pattern", "none"
        )
    for _ in range(max_iter):
        mid = (low + high) / 2
        f_mid = xnpv(mid, ordered)
        if abs(f_mid) < tol or (high - low) / 2 < tol:
            return mid
        if f_low * f_mid < 0:
            high = mid
        else:
            low, f_low = mid, f_mid
    return (low + high) / 2
