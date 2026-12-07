from __future__ import annotations

from datetime import UTC, date, datetime, time

import numpy as np
import pytest

from app.core.cache import InMemoryCache, NullCache
from app.core.errors import DomainValidationError
from app.engines.market_data.calendar import (
    expected_latest_trading_day,
    weekday_lag,
    weekdays_between,
)
from app.engines.market_data.freshness import FreshnessStatus, assess_freshness
from app.engines.market_data.validation import Severity, ValidationRules, validate_bars
from app.models.enums import Exchange, InstrumentType
from app.services.instrument_service import classify_symbol
from tests.market_helpers import bars

RULES = ValidationRules(max_daily_move=0.20, stale_run_days=5)
TODAY = date(2024, 6, 30)
WEEK = [date(2024, 6, d) for d in (3, 4, 5, 6, 7)]  # Mon-Fri


def codes(report_issues: list) -> list[str]:  # type: ignore[type-arg]
    return [issue.code for issue in report_issues]


# --- validation: rejected rows -----------------------------------------------------------


def test_clean_data_passes_untouched() -> None:
    report = validate_bars(bars(WEEK, [100, 101, 102, 101, 103]), rules=RULES, today=TODAY)
    assert report.rows_accepted == 5 and report.rows_rejected == 0
    assert report.issues == []


def test_incomplete_bar_with_missing_close_is_rejected() -> None:
    """Real case seen from Yahoo: the latest bar arrived with Close = NaN."""
    frame = bars(WEEK, [100, 101, 102, 101, 103])
    frame.loc[4, "close"] = np.nan
    report = validate_bars(frame, rules=RULES, today=TODAY)
    assert report.rows_accepted == 4
    assert codes(report.issues) == ["MISSING_VALUES"]
    assert report.issues[0].severity is Severity.ERROR
    assert report.issues[0].trade_date == date(2024, 6, 7)


@pytest.mark.parametrize(
    ("column", "value", "code"),
    [("low", -5.0, "NON_POSITIVE_PRICE"), ("high", 50.0, "HIGH_BELOW_LOW")],
)
def test_impossible_prices_are_rejected(column: str, value: float, code: str) -> None:
    frame = bars(WEEK, [100, 101, 102, 101, 103])
    frame.loc[2, column] = value
    report = validate_bars(frame, rules=RULES, today=TODAY)
    assert report.rows_accepted == 4
    assert code in codes(report.issues)


def test_future_dated_bar_is_rejected() -> None:
    report = validate_bars(bars(WEEK, [1, 2, 3, 4, 5]), rules=RULES, today=date(2024, 6, 5))
    assert report.rows_accepted == 3
    assert codes(report.issues).count("FUTURE_DATE") == 2


def test_duplicate_dates_keep_last() -> None:
    frame = bars([WEEK[0], WEEK[0], WEEK[1]], [100, 105, 106])
    report = validate_bars(frame, rules=RULES, today=TODAY)
    assert report.rows_accepted == 2
    assert report.accepted["close"].tolist() == [105, 106]
    assert "DUPLICATE_DATE" in codes(report.issues)


# --- validation: flagged rows -------------------------------------------------------------


def test_big_move_is_kept_but_flagged() -> None:
    report = validate_bars(bars(WEEK[:2], [100, 140]), rules=RULES, today=TODAY)
    assert report.rows_accepted == 2  # real crashes and rallies must not be deleted
    [issue] = report.issues
    assert issue.code == "ABNORMAL_MOVE" and issue.severity is Severity.WARNING


def test_split_explains_a_halving_of_the_raw_close() -> None:
    frame = bars(WEEK[:2], [2000, 1000], adj_close=[1000, 1000])
    frame.loc[1, "split_ratio"] = 2.0
    report = validate_bars(frame, rules=RULES, today=TODAY)
    assert codes(report.issues) == ["MOVE_EXPLAINED_BY_SPLIT"]
    assert report.issues[0].severity is Severity.INFO


def test_adjusted_close_explains_corporate_action() -> None:
    frame = bars(WEEK[:2], [2000, 1000], adj_close=[1000, 1010])
    report = validate_bars(frame, rules=RULES, today=TODAY)
    assert codes(report.issues) == ["MOVE_EXPLAINED_BY_ADJUSTMENT"]


def test_stale_run_of_identical_closes_is_flagged() -> None:
    report = validate_bars(bars(WEEK, [100] * 5), rules=RULES, today=TODAY)
    assert codes(report.issues) == ["STALE_PRICE_RUN"]


