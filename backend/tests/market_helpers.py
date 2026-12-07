"""Deterministic building blocks for market-data tests (no network, fixed clock)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime

import numpy as np
import pandas as pd

from app.providers.base import BAR_COLUMNS, MarketDataProvider, ProviderError, ProviderInfo

# Tuesday 8 Dec 2026, 19:00 IST: the day's end-of-day bar is expected to be available.
FIXED_NOW = datetime(2026, 12, 8, 13, 30, tzinfo=UTC)


def bars(
    dates: list[date],
    closes: list[float],
    *,
    volume: int | None = 1_000_000,
    adj_close: list[float] | None = None,
) -> pd.DataFrame:
    """Build a standard bar frame where open = close and high/low straddle it by 1%."""
    close = np.asarray(closes, dtype="float64")
    frame = pd.DataFrame(
        {
            "trade_date": dates,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "adj_close": np.asarray(adj_close if adj_close else closes, dtype="float64"),
            "volume": pd.array([volume] * len(dates), dtype="Int64"),
            "split_ratio": np.nan,
            "dividend": np.nan,
        }
    )
    return frame[list(BAR_COLUMNS)]


class FakeProvider(MarketDataProvider):
    """A scriptable real-looking provider: returns a given frame or raises a given error."""

    info = ProviderInfo(
        name="fake",
        label="Fake exchange feed",
        is_synthetic=False,
        description="test double",
        disclaimer="test data",
    )

    def __init__(self) -> None:
        self.frame: pd.DataFrame | None = None
        self.error: ProviderError | None = None
        self.calls: list[tuple[str, date, date]] = []
        self.on_fetch: Callable[[str, date, date], pd.DataFrame] | None = None

    def fetch_daily_bars(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        self.calls.append((symbol, start, end))
        if self.error is not None:
            raise self.error
        if self.on_fetch is not None:
            return self.on_fetch(symbol, start, end)
        assert self.frame is not None, "FakeProvider.frame not set"
        mask = (self.frame["trade_date"] >= start) & (self.frame["trade_date"] <= end)
        return self.frame.loc[mask].reset_index(drop=True)
