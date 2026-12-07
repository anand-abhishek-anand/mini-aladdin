"""Yahoo Finance adapter (via the community `yfinance` library).

Yahoo Finance is an **unofficial** source. It is not licensed for redistribution, can change or
rate-limit without notice, and delivers end-of-day, delayed data. That is fine for an
educational project, and the UI always labels it. For production, swap in a licensed provider by
writing another adapter.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf
from yfinance.exceptions import YFRateLimitError, YFTickerMissingError

from app.providers.base import (
    BAR_COLUMNS,
    MarketDataProvider,
    NoDataError,
    ProviderError,
    ProviderInfo,
    ProviderUnavailableError,
    RateLimitedError,
    SymbolNotFoundError,
)

logger = logging.getLogger(__name__)

# Raise exceptions instead of logging them and returning an empty frame; otherwise "unknown
# symbol" and "no trading in this range" would look identical.
yf.config.debug.hide_exceptions = False

_RENAME = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Adj Close": "adj_close",
    "Volume": "volume",
    "Stock Splits": "split_ratio",
    "Dividends": "dividend",
}

HistoryFn = Callable[..., pd.DataFrame]


def _default_history(symbol: str, **kwargs: Any) -> pd.DataFrame:
    return yf.Ticker(symbol).history(**kwargs)


class YFinanceProvider(MarketDataProvider):
    info = ProviderInfo(
        name="yfinance",
        label="Yahoo Finance (unofficial)",
        is_synthetic=False,
        description="End-of-day OHLCV for NSE (.NS), BSE (.BO) and indices (^) via yfinance.",
        disclaimer=(
            "Unofficial, delayed end-of-day data. Not real-time, not licensed for "
            "redistribution, and may contain errors."
        ),
    )

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_retries: int = 2,
        backoff_seconds: float = 2.0,
        history_fn: HistoryFn = _default_history,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._history = history_fn  # injectable so tests never touch the network
        self._sleep = sleep

    def fetch_daily_bars(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        attempt = 0
        while True:
            try:
                return self._fetch_once(symbol, start, end)
            except ProviderError as exc:
                if not exc.retryable or attempt >= self._max_retries:
                    raise
                delay = self._backoff * (2**attempt)  # exponential backoff: 2 s, 4 s, ...
                logger.warning(
                    "yfinance %s for %s (attempt %d); retrying in %.1fs",
                    exc.code,
                    symbol,
                    attempt + 1,
                    delay,
                )
                self._sleep(delay)
                attempt += 1

    def _fetch_once(self, symbol: str, start: date, end: date) -> pd.DataFrame:
        try:
            raw = self._history(
                symbol,
                start=start.isoformat(),
                end=(end + timedelta(days=1)).isoformat(),  # yfinance `end` is exclusive
                interval="1d",
                auto_adjust=False,  # keep raw Close *and* Adj Close
                actions=True,  # include dividends and splits
                timeout=self._timeout,
            )
        except YFRateLimitError as exc:
            raise RateLimitedError(str(exc), provider=self.name, symbol=symbol) from exc
        except YFTickerMissingError as exc:
            raise SymbolNotFoundError(
                f"Yahoo Finance does not recognise {symbol}", provider=self.name, symbol=symbol
            ) from exc
        except Exception as exc:  # network errors, timeouts, parsing failures
            raise ProviderUnavailableError(
                f"Yahoo Finance request failed: {exc.__class__.__name__}",
                provider=self.name,
                symbol=symbol,
            ) from exc

        if raw is None or raw.empty:
            raise NoDataError(
                f"No bars for {symbol} between {start} and {end}",
                provider=self.name,
                symbol=symbol,
            )
        return normalise_yahoo_frame(raw, start, end)


def normalise_yahoo_frame(raw: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """Convert yfinance's frame (tz-aware DatetimeIndex, title-case columns) to the standard
    bar frame."""
    frame = raw.rename(columns=_RENAME).copy()
    index = pd.DatetimeIndex(raw.index)
    # Bars are stamped at midnight exchange time (IST); the calendar date is the trading day.
    frame["trade_date"] = index.date
    for column in BAR_COLUMNS:
        if column not in frame.columns:
            frame[column] = np.nan
    frame = frame[list(BAR_COLUMNS)].reset_index(drop=True)
    for column in ("open", "high", "low", "close", "adj_close", "split_ratio", "dividend"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")
    # Yahoo reports "no corporate action" as 0; NaN means "nothing happened" in our frame.
    frame.loc[frame["split_ratio"] == 0, "split_ratio"] = np.nan
    frame.loc[frame["dividend"] == 0, "dividend"] = np.nan
    frame["volume"] = pd.to_numeric(frame["volume"], errors="coerce").round().astype("Int64")
    mask = (frame["trade_date"] >= start) & (frame["trade_date"] <= end)
    return frame.loc[mask].sort_values("trade_date").reset_index(drop=True)
