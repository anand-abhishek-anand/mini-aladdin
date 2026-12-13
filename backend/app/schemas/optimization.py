"""Request and response models for portfolio optimisation (Milestone 8).

Weights, returns and volatilities are fractions (0.25 = 25%) of the *invested* part: cash stays
as it is. Money is `Decimal`, sent as a JSON string.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class OptimizationRequest(BaseModel):
    symbols: list[str] = Field(default=[], max_length=40)  # stocks to consider besides holdings
    max_weight: float = Field(default=1.0, gt=0, le=1)
    min_weight: float = Field(default=0.0, ge=0, lt=1)
    max_sector: float | None = Field(default=None, gt=0, le=1)
    max_turnover: float | None = Field(default=None, ge=0, le=1)  # one-way
    window_days: Literal[252, 504, 756] = 504
    risk_free_rate: float | None = Field(default=None, ge=-0.05, le=0.5)
    # Cost per rupee bought or sold. Delivery trades pay 0.1% securities transaction tax on each
    # side, plus stamp duty, exchange charges and the bid-ask spread.
    cost_rate: float = Field(default=0.0015, ge=0, le=0.05)
    price_source: str | None = None


class CandidateOut(BaseModel):
    symbol: str
    name: str
    sector: str | None


class HeldOut(CandidateOut):
    weight: float
    market_value: Decimal


class UniverseOut(BaseModel):
    as_of: date
    invested_value: Decimal
    cash: Decimal
    holdings: list[HeldOut]
    candidates: list[CandidateOut]


class AssetOut(CandidateOut):
    held: bool
    current_weight: float
    expected_return: float  # shrunk: what the optimiser uses
    sample_return: float  # plain history
    return_error: float  # standard error of the plain history
    volatility: float


class PositionOut(BaseModel):
    symbol: str
    weight: float
    change: float
    trade_amount: Decimal  # + buy, - sell
    risk_share: float


class PortfolioOut(BaseModel):
    method: str  # CURRENT or an OptimizationMethod
    label: str
    description: str
    available: bool = True
    reason: str | None = None  # why there is no such portfolio
    adjusted: bool = False  # the limits moved it away from its textbook definition
    expected_return: float | None = None
    volatility: float | None = None
    sharpe: float | None = None
    effective_holdings: float | None = None
    turnover: float | None = None
    traded_amount: Decimal | None = None
    cost_amount: Decimal | None = None
    positions: list[PositionOut] = []


class FrontierPoint(BaseModel):
    volatility: float
    expected_return: float


class StrategyOut(BaseModel):
    method: str  # CURRENT, BENCHMARK or an OptimizationMethod
    label: str
    annual_return: float
    volatility: float
    sharpe: float | None
    sharpe_error: float | None
    max_drawdown: float
    average_turnover: float | None  # per rebalance, one-way
    total_cost: float | None
    promised_return: float | None  # average estimate at the rebalances
    promised_volatility: float | None
    relaxed_turnover: int = 0
    fallbacks: int = 0


class BacktestOut(BaseModel):
    available: bool
    reason: str | None = None
    start: date | None = None
    end: date | None = None
    days: int = 0
    rebalances: int = 0
    rebalance_days: int = 63
    strategies: list[StrategyOut] = []
    curve_dates: list[date] = []
    curves: dict[str, list[float]] = {}  # value of 1 rupee on curve_dates


class OptimizationReport(BaseModel):
    portfolio_id: uuid.UUID
    run_group: uuid.UUID
    created_at: datetime
    price_source: str
    prices_synthetic: bool
    as_of: date
    invested_value: Decimal
    cash: Decimal
    request: OptimizationRequest
    risk_free_rate: float
    data_start: date
    data_end: date
    observations: int
    mean_shrinkage: float
    covariance_shrinkage: float
    assets: list[AssetOut]
    current: PortfolioOut
    portfolios: list[PortfolioOut]
    frontier: list[FrontierPoint]
    backtest: BacktestOut
    warnings: list[str]
    assumptions: list[str]
    limitations: list[str]


class OptimizationRunSummary(BaseModel):
    run_group: uuid.UUID
    created_at: datetime
    stocks: int
    headline: str
