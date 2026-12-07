from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import pytest
from yfinance.exceptions import YFRateLimitError, YFTickerMissingError

from app.providers.base import (
    BAR_COLUMNS,
    NoDataError,
    ProviderUnavailableError,
    RateLimitedError,
    SymbolNotFoundError,
)
from app.providers.demo_provider import DemoProvider
from app.providers.yfinance_provider import YFinanceProvider

# --- demo provider ------------------------------------------------------------------------


def test_demo_is_deterministic_and_flagged_synthetic() -> None:
    provider = DemoProvider()
    a = provider.fetch_daily_bars("TCS.NS", date(2024, 1, 1), date(2024, 3, 31))
    b = provider.fetch_daily_bars("TCS.NS", date(2024, 1, 1), date(2024, 3, 31))
    pd.testing.assert_frame_equal(a, b)
    assert provider.info.is_synthetic


def test_demo_path_does_not_depend_on_requested_range() -> None:
    provider = DemoProvider()
    short = provider.fetch_daily_bars("INFY.NS", date(2024, 1, 1), date(2024, 1, 31))
    long = provider.fetch_daily_bars("INFY.NS", date(2023, 1, 1), date(2025, 1, 31))
    overlap = long[long["trade_date"].between(date(2024, 1, 1), date(2024, 1, 31))]
    pd.testing.assert_frame_equal(short, overlap.reset_index(drop=True))


def test_demo_bars_are_internally_consistent() -> None:
    frame = DemoProvider().fetch_daily_bars("SBIN.NS", date(2020, 1, 1), date(2024, 12, 31))
    assert list(frame.columns) == list(BAR_COLUMNS)
    assert (frame["high"] >= frame[["open", "close"]].max(axis=1)).all()
    assert (frame["low"] <= frame[["open", "close"]].min(axis=1)).all()
    assert (frame["low"] > 0).all()
    assert all(d.weekday() < 5 for d in frame["trade_date"])  # weekdays only
    assert frame["volume"].notna().all()


def test_demo_index_has_no_volume_and_different_symbols_differ() -> None:
    provider = DemoProvider()
    index = provider.fetch_daily_bars("^NSEI", date(2024, 1, 1), date(2024, 1, 31))
    assert index["volume"].isna().all()
    other = provider.fetch_daily_bars("ITC.NS", date(2024, 1, 1), date(2024, 1, 31))
    assert not index["close"].equals(other["close"])


def test_demo_raises_no_data_before_epoch() -> None:
    with pytest.raises(NoDataError):
        DemoProvider().fetch_daily_bars("TCS.NS", date(2000, 1, 1), date(2000, 12, 31))


# --- yfinance adapter (network replaced by a stub) ----------------------------------------


def _yahoo_frame() -> pd.DataFrame:
    index = pd.DatetimeIndex(
        ["2024-06-03", "2024-06-04", "2024-06-05"], tz="Asia/Kolkata", name="Date"
    )
    return pd.DataFrame(
        {
            "Open": [2900.0, 2950.0, 1490.0],
            "High": [2960.0, 2990.0, 1510.0],
            "Low": [2880.0, 2940.0, 1480.0],
            "Close": [2950.0, 2980.0, 1500.0],
            "Adj Close": [2940.0, 2970.0, 1500.0],
            "Volume": [10, 20, 30],
            "Dividends": [0.0, 10.0, 0.0],
            "Stock Splits": [0.0, 0.0, 2.0],
        },
        index=index,
    )


def test_yfinance_frame_is_normalised() -> None:
    captured: dict[str, Any] = {}

    def history(symbol: str, **kwargs: Any) -> pd.DataFrame:
        captured.update(kwargs, symbol=symbol)
        return _yahoo_frame()

    provider = YFinanceProvider(history_fn=history)
    frame = provider.fetch_daily_bars("RELIANCE.NS", date(2024, 6, 3), date(2024, 6, 5))

    assert captured["end"] == "2024-06-06"  # inclusive end converted to Yahoo's exclusive end
    assert captured["auto_adjust"] is False
    assert list(frame.columns) == list(BAR_COLUMNS)
    assert frame["trade_date"].tolist() == [date(2024, 6, 3), date(2024, 6, 4), date(2024, 6, 5)]
    assert pd.isna(frame.loc[0, "dividend"]) and frame.loc[1, "dividend"] == 10.0
    assert pd.isna(frame.loc[0, "split_ratio"]) and frame.loc[2, "split_ratio"] == 2.0
    assert str(frame["volume"].dtype) == "Int64"


def _raising(exc: Exception) -> Any:
    def history(symbol: str, **kwargs: Any) -> pd.DataFrame:
        raise exc

    return history


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (YFTickerMissingError("NOPE.NS", "possibly delisted"), SymbolNotFoundError),
        (ConnectionError("network down"), ProviderUnavailableError),
    ],
)
def test_yfinance_errors_are_translated(raised: Exception, expected: type[Exception]) -> None:
    provider = YFinanceProvider(history_fn=_raising(raised), max_retries=0)
    with pytest.raises(expected):
        provider.fetch_daily_bars("NOPE.NS", date(2024, 1, 1), date(2024, 1, 31))


def test_yfinance_empty_frame_means_no_data() -> None:
    provider = YFinanceProvider(history_fn=lambda symbol, **_: pd.DataFrame())
    with pytest.raises(NoDataError):
        provider.fetch_daily_bars("TCS.NS", date(2024, 1, 1), date(2024, 1, 2))


def test_yfinance_retries_rate_limits_with_backoff_then_gives_up() -> None:
    sleeps: list[float] = []
    provider = YFinanceProvider(
        history_fn=_raising(YFRateLimitError()), max_retries=2, sleep=sleeps.append
    )
    with pytest.raises(RateLimitedError):
        provider.fetch_daily_bars("TCS.NS", date(2024, 1, 1), date(2024, 1, 31))
    assert sleeps == [2.0, 4.0]  # exponential backoff


def test_yfinance_recovers_after_transient_failure() -> None:
    attempts = {"n": 0}

    def flaky(symbol: str, **kwargs: Any) -> pd.DataFrame:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise TimeoutError("slow")
        return _yahoo_frame()

    provider = YFinanceProvider(history_fn=flaky, sleep=lambda _: None)
    frame = provider.fetch_daily_bars("RELIANCE.NS", date(2024, 6, 3), date(2024, 6, 5))
    assert len(frame) == 3 and attempts["n"] == 2


def test_symbol_not_found_is_not_retried() -> None:
    sleeps: list[float] = []
    provider = YFinanceProvider(
        history_fn=_raising(YFTickerMissingError("X.NS", "gone")), sleep=sleeps.append
    )
    with pytest.raises(SymbolNotFoundError):
        provider.fetch_daily_bars("X.NS", date(2024, 1, 1), date(2024, 1, 31))
    assert sleeps == []
