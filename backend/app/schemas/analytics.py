"""Response models for valuation and performance analytics.

Two kinds of numbers travel here, deliberately in two formats:
* **Money** (values, cash, P&L) is `Decimal`, sent as a JSON string, like the ledger.
* **Statistics** (returns, volatility, ratios) are floats, sent as JSON numbers. They are
  estimates; their statistical uncertainty dwarfs any float rounding.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

MetricKind = Literal["percent", "ratio"]


class MetricOut(BaseModel):
    key: str
    label: str
    value: float | None
    kind: MetricKind
    annualised: bool
    # Why `value` is null, e.g. "Volatility needs 20 observations, but only 6 available".
    unavailable_reason: str | None = None
    description: str


class DrawdownOut(BaseModel):
    depth: float
    peak: date | None
    trough: date
    recovered: date | None


class SeriesPoint(BaseModel):
    date: date
    total_value: Decimal | None
    cash: Decimal
    market_value: Decimal | None
    net_contributions: Decimal
    external_flow: Decimal
    daily_return: float | None
    log_return: float | None
    cumulative_return: float | None  # time-weighted, from the window start
    benchmark_cumulative_return: float | None
    drawdown: float | None
    rolling_volatility: float | None
    rolling_sharpe: float | None
    is_complete: bool


class PeriodReturnOut(BaseModel):
    period: str
    start: date
    end: date
    portfolio: float
    benchmark: float | None
    observations: int
    partial: bool


class ContributionOut(BaseModel):
    symbol: str
    name: str
    sector: str | None
    pnl: Decimal  # rupees earned in the window (price moves, dividends, minus charges)
    contribution: float  # sum over days of (instrument P&L / capital at start of day)


class AllocationSlice(BaseModel):
    label: str
    value: Decimal
    weight: float


class Allocation(BaseModel):
    as_of: date
    by_asset_class: list[AllocationSlice]
    by_sector: list[AllocationSlice]
    by_holding: list[AllocationSlice]


class Assumptions(BaseModel):
    risk_free_rate_annual: float
    periods_per_year: int
    min_observations: int
    rolling_window: int
    max_stale_days: int
    calendar: str
    notes: list[str]


class PerformanceReport(BaseModel):
    portfolio_id: uuid.UUID
    price_source: str
    prices_synthetic: bool
    benchmark_code: str | None
    benchmark_name: str | None
    start: date
    end: date
    observations: int
    start_value: Decimal
    end_value: Decimal | None
    net_external_flows: Decimal  # deposits - withdrawals inside the window
    investment_gain: Decimal | None  # end - start - flows: what the investments earned
    metrics: list[MetricOut]
    max_drawdown: DrawdownOut | None
    series: list[SeriesPoint]
    monthly_returns: list[PeriodReturnOut]
    annual_returns: list[PeriodReturnOut]
    contributions: list[ContributionOut]
    contribution_residual: float | None  # TWR minus summed contributions (compounding effect)
    allocation: Allocation | None
    warnings: list[str]
    assumptions: Assumptions


class CorrelationReport(BaseModel):
    portfolio_id: uuid.UUID
    price_source: str
    symbols: list[str]
    start: date | None
    end: date | None
    observations: int
    correlation: list[list[float]]
    covariance: list[list[float]]  # annualised
    volatility: list[float]  # annualised, per symbol
    excluded: list[str]  # held symbols with too little price history
    notes: list[str]


class SnapshotRebuild(BaseModel):
    portfolio_id: uuid.UUID
    price_source: str
    snapshots: int
    first_date: date | None
    last_date: date | None
    incomplete_days: int