def test_zero_volume_flagged_for_equities_not_indices() -> None:
    frame = bars(WEEK[:2], [100, 101], volume=0)
    assert "ZERO_VOLUME" in codes(validate_bars(frame, rules=RULES, today=TODAY).issues)
    index_rules = ValidationRules(expect_volume=False)
    assert validate_bars(frame, rules=index_rules, today=TODAY).issues == []


def test_missing_dates_against_calendar() -> None:
    frame = bars([WEEK[0], WEEK[1], WEEK[4]], [100, 101, 102])
    report = validate_bars(
        frame, rules=RULES, today=TODAY, expected_dates=WEEK, calendar_source="weekdays"
    )
    assert report.missing_dates == [WEEK[2], WEEK[3]]
    assert "may include exchange holidays" in report.issues[-1].message
    summary = report.summary()
    assert summary["missing_dates_count"] == 2
    assert summary["counts_by_code"] == {"MISSING_DATES": 1}


# --- calendar & freshness -----------------------------------------------------------------

AFTER = time(18, 0)


@pytest.mark.parametrize(
    ("utc_now", "expected"),
    [
        (datetime(2026, 12, 8, 5, 30, tzinfo=UTC), date(2026, 12, 7)),  # Tue 11:00 IST -> Mon
        (datetime(2026, 12, 8, 13, 30, tzinfo=UTC), date(2026, 12, 8)),  # Tue 19:00 IST -> Tue
        (datetime(2026, 12, 6, 13, 30, tzinfo=UTC), date(2026, 12, 4)),  # Sun -> Fri
        (datetime(2026, 12, 7, 5, 0, tzinfo=UTC), date(2026, 12, 4)),  # Mon morning -> Fri
    ],
)
def test_expected_latest_trading_day(utc_now: datetime, expected: date) -> None:
    assert expected_latest_trading_day(utc_now, AFTER) == expected


def test_weekday_helpers() -> None:
    assert weekday_lag(date(2026, 12, 4), date(2026, 12, 8)) == 2  # Fri -> Tue: Mon, Tue
    assert weekday_lag(date(2026, 12, 8), date(2026, 12, 8)) == 0
    assert weekdays_between(date(2026, 12, 4), date(2026, 12, 8)) == [
        date(2026, 12, 4),
        date(2026, 12, 7),
        date(2026, 12, 8),
    ]


@pytest.mark.parametrize(
    ("latest", "status"),
    [
        (date(2026, 12, 8), FreshnessStatus.FRESH),
        (date(2026, 12, 4), FreshnessStatus.DELAYED),
        (date(2026, 11, 20), FreshnessStatus.STALE),
        (None, FreshnessStatus.NO_DATA),
    ],
)
def test_freshness_status(latest: date | None, status: FreshnessStatus) -> None:
    now = datetime(2026, 12, 8, 13, 30, tzinfo=UTC)
    result = assess_freshness(latest, None, now=now, available_after=AFTER)
    assert result.status is status


# --- cache & symbols ----------------------------------------------------------------------


def test_null_and_memory_cache() -> None:
    null = NullCache()
    null.set("k", "v", 10)
    assert null.get("k") is None
    memory = InMemoryCache()
    memory.set("k", "v", 10)
    memory.incr("ver")
    memory.incr("ver")
    assert memory.get("k") == "v" and memory.get("ver") == "2"


@pytest.mark.parametrize(
    ("symbol", "exchange", "kind"),
    [
        ("RELIANCE.NS", Exchange.NSE, InstrumentType.EQUITY),
        ("500325.BO", Exchange.BSE, InstrumentType.EQUITY),
        ("M&M.NS", Exchange.NSE, InstrumentType.EQUITY),
        ("^NSEI", Exchange.INDEX, InstrumentType.INDEX),
    ],
)
def test_classify_symbol(symbol: str, exchange: Exchange, kind: InstrumentType) -> None:
    assert classify_symbol(symbol) == (exchange, kind)


@pytest.mark.parametrize("bad", ["RELIANCE", "AAPL", "TCS.NS; DROP TABLE", "tcs.ns"])
def test_classify_symbol_rejects_bad_input(bad: str) -> None:
    with pytest.raises(DomainValidationError):
        classify_symbol(bad)


def test_redis_cache_degrades_to_miss_when_redis_is_down() -> None:
    """A dead cache must never break a request: errors become misses, then back-off."""
    import time as _time

    from app.core.cache import RedisCache

    cache = RedisCache("redis://127.0.0.1:6399/0")  # nothing listens on this port
    started = _time.perf_counter()
    assert cache.get("k") is None
    cache.set("k", "v", 10)  # swallowed
    cache.incr("ver")  # swallowed
    assert cache.get("k") is None  # backing off: no network attempt at all
    assert _time.perf_counter() - started < 5
