"""Features and targets for the stock-level models (pure: DataFrames in, DataFrames out).

The one rule that matters most here is **no look-ahead**. A feature dated *t* may use only
prices up to and including the close of *t*: every feature below is a backward-looking rolling
or exponentially weighted statistic, so recomputing it on data truncated at *t* gives exactly the
same value (a unit test checks this). Targets are the only columns that look forward, and they
are kept in separate columns that are never fed to a model as inputs.

Inputs are wide tables: one row per trading day (the NIFTY 50 calendar), one column per stock.
Missing prices stay NaN; a row with any missing feature is dropped, never filled.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS = 252
EWMA_LAMBDA = 0.94  # RiskMetrics daily decay

# Order matters: models are trained and served with exactly this column order.
FEATURES: tuple[str, ...] = (
    "ret_1d",
    "ret_5d",
    "ret_21d",
    "ret_63d",
    "rel_ret_5d",
    "rel_ret_21d",
    "rel_ret_63d",
    "vol_5d",
    "vol_21d",
    "vol_63d",
    "vol_ratio_5_63",
    "ewma_vol",
    "downside_vol_63d",
    "drawdown_252d",
    "ma_gap_50d",
    "rsi_14",
    "beta_63d",
    "volume_ratio_5_63",
    "mkt_ret_21d",
    "mkt_vol_21d",
)

FEATURE_DESCRIPTIONS: dict[str, str] = {
    "ret_1d": "Log return on the day",
    "ret_5d": "Log return over the last 5 trading days",
    "ret_21d": "Log return over the last 21 trading days (about a month)",
    "ret_63d": "Log return over the last 63 trading days (about a quarter)",
    "rel_ret_5d": "5-day log return minus NIFTY 50's",
    "rel_ret_21d": "21-day log return minus NIFTY 50's",
    "rel_ret_63d": "63-day log return minus NIFTY 50's",
    "vol_5d": "Annualised volatility of the last 5 daily returns",
    "vol_21d": "Annualised volatility of the last 21 daily returns",
    "vol_63d": "Annualised volatility of the last 63 daily returns",
    "vol_ratio_5_63": "Short-term volatility divided by 3-month volatility",
    "ewma_vol": "Exponentially weighted volatility (lambda 0.94), annualised",
    "downside_vol_63d": "Annualised volatility of negative returns only, last 63 days",
    "drawdown_252d": "Distance below the highest price of the last year",
    "ma_gap_50d": "Price relative to its 50-day moving average",
    "rsi_14": "14-day relative strength index (0-100)",
    "beta_63d": "Beta to NIFTY 50 over the last 63 days",
    "volume_ratio_5_63": "Log of 5-day average volume over 63-day average volume",
    "mkt_ret_21d": "NIFTY 50 log return over the last 21 days (market regime)",
    "mkt_vol_21d": "NIFTY 50 annualised volatility over the last 21 days (market regime)",
}


@dataclass(frozen=True)
class Targets:
    """Forward-looking labels. `horizon` trading days after the feature date."""

    outperform_horizon: int = 5
    volatility_horizon: int = 20


def _annualise(daily_std: pd.DataFrame | pd.Series) -> pd.DataFrame | pd.Series:
    return daily_std * math.sqrt(TRADING_DAYS)


def _rsi(prices: pd.DataFrame, window: int = 14) -> pd.DataFrame:
    """Wilder's RSI: 100 - 100 / (1 + average gain / average loss)."""
    change = prices.diff()
    gain = change.clip(lower=0).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    loss = (-change.clip(upper=0)).ewm(alpha=1 / window, adjust=False, min_periods=window).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    # No losses at all in the window: RSI is 100 by definition.
    return rsi.where(~(loss == 0) | gain.isna(), 100.0)


def _broadcast(series: pd.Series, like: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        np.repeat(series.to_numpy()[:, None], like.shape[1], axis=1),
        index=like.index,
        columns=like.columns,
    )


