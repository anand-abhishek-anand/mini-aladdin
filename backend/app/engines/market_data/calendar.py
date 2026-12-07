"""Trading-calendar helpers.

NSE and BSE trade Monday-Friday, except exchange holidays (Diwali, Holi, Republic Day, ...).
The holiday list changes every year and is published by the exchanges. We do **not** ship a
holiday table, so two strategies are used and always labelled:

* `benchmark`: the days on which the NIFTY 50 index has a stored bar are treated as the actual
  trading days. Most accurate, but needs the index to be synced.
* `weekdays`: Monday-Friday. Exchange holidays then show up as "missing" dates, so the UI says
  "may include exchange holidays".
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np

IST = ZoneInfo("Asia/Kolkata")  # needs the `tzdata` package on Windows


def previous_weekday(day: date) -> date:
    while day.weekday() >= 5:  # 5 = Saturday, 6 = Sunday
        day -= timedelta(days=1)
    return day


def expected_latest_trading_day(now: datetime, available_after: time) -> date:
    """The most recent trading day whose end-of-day bar should already be available.

    Example (available_after = 18:00 IST): on a Tuesday at 11:00 IST, today's bar is not
    ready yet, so we expect Monday's bar; on Tuesday at 19:00 we expect Tuesday's.
    """
    local = now.astimezone(IST)
    candidate = local.date() if local.time() >= available_after else local.date() - timedelta(1)
    return previous_weekday(candidate)


def weekday_lag(latest: date, expected: date) -> int:
    """Number of weekdays the latest bar is behind the expected one (0 = up to date)."""
    if latest >= expected:
        return 0
    return int(np.busday_count(latest + timedelta(days=1), expected + timedelta(days=1)))


def weekdays_between(start: date, end: date) -> list[date]:
    if start > end:
        return []
    days = np.arange(np.datetime64(start, "D"), np.datetime64(end, "D") + np.timedelta64(1, "D"))
    weekdays = days[np.is_busday(days)]
    return [day.astype(date) for day in weekdays]
