"""Request and response models for the risk engine (Milestone 5).

As in analytics: money (rupee VaR, stress P&L) is `Decimal`, sent as a JSON string; statistics
(VaR as a fraction of value, volatility, shares) are floats. Every result carries what it rests
on: model, confidence, horizon, data period, assumptions and limitations.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.engines.risk.stress import MAX_SHOCK, MIN_SHOCK
from app.models.enums import RiskAnalysisType

Method = Literal["historical", "parametric", "monte_carlo"]
DistributionName = Literal["normal", "student_t"]


# --- VaR ----------------------------------------------------------------------------------


class VaRRequest(BaseModel):
    confidence_levels: list[float] = Field(default=[0.90, 0.95, 0.99], min_length=1, max_length=5)
    horizon_days: int = Field(default=1, ge=1, le=20)
    lookback_days: int | None = Field(default=None, ge=90, le=3650)
    simulations: int | None = Field(default=None, ge=1_000, le=200_000)
    # Fixed seed = reproducible Monte Carlo. Left empty, one is drawn and stored with the run.
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    distribution: DistributionName = "normal"
    degrees_of_freedom: int = Field(default=5, ge=3, le=30)
    include_mean: bool = False
    price_source: str | None = None

    @field_validator("confidence_levels")
    @classmethod
    def _levels(cls, levels: list[float]) -> list[float]:
        for level in levels:
            if not 0.8 <= level <= 0.999:
                raise ValueError("confidence levels must be between 0.80 and 0.999")
        return sorted(set(levels))


class VaREstimate(BaseModel):
    confidence: float
    var: float  # fraction of total portfolio value, positive = loss
    var_amount: Decimal
    cvar: float
    cvar_amount: Decimal
    tail_count: int  # outcomes CVaR averages over (0 for the closed-form model)
    sampling_band_amount: Decimal | None = None  # Monte Carlo only: +/- from sampling error
    statement: str  # the plain-language reading of this number


class HistogramBin(BaseModel):
    start: float  # portfolio return over the horizon
    end: float
    count: int


class MethodResult(BaseModel):
    run_id: uuid.UUID
    method: Method
    model: str
    observations: int
    estimates: list[VaREstimate]
    worst_loss_in_sample: float | None = None
    distribution: list[HistogramBin] = []
    parameters: dict[str, Any] = {}
    assumptions: list[str]
    limitations: list[str]


class AssetRiskOut(BaseModel):
    instrument_id: int
    symbol: str
    name: str
    sector: str | None
    market_value: Decimal
    weight: float  # of total value, including cash
    volatility: float  # annualised
    beta: float | None  # to the benchmark index; None without enough benchmark history
    marginal_contribution: float  # daily: d sigma_p / d w_i
    risk_share: float  # share of portfolio volatility; sums to 1
    component_var_amount: Decimal  # sums to the parametric VaR
    standalone_var_amount: Decimal  # VaR of this position held on its own
    observations: int


class ConcentrationOut(BaseModel):
    hhi: float
    effective_holdings: float
    top_holding_weight: float
    top_five_weight: float
    sector_weights: dict[str, float]
    sector_hhi: float
    flags: list[str]


class DownsideOut(BaseModel):
    semi_deviation: float  # annualised
    worst_day: float
    worst_day_date: str
    worst_window: float
    worst_window_end: str
    share_of_down_days: float


class DecompositionOut(BaseModel):
    run_id: uuid.UUID
    confidence: float
    volatility: float  # annualised portfolio volatility
    daily_sigma: float
    diversification_ratio: float
    diversified_var_amount: Decimal
    undiversified_var_amount: Decimal  # if every pair were perfectly correlated
    average_correlation: float | None
    assets: list[AssetRiskOut]
    concentration: ConcentrationOut
    downside: DownsideOut
    assumptions: list[str]
    limitations: list[str]


class RiskReport(BaseModel):
    portfolio_id: uuid.UUID
    run_group: uuid.UUID
    created_at: datetime
    price_source: str
    prices_synthetic: bool
    as_of: date  # valuation date of the holdings
    total_value: Decimal
    cash: Decimal
    invested_value: Decimal
    data_start: date
    data_end: date
    observations: int
    horizon_days: int
    lookback_days: int
    confidence_levels: list[float]
    methods: list[MethodResult]
    decomposition: DecompositionOut
    warnings: list[str]
    notes: list[str]


# --- stress ---------------------------------------------------------------------------------


class CustomScenario(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    market_shock: float | None = Field(default=None, ge=MIN_SHOCK, le=MAX_SHOCK)
    sector_shocks: dict[str, float] = {}
    symbol_shocks: dict[str, float] = {}
    beta_scaled: bool = True

    @field_validator("sector_shocks", "symbol_shocks")
    @classmethod
    def _range(cls, shocks: dict[str, float]) -> dict[str, float]:
        for key, shock in shocks.items():
            if not MIN_SHOCK <= shock <= MAX_SHOCK:
                raise ValueError(f"shock for {key} must be between -100% and +500%")
        return shocks


class StressRequest(BaseModel):
    # Built-in scenario keys to run; empty runs the whole library.
    scenario_keys: list[str] = []
    custom: list[CustomScenario] = Field(default=[], max_length=10)
    horizon_days: int = Field(default=1, ge=1, le=20)  # for the historical replay
    lookback_days: int | None = Field(default=None, ge=90, le=3650)
    price_source: str | None = None


class ScenarioOut(BaseModel):
    key: str
    name: str
    description: str
    kind: Literal["price", "historical", "risk_model"]
    market_shock: float | None = None
    sector_shocks: dict[str, float] = {}
    symbol_shocks: dict[str, float] = {}
    beta_scaled: bool = True
    illustrative: bool = False


class ScenarioLibrary(BaseModel):
    scenarios: list[ScenarioOut]
    sectors: list[str]  # sectors of the current holdings, for the custom builder
    symbols: list[str]
    all_sectors: list[str]  # every sector in the instrument master


class StressLineOut(BaseModel):
    symbol: str
    sector: str | None
    value_before: Decimal
    shock: float
    rule: str
    pnl: Decimal
    value_after: Decimal


class StressResultOut(BaseModel):
    scenario: ScenarioOut
    total_value_before: Decimal
    pnl: Decimal
    pnl_pct: float
    total_value_after: Decimal
    lines: list[StressLineOut]
    notes: list[str]


class ModelStressOut(BaseModel):
    key: str
    name: str
    description: str
    confidence: float
    horizon_days: int
    base_var_amount: Decimal
    stressed_var_amount: Decimal
    change_pct: float


class StressReport(BaseModel):
    run_id: uuid.UUID
    portfolio_id: uuid.UUID
    created_at: datetime
    price_source: str
    prices_synthetic: bool
    as_of: date
    total_value: Decimal
    cash: Decimal
    results: list[StressResultOut]
    risk_model_stresses: list[ModelStressOut]
    unavailable: list[str]  # scenarios that could not be run, with the reason
    warnings: list[str]
    assumptions: list[str]
    limitations: list[str]


# --- stored runs ----------------------------------------------------------------------------


class RiskRunSummary(BaseModel):
    id: uuid.UUID
    analysis_type: RiskAnalysisType
    model: str
    confidence_level: float | None
    horizon_days: int | None
    data_start: date | None
    data_end: date | None
    created_at: datetime
    headline: str


class RiskRunOut(RiskRunSummary):
    parameters: dict[str, Any]
    result: dict[str, Any]
    assumptions: list[str]
    limitations: list[str]
    status: str
    error_message: str | None
