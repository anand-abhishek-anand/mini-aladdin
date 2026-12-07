"""How up to date is the stored data? (pure function, used by APIs and the UI badge)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum

from app.engines.market_data.calendar import expected_latest_trading_day, weekday_lag

DELAYED_MAX_LAG = 3  # up to 3 weekdays behind is usually a holiday or a not-yet-run sync


class FreshnessStatus(StrEnum):
    FRESH = "FRESH"
    DELAYED = "DELAYED"
    STALE = "STALE"
    NO_DATA = "NO_DATA"


@dataclass(frozen=True)
class Freshness:
    status: FreshnessStatus
    latest_trade_date: date | None
    expected_trade_date: date
    lag_weekdays: int | None
    last_synced_at: datetime | None
    message: str


def assess_freshness(
    latest_trade_date: date | None,
    last_synced_at: datetime | None,
    *,
    now: datetime,
    available_after: time,
) -> Freshness:
    expected = expected_latest_trading_day(now, available_after)
    if latest_trade_date is None:
        return Freshness(
            FreshnessStatus.NO_DATA,
            None,
            expected,
            None,
            last_synced_at,
            "No price history stored yet. Run a sync.",
        )
    lag = weekday_lag(latest_trade_date, expected)
    if lag == 0:
        status, message = FreshnessStatus.FRESH, "Up to date with the latest end-of-day bar."
    elif lag <= DELAYED_MAX_LAG:
        status = FreshnessStatus.DELAYED
        message = f"{lag} trading day(s) behind (possibly an exchange holiday)."
    else:
        status = FreshnessStatus.STALE
        message = f"{lag} weekdays behind. Sync to refresh."
    return Freshness(status, latest_trade_date, expected, lag, last_synced_at, message)
