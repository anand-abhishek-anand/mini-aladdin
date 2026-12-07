"""Deterministic synthetic prices for offline development and tests.

**This data is fake.** It is stored with `source="demo"` and `is_synthetic=true`, and every
API response and screen that shows it says so. It exists so the application and its tests work
without internet access or when Yahoo is unavailable. It is never used as a silent fallback.

Model: Geometric Brownian Motion (GBM), the textbook model behind Black-Scholes:

    S(t+1) = S(t) * exp((mu - sigma^2 / 2) * dt + sigma * sqrt(dt) * Z),   Z ~ N(0, 1)

with dt = 1/252 (one trading day). mu (drift) and sigma (volatility) are annual figures picked
per symbol from a seeded random generator, so the same symbol always produces the same path.
Real prices have fat tails, volatility clustering and jumps that GBM lacks; see the teaching note.
"""

from __future__ import annotations

import hashlib
from datetime import date

import numpy as np
import pandas as pd

from app.providers.base import BAR_COLUMNS, MarketDataProvider, NoDataError, ProviderInfo

EPOCH = date(2010, 1, 4)  # every path starts here, so any date range slices the same path
TRADING_DAYS_PER_YEAR = 252
TICK = 0.05  # NSE tick size for most equities


def _seed(symbol: str) -> int:
    # hashlib, not hash(): Python's hash() of a string changes between runs.
    return int.from_bytes(hashlib.sha256(symbol.upper().encode()).digest()[:8], "big")


def _round_to_tick(values: np.ndarray, mode: str = "nearest") -> np.ndarray:
    scaled = values / TICK
    if mode == "up":
        rounded = np.ceil(scaled)
    elif mode == "down":
        rounded = np.floor(scaled)
    else:
        rounded = np.round(scaled)
    result: np.ndarray = np.maximum(rounded, 1) * TICK
    return result


class DemoProvider(MarketDataProvider):
    info = ProviderInfo(
        name="demo",
        label="Demo dataset (synthetic)",
        is_synthetic=True,
        description="Deterministic simulated prices (geometric Brownian motion) for offline use.",
        disclaimer="SYNTHETIC DATA. These are simulated prices, not real market data.",
    )

    def fetch_daily_bars(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        if end < EPOCH or start > end:
            raise NoDataError("Range outside the demo dataset", provider=self.name, symbol=symbol)

        days = pd.bdate_range(EPOCH, end)  # Mon-Fri; demo data ignores exchange holidays
        n = len(days)
        is_index = symbol.startswith("^")

        params = np.random.default_rng(_seed(symbol) + 1)
        sigma = params.uniform(0.12, 0.20) if is_index else params.uniform(0.18, 0.40)
        mu = params.uniform(0.06, 0.14)
        start_price = params.uniform(5_000, 20_000) if is_index else params.uniform(80, 3_000)

        # One (n, 5) draw: rows are filled in order, so the first k rows are identical whatever
        # n is. Asking for 2024 alone or 2010-2026 gives the same 2024 prices.
        z = np.random.default_rng(_seed(symbol)).standard_normal((n, 5))
        dt = 1 / TRADING_DAYS_PER_YEAR
        daily_sigma = sigma * np.sqrt(dt)

        log_returns = (mu - 0.5 * sigma**2) * dt + daily_sigma * z[:, 0]
        close = start_price * np.exp(np.cumsum(log_returns))
        previous_close = np.concatenate([[start_price], close[:-1]])
        open_ = previous_close * np.exp(0.3 * daily_sigma * z[:, 1])  # overnight gap

        open_ = _round_to_tick(open_)
        close = _round_to_tick(close)
        high = _round_to_tick(
            np.maximum(open_, close) * np.exp(0.5 * daily_sigma * np.abs(z[:, 2])), "up"
        )
        low = _round_to_tick(
            np.minimum(open_, close) * np.exp(-0.5 * daily_sigma * np.abs(z[:, 3])), "down"
        )
        volume = None if is_index else np.round(2_000_000 * np.exp(0.5 * z[:, 4]))

        frame = pd.DataFrame(
            {
                "trade_date": days.date,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "adj_close": close,  # no corporate actions in the demo world
                "volume": pd.array(volume, dtype="Int64") if volume is not None else pd.NA,
                "split_ratio": np.nan,
                "dividend": np.nan,
            }
        )
        frame["volume"] = frame["volume"].astype("Int64")
        mask = (frame["trade_date"] >= start) & (frame["trade_date"] <= end)
        frame = frame.loc[mask, list(BAR_COLUMNS)].reset_index(drop=True)
        if frame.empty:
            raise NoDataError(
                f"No demo bars between {start} and {end}", provider=self.name, symbol=symbol
            )
        return frame