def feature_panels(
    prices: pd.DataFrame, volumes: pd.DataFrame, market: pd.Series
) -> dict[str, pd.DataFrame]:
    """Every feature as a wide (date x stock) table. Uses only data up to each row's date."""
    calendar = market.index
    prices = prices.reindex(calendar)
    volumes = volumes.reindex(index=calendar, columns=prices.columns)
    log_p = np.log(prices)
    r = log_p.diff()
    m = np.log(market).diff()
    m_wide = _broadcast(m, r)

    def rolling_sum(frame: pd.DataFrame, n: int) -> pd.DataFrame:
        return frame.rolling(n, min_periods=n).sum()

    def vol(n: int) -> pd.DataFrame:
        return _annualise(r.rolling(n, min_periods=n).std())

    vol_5, vol_63 = vol(5), vol(63)
    ewma_var = (r**2).ewm(alpha=1 - EWMA_LAMBDA, adjust=False, min_periods=21).mean()
    downside = r.clip(upper=0) ** 2
    cov = r.rolling(63, min_periods=63).cov(m_wide)
    var_m = m_wide.rolling(63, min_periods=63).var()
    safe_volume = volumes.where(volumes > 0)
    mkt_ret_21 = m.rolling(21, min_periods=21).sum()
    mkt_vol_21 = _annualise(m.rolling(21, min_periods=21).std())

    return {
        "ret_1d": r,
        "ret_5d": rolling_sum(r, 5),
        "ret_21d": rolling_sum(r, 21),
        "ret_63d": rolling_sum(r, 63),
        "rel_ret_5d": rolling_sum(r, 5) - rolling_sum(m_wide, 5),
        "rel_ret_21d": rolling_sum(r, 21) - rolling_sum(m_wide, 21),
        "rel_ret_63d": rolling_sum(r, 63) - rolling_sum(m_wide, 63),
        "vol_5d": vol_5,
        "vol_21d": vol(21),
        "vol_63d": vol_63,
        "vol_ratio_5_63": vol_5 / vol_63.replace(0.0, np.nan),
        "ewma_vol": _annualise(np.sqrt(ewma_var)),
        "downside_vol_63d": _annualise(np.sqrt(downside.rolling(63, min_periods=63).mean())),
        "drawdown_252d": prices / prices.rolling(252, min_periods=252).max() - 1,
        "ma_gap_50d": prices / prices.rolling(50, min_periods=50).mean() - 1,
        "rsi_14": _rsi(prices),
        "beta_63d": cov / var_m.replace(0.0, np.nan),
        "volume_ratio_5_63": np.log(
            safe_volume.rolling(5, min_periods=5).mean()
            / safe_volume.rolling(63, min_periods=63).mean()
        ),
        "mkt_ret_21d": _broadcast(mkt_ret_21, r),
        "mkt_vol_21d": _broadcast(mkt_vol_21, r),
    }


def target_panels(
    prices: pd.DataFrame, market: pd.Series, targets: Targets
) -> dict[str, pd.DataFrame]:
    """Labels dated *t* describe trading days t+1 .. t+h. NaN where the future is not known yet."""
    calendar = market.index
    r = np.log(prices.reindex(calendar)).diff()
    m = np.log(market).diff()
    h = targets.outperform_horizon
    forward_stock = r.rolling(h, min_periods=h).sum().shift(-h)
    forward_market = m.rolling(h, min_periods=h).sum().shift(-h)
    relative = forward_stock.sub(forward_market, axis=0)
    outperform = (relative > 0).astype(float).where(relative.notna())

    v = targets.volatility_horizon
    forward_vol = _annualise(r.rolling(v, min_periods=v).std().shift(-v))
    return {
        "fwd_rel_return": relative,
        "outperform": outperform,
        "fwd_vol": forward_vol,
        "log_fwd_vol": np.log(forward_vol.where(forward_vol > 0)),
    }


def _long(panels: dict[str, pd.DataFrame]) -> pd.DataFrame:
    stacked = {name: panel.stack(future_stack=True) for name, panel in panels.items()}
    frame = pd.DataFrame(stacked)
    frame.index = frame.index.set_names(["date", "symbol"])
    return frame


def build_dataset(
    prices: pd.DataFrame,
    volumes: pd.DataFrame,
    market: pd.Series,
    targets: Targets | None = None,
) -> pd.DataFrame:
    """Long table indexed by (date, symbol): the FEATURES columns plus the target columns.

    Rows with any missing feature are dropped. Target columns may be NaN: those rows are the
    most recent ones, whose future has not happened yet. They are what we predict.
    """
    targets = targets or Targets()
    features = _long(feature_panels(prices, volumes, market))[list(FEATURES)]
    features = features.replace([np.inf, -np.inf], np.nan).dropna()
    labels = _long(target_panels(prices, market, targets))
    return features.join(labels, how="left").sort_index()
