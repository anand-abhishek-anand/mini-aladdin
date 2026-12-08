"""Walk-forward (time-ordered) validation folds.

A random train/test split would let the model train on next month and be tested on last month:
it would learn from the future. Walk-forward validation instead repeats, moving forward in time:

    train on everything up to a date -> skip a gap -> test on the next block -> extend the window

The **gap (purge)** is needed because labels look ahead. The label of day *d* uses days d+1..d+h,
so a training day within *h* days of the test block would carry information from inside the test
block. Dropping the last *h* training days removes that overlap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from app.core.errors import InsufficientDataError


@dataclass(frozen=True)
class Fold:
    number: int
    train_start: date
    train_end: date  # last training feature date (labels end h days later, before test_start)
    test_start: date
    test_end: date
    train_days: int
    test_days: int


def walk_forward_folds(
    dates: pd.DatetimeIndex | list[date],
    *,
    horizon: int,
    min_train_days: int,
    test_days: int,
) -> list[Fold]:
    """Expanding-window folds over the sorted unique *labelled* dates.

    Train = dates[0 : s - horizon], test = dates[s : s + test_days], for s = min_train_days +
    horizon, then s += test_days. Folds never overlap and every training label ends before the
    test block starts.
    """
    days = sorted({pd.Timestamp(d).date() for d in dates})
    first_test = min_train_days + horizon
    if len(days) < first_test + test_days:
        raise InsufficientDataError(
            f"Walk-forward validation needs at least {first_test + test_days} labelled trading "
            f"days ({min_train_days} to train, a {horizon}-day gap, {test_days} to test); "
            f"only {len(days)} are available",
            code="INSUFFICIENT_HISTORY",
        )
    folds: list[Fold] = []
    start = first_test
    while start + test_days <= len(days):
        train = days[: start - horizon]
        test = days[start : start + test_days]
        folds.append(
            Fold(
                number=len(folds) + 1,
                train_start=train[0],
                train_end=train[-1],
                test_start=test[0],
                test_end=test[-1],
                train_days=len(train),
                test_days=len(test),
            )
        )
        start += test_days
    return folds
