"""Where does the risk come from? Volatility decomposition, concentration and correlation.

With weights `w` (fractions of total value) and daily covariance `Sigma`:

* portfolio volatility        `sigma_p = sqrt(w' Sigma w)`
* marginal contribution       `MCR_i = (Sigma w)_i / sigma_p`
  (how much sigma_p rises per unit of extra weight in asset i)
* component contribution      `CCR_i = w_i * MCR_i`

The components add up **exactly** to sigma_p (Euler's theorem: sigma_p is homogeneous of degree 1
in the weights), so each holding's share of the risk is `CCR_i / sigma_p`, and these shares sum to
100%. Comparing a holding's *risk share* with its *weight* shows which positions punch above their
weight. Multiplying by `z * sqrt(h)` turns the same split into component parametric VaR.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.engines.risk.var import z_score

# Illustrative thresholds for concentration flags. Not regulatory limits: SEBI's diversification
# rules apply to mutual funds, not to individual investors.
SINGLE_HOLDING_FLAG = 0.20
SECTOR_FLAG = 0.40
EFFECTIVE_N_FLAG = 5.0


@dataclass(frozen=True)
class AssetRisk:
    key: str
    weight: float
    volatility: float  # daily standard deviation
    marginal: float  # d sigma_p / d w_i
    component: float  # w_i * marginal; sums to sigma_p
    risk_share: float  # component / sigma_p; sums to 1
    standalone_var: float  # z * sigma_i * sqrt(h) * w_i, fraction of portfolio value
    component_var: float  # z * sqrt(h) * component, fraction of portfolio value; sums to VaR
    beta_to_portfolio: float  # cov(i, p) / var(p)


@dataclass(frozen=True)
class Decomposition:
    sigma: float  # daily portfolio standard deviation
    assets: list[AssetRisk]
    diversification_ratio: float  # sum(w_i sigma_i) / sigma_p; 1 = no diversification benefit
    undiversified_var: float  # what VaR would be if every pair were perfectly correlated
    diversified_var: float  # parametric VaR, zero mean
    average_correlation: float | None  # mean pairwise correlation (None with one asset)


def decompose(
    covariance: pd.DataFrame, weights: pd.Series, confidence: float, horizon_days: int = 1
) -> Decomposition:
    names = list(weights.index)
    cov = covariance.loc[names, names].to_numpy(dtype=float)
    w = weights.to_numpy(dtype=float)
    variance = float(w @ cov @ w)
    if variance <= 0:
        raise ValueError("portfolio variance is zero: nothing to decompose")
    sigma = math.sqrt(variance)
    marginal = cov @ w / sigma
    component = w * marginal
    vols = np.sqrt(np.clip(np.diag(cov), 0, None))
    scale = z_score(confidence) * math.sqrt(horizon_days)
    assets = [
        AssetRisk(
            key=str(name),
            weight=float(w[i]),
            volatility=float(vols[i]),
            marginal=float(marginal[i]),
            component=float(component[i]),
            risk_share=float(component[i] / sigma),
            standalone_var=float(scale * vols[i] * abs(w[i])),
            component_var=float(scale * component[i]),
            beta_to_portfolio=float((cov @ w)[i] / variance),
        )
        for i, name in enumerate(names)
    ]
    undiversified = float(np.abs(w) @ vols)
    return Decomposition(
        sigma=sigma,
        assets=assets,
        diversification_ratio=undiversified / sigma,
        undiversified_var=scale * undiversified,
        diversified_var=scale * sigma,
        average_correlation=average_correlation(cov),
    )


def average_correlation(covariance: np.ndarray) -> float | None:
    """Mean of the off-diagonal correlations. High values mean the holdings tend to fall
    together, so diversification is weaker than the number of holdings suggests."""
    n = covariance.shape[0]
    if n < 2:
        return None
    vols = np.sqrt(np.diag(covariance))
    if (vols <= 0).any():
        return None
    corr = covariance / np.outer(vols, vols)
    upper = corr[np.triu_indices(n, k=1)]
    return float(upper.mean())


def correlation_stressed_sigma(covariance: pd.DataFrame, weights: pd.Series) -> float:
    """Portfolio volatility if every correlation became +1: `sum(|w_i| sigma_i)`.
    Correlations tend to rise in crashes, so this bounds the diversification you can lose."""
    names = list(weights.index)
    vols = np.sqrt(np.clip(np.diag(covariance.loc[names, names].to_numpy(dtype=float)), 0, None))
    return float(np.abs(weights.to_numpy(dtype=float)) @ vols)


# --- concentration --------------------------------------------------------------------------


@dataclass(frozen=True)
class Concentration:
    hhi: float  # sum of squared weights of the invested part (1 = one holding)
    effective_holdings: float  # 1 / HHI: "as diversified as N equal holdings"
    top_holding_weight: float
    top_five_weight: float
    sector_weights: dict[str, float]  # fractions of the invested part
    sector_hhi: float
    flags: list[str]


def concentration(weights: Mapping[str, float], sectors: Mapping[str, str | None]) -> Concentration:
    """Concentration measured on the **invested** part (weights rescaled to sum to 1), so
    holding cash does not make a one-stock portfolio look diversified."""
    invested = sum(weights.values())
    if invested <= 0:
        raise ValueError("no invested positions")
    shares = {key: value / invested for key, value in weights.items()}
    ordered = sorted(shares.values(), reverse=True)
    hhi = sum(s * s for s in ordered)
    by_sector: dict[str, float] = {}
    for key, share in shares.items():
        sector = sectors.get(key) or "Unclassified"
        by_sector[sector] = by_sector.get(sector, 0.0) + share
    sector_hhi = sum(s * s for s in by_sector.values())
    flags: list[str] = []
    top_key = max(shares, key=lambda k: shares[k])
    if ordered[0] > SINGLE_HOLDING_FLAG:
        flags.append(
            f"{top_key} is {ordered[0]:.1%} of the invested value "
            f"(flag above {SINGLE_HOLDING_FLAG:.0%})"
        )
    for sector, share in sorted(by_sector.items(), key=lambda item: -item[1]):
        if share > SECTOR_FLAG:
            flags.append(
                f"{sector} is {share:.1%} of the invested value (flag above {SECTOR_FLAG:.0%})"
            )
    if 1 / hhi < EFFECTIVE_N_FLAG:
        flags.append(
            f"Effective number of holdings is {1 / hhi:.1f}: the portfolio behaves like fewer than "
            f"{EFFECTIVE_N_FLAG:.0f} equal positions"
        )
    return Concentration(
        hhi=hhi,
        effective_holdings=1 / hhi,
        top_holding_weight=ordered[0],
        top_five_weight=sum(ordered[:5]),
        sector_weights=dict(sorted(by_sector.items(), key=lambda item: -item[1])),
        sector_hhi=sector_hhi,
        flags=flags,
    )


# --- downside -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Downside:
    semi_deviation: float  # daily, root-mean-square of negative returns over all days
    worst_day: float
    worst_day_date: str
    worst_window: float  # worst compounded h-day return
    worst_window_end: str
    share_of_down_days: float


def downside(portfolio_returns: pd.Series, horizon_days: int) -> Downside:
    r = portfolio_returns.astype(float)
    shortfall = np.minimum(r.to_numpy(), 0.0)
    worst_idx = r.idxmin()
    window = np.expm1(np.log1p(r).rolling(horizon_days).sum()).dropna()
    window_idx = window.idxmin()
    return Downside(
        semi_deviation=float(math.sqrt((shortfall**2).mean())),
        worst_day=float(r.min()),
        worst_day_date=_label(worst_idx),
        worst_window=float(window.min()),
        worst_window_end=_label(window_idx),
        share_of_down_days=float((r < 0).mean()),
    )


def _label(index_value: object) -> str:
    if isinstance(index_value, pd.Timestamp):
        return str(index_value.date().isoformat())
    return str(index_value)
