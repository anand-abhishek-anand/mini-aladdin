"""Market-data provider contract (the *adapter* pattern).

The rest of the application depends only on `MarketDataProvider` and the standard bar frame
defined here, never on yfinance directly. Adding a licensed vendor (NSE data feed, Refinitiv,
a broker API) means writing one new adapter class: no service, API or UI code changes.

Standard bar frame
------------------
A `pandas.DataFrame`, one row per trading day, sorted by date, with columns:

| column       | dtype           | meaning                                                   |
|--------------|-----------------|-----------------------------------------------------------|
| trade_date   | datetime.date   | exchange trading day (IST calendar date)                  |
| open/high/low/close | float64  | traded prices in the instrument's currency                |
| adj_close    | float64 / NaN   | close adjusted for splits and dividends (NaN if unknown)  |
| volume       | Int64 / <NA>    | shares traded (indices may have none)                     |
| split_ratio  | float64 / NaN   | e.g. 2.0 on the ex-date of a 1:2 split, NaN otherwise     |
| dividend     | float64 / NaN   | cash dividend per share on the ex-date, NaN otherwise     |
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date

import pandas as pd

BAR_COLUMNS: tuple[str, ...] = (
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "adj_close",
    "volume",
    "split_ratio",
    "dividend",
)


@dataclass(frozen=True)
class ProviderInfo:
    name: str  # also stored as daily_prices.source
    label: str
    is_synthetic: bool
    description: str
    disclaimer: str


class ProviderError(Exception):
    """Base class: the provider could not deliver usable data."""

    code = "PROVIDER_ERROR"
    retryable = False

    def __init__(self, message: str, *, provider: str, symbol: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.symbol = symbol


class SymbolNotFoundError(ProviderError):
    code = "SYMBOL_NOT_FOUND"


class NoDataError(ProviderError):
    """The symbol exists but there are no bars in the requested range (e.g. a holiday week)."""

    code = "NO_DATA_IN_RANGE"


class RateLimitedError(ProviderError):
    code = "PROVIDER_RATE_LIMITED"
    retryable = True


class ProviderUnavailableError(ProviderError):
    """Network failure, timeout, or an unexpected response from the provider."""

    code = "PROVIDER_UNAVAILABLE"
    retryable = True


class MarketDataProvider(ABC):
    info: ProviderInfo

    @property
    def name(self) -> str:
        return self.info.name

    @abstractmethod
    def fetch_daily_bars(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        """Return daily bars for `start <= trade_date <= end` (both inclusive) as a standard
        bar frame. Raise a `ProviderError` subclass instead of returning partial garbage."""


def empty_bar_frame() -> pd.DataFrame:
    return pd.DataFrame({column: pd.Series(dtype="object") for column in BAR_COLUMNS})
