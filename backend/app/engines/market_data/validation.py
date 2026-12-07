"""Market-data quality checks (pure: DataFrame in, report out; no I/O).

Severity policy
---------------
* ERROR: the row is impossible (missing price, high < low, a future date). It is **rejected**
  and never stored.
* WARNING: the row is possible but suspicious (a 35% one-day move, five identical closes in a
  row). It is **stored and flagged**, because real markets do produce extreme days. Deleting
  them would hide genuine risk events.
* INFO: an explained anomaly (a 1:2 split halves the raw close, but `adj_close` is smooth).

Nothing here "repairs" prices. Silent repair would make results look better than the data.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import Any

import numpy as np
import pandas as pd

from app.providers.base import BAR_COLUMNS


class Severity(StrEnum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(frozen=True)
class ValidationIssue:
    trade_date: date | None
    severity: Severity
    code: str
    message: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "trade_date": self.trade_date.isoformat() if self.trade_date else None,
            "severity": self.severity.value,
            "code": self.code,
            "message": self.message,
        }


@dataclass(frozen=True)
class ValidationRules:
    max_daily_move: float = 0.20
    stale_run_days: int = 5
    expect_volume: bool = True  # False for indices
    ohlc_tolerance: float = 0.005  # open/close may sit 0.5% outside [low, high] (rounding)


@dataclass
class ValidationReport:
    rows_received: int
    accepted: pd.DataFrame
    issues: list[ValidationIssue] = field(default_factory=list)
    missing_dates: list[date] = field(default_factory=list)
    calendar_source: str = "none"

    @property
    def rows_accepted(self) -> int:
        return len(self.accepted)

    @property
    def rows_rejected(self) -> int:
        return self.rows_received - self.rows_accepted

    def counts(self) -> dict[str, int]:
        return dict(Counter(issue.code for issue in self.issues))

    def summary(self, limit: int = 50) -> dict[str, Any]:
        """Compact JSON for storage on the sync run (the full list can be thousands long)."""
        return {
            "rows_received": self.rows_received,
            "rows_accepted": self.rows_accepted,
            "rows_rejected": self.rows_rejected,
            "counts_by_code": self.counts(),
            "counts_by_severity": dict(Counter(issue.severity.value for issue in self.issues)),
            "issues": [issue.as_dict() for issue in self.issues[:limit]],
            "issues_truncated": len(self.issues) > limit,
            "missing_dates_count": len(self.missing_dates),
            "missing_dates_sample": [d.isoformat() for d in self.missing_dates[:limit]],
            "calendar_source": self.calendar_source,
        }


def _reject(
    frame: pd.DataFrame,
    mask: pd.Series,
    issues: list[ValidationIssue],
    code: str,
    message: str,
) -> pd.DataFrame:
    for trade_date in frame.loc[mask, "trade_date"]:
        issues.append(
            ValidationIssue(
                trade_date if isinstance(trade_date, date) else None, Severity.ERROR, code, message
            )
        )
    return frame.loc[~mask]


def validate_bars(
    frame: pd.DataFrame,
    *,
    rules: ValidationRules,
    today: date,
    expected_dates: Sequence[date] | None = None,
    calendar_source: str = "none",
) -> ValidationReport:
    issues: list[ValidationIssue] = []
    rows_received = len(frame)
    data = frame.loc[:, list(BAR_COLUMNS)].copy()

    # 1. Impossible rows -> rejected.
    data = _reject(
        data,
        data[["trade_date", "open", "high", "low", "close"]].isna().any(axis=1),
        issues,
        "MISSING_VALUES",
        "Date or an OHLC price is missing",
    )
    data = _reject(
        data, data["trade_date"] > today, issues, "FUTURE_DATE", "Bar dated in the future"
    )
    data = _reject(
        data,
        (data[["open", "high", "low", "close"]] <= 0).any(axis=1),
        issues,
        "NON_POSITIVE_PRICE",
        "A price is zero or negative",
    )
    data = _reject(data, data["high"] < data["low"], issues, "HIGH_BELOW_LOW", "High below low")
    data = _reject(
        data,
        data["volume"].notna() & (data["volume"] < 0),
        issues,
        "NEGATIVE_VOLUME",
        "Negative traded volume",
    )

    duplicated = data["trade_date"].duplicated(keep="last")
    for trade_date in data.loc[duplicated, "trade_date"]:
        issues.append(
            ValidationIssue(
                trade_date, Severity.WARNING, "DUPLICATE_DATE", "Duplicate bar; kept the last one"
            )
        )
    data = data.loc[~duplicated].sort_values("trade_date").reset_index(drop=True)

    # 2. Suspicious but possible -> kept and flagged.
    low_bound = data["low"] * (1 - rules.ohlc_tolerance)
    high_bound = data["high"] * (1 + rules.ohlc_tolerance)
    outside = ~data["open"].between(low_bound, high_bound) | ~data["close"].between(
        low_bound, high_bound
    )
    for trade_date in data.loc[outside, "trade_date"]:
        issues.append(
            ValidationIssue(
                trade_date,
                Severity.WARNING,
                "OHLC_INCONSISTENT",
                "Open or close lies outside the day's high-low range",
            )
        )

    bad_adjusted = data["adj_close"].notna() & (data["adj_close"] <= 0)
    for trade_date in data.loc[bad_adjusted, "trade_date"]:
        issues.append(
            ValidationIssue(
                trade_date,
                Severity.WARNING,
                "ADJ_CLOSE_INVALID",
                "Adjusted close is not positive; stored as unknown",
            )
        )
    data.loc[bad_adjusted, "adj_close"] = np.nan

    if rules.expect_volume:
        zero_volume = data["volume"].notna() & (data["volume"] == 0)
        for trade_date in data.loc[zero_volume, "trade_date"]:
            issues.append(
                ValidationIssue(
                    trade_date, Severity.WARNING, "ZERO_VOLUME", "No shares traded on this day"
                )
            )

    issues.extend(_abnormal_moves(data, rules))
    issues.extend(_stale_runs(data, rules))

    # 3. Gaps against the trading calendar.
    missing: list[date] = []
    if expected_dates is not None and not data.empty:
        first, last = data["trade_date"].iloc[0], data["trade_date"].iloc[-1]
        present = set(data["trade_date"])
        missing = sorted(d for d in expected_dates if first <= d <= last and d not in present)
        if missing:
            note = " (weekday calendar: may include exchange holidays)" * (
                calendar_source == "weekdays"
            )
            issues.append(
                ValidationIssue(
                    None,
                    Severity.WARNING,
                    "MISSING_DATES",
                    f"{len(missing)} expected trading day(s) have no bar{note}",
                )
            )

    return ValidationReport(
        rows_received=rows_received,
        accepted=data,
        issues=issues,
        missing_dates=missing,
        calendar_source=calendar_source,
    )


def _abnormal_moves(data: pd.DataFrame, rules: ValidationRules) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if len(data) < 2:
        return issues
    raw_move = data["close"].pct_change()
    adjusted_move = data["adj_close"].pct_change()
    for i in np.flatnonzero(raw_move.abs().to_numpy() > rules.max_daily_move):
        row = data.iloc[i]
        move = raw_move.iloc[i]
        if pd.notna(row["split_ratio"]):
            issues.append(
                ValidationIssue(
                    row["trade_date"],
                    Severity.INFO,
                    "MOVE_EXPLAINED_BY_SPLIT",
                    f"Raw close moved {move:+.1%} on a split ex-date "
                    f"(ratio {row['split_ratio']:g})",
                )
            )
        elif pd.notna(adjusted_move.iloc[i]) and abs(adjusted_move.iloc[i]) <= rules.max_daily_move:
            issues.append(
                ValidationIssue(
                    row["trade_date"],
                    Severity.INFO,
                    "MOVE_EXPLAINED_BY_ADJUSTMENT",
                    f"Raw close moved {move:+.1%}, adjusted close only "
                    f"{adjusted_move.iloc[i]:+.1%} (corporate action)",
                )
            )
        else:
            issues.append(
                ValidationIssue(
                    row["trade_date"],
                    Severity.WARNING,
                    "ABNORMAL_MOVE",
                    f"Close moved {move:+.1%} in one day "
                    f"(threshold {rules.max_daily_move:.0%}); verify before relying on it",
                )
            )
    return issues


def _stale_runs(data: pd.DataFrame, rules: ValidationRules) -> list[ValidationIssue]:
    """Flag runs of identical closes: usually a feed that stopped updating, not a real market."""
    issues: list[ValidationIssue] = []
    if data.empty:
        return issues
    closes = data["close"].to_numpy()
    run_start = 0
    for i in range(1, len(closes) + 1):
        if i == len(closes) or closes[i] != closes[run_start]:
            run_length = i - run_start
            if run_length >= rules.stale_run_days:
                issues.append(
                    ValidationIssue(
                        data["trade_date"].iloc[i - 1],
                        Severity.WARNING,
                        "STALE_PRICE_RUN",
                        f"Close unchanged for {run_length} consecutive bars",
                    )
                )
            run_start = i
    return issues
