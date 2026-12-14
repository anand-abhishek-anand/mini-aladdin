"""Response models for reports and the dashboard. Money is a JSON string, as everywhere."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

ReportFormat = Literal["pdf", "xlsx", "csv"]


class ReportSection(BaseModel):
    key: str
    title: str
    included: bool
    detail: str
    created_at: datetime | None = None  # of the saved run
    outdated: bool = False  # the ledger changed after the run
    link: str  # where to look at it, or run it


class ReportContents(BaseModel):
    portfolio_id: uuid.UUID
    portfolio_name: str
    sections: list[ReportSection]


class DashboardVaR(BaseModel):
    amount: Decimal
    share: float
    confidence: float
    horizon_days: int
    created_at: datetime
    outdated: bool


class DashboardPortfolio(BaseModel):
    id: uuid.UUID
    name: str
    transactions: int
    holdings: int
    total_value: Decimal | None  # None: a holding has no price
    cash: Decimal
    net_contributions: Decimal
    total_pnl: Decimal | None
    price_date: date | None
    benchmark_name: str | None
    since: date | None = None
    return_since_start: float | None = None  # time-weighted
    benchmark_return: float | None = None
    trend: list[float] = []  # total value, thinned, ending today
    var: DashboardVaR | None = None
    warnings: list[str]


class DashboardTotals(BaseModel):
    total_value: Decimal | None  # None when any portfolio cannot be valued
    cash: Decimal
    net_contributions: Decimal
    total_pnl: Decimal | None
    unvalued: list[str]


class Dashboard(BaseModel):
    totals: DashboardTotals
    portfolios: list[DashboardPortfolio]
