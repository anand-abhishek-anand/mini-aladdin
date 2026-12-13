"""Stored results: valuation snapshots, risk runs, optimisation runs, ML model metadata.

Every run is stored with its parameters, data window, assumptions and limitations, so any
number shown in the UI or a report can be traced back and reproduced.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, TimestampMixin, enum_column, json_default
from app.models.enums import (
    MLModelStatus,
    MLTask,
    OptimizationMethod,
    RiskAnalysisType,
    RunStatus,
)

MONEY = Numeric(20, 4)
RATIO = Numeric(18, 10)


class PortfolioSnapshot(CreatedAtMixin, Base):
    __tablename__ = "portfolio_snapshots"
    __table_args__ = (UniqueConstraint("portfolio_id", "snapshot_date"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    snapshot_date: Mapped[date]
    market_value: Mapped[Decimal] = mapped_column(MONEY)  # holdings at close prices
    cash_balance: Mapped[Decimal] = mapped_column(MONEY)
    total_value: Mapped[Decimal] = mapped_column(MONEY)
    net_external_flow: Mapped[Decimal] = mapped_column(
        MONEY, default=Decimal(0), server_default="0"
    )  # deposits - withdrawals on this date (needed for time-weighted return)
    invested_capital: Mapped[Decimal] = mapped_column(MONEY)  # cumulative net external flows
    is_complete: Mapped[bool] = mapped_column(default=True, server_default=true())
    price_source: Mapped[str | None] = mapped_column(String(50))
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=json_default, server_default="{}"
    )


class RiskAnalysisResult(CreatedAtMixin, Base):
    __tablename__ = "risk_analysis_results"
    __table_args__ = (
        CheckConstraint(
            "confidence_level IS NULL OR (confidence_level > 0 AND confidence_level < 1)",
            name="confidence_in_unit_interval",
        ),
        CheckConstraint("horizon_days IS NULL OR horizon_days > 0", name="horizon_positive"),
        Index("ix_risk_analysis_results_portfolio_created", "portfolio_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    analysis_type: Mapped[RiskAnalysisType] = mapped_column(
        enum_column(RiskAnalysisType, "risk_analysis_type", 32)
    )
    model: Mapped[str] = mapped_column(String(100))
    confidence_level: Mapped[Decimal | None] = mapped_column(Numeric(6, 5))
    horizon_days: Mapped[int | None]
    data_start: Mapped[date | None]
    data_end: Mapped[date | None]
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    assumptions: Mapped[list[str]] = mapped_column(JSONB, default=list)
    limitations: Mapped[list[str]] = mapped_column(JSONB, default=list)
    status: Mapped[RunStatus] = mapped_column(enum_column(RunStatus, "risk_run_status", 16))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class OptimizationResult(CreatedAtMixin, Base):
    __tablename__ = "optimization_results"
    __table_args__ = (
        Index("ix_optimization_results_portfolio_created", "portfolio_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    portfolio_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"))
    # One run compares several methods: one row each, sharing this id.
    run_group: Mapped[uuid.UUID] = mapped_column(index=True)
    method: Mapped[OptimizationMethod] = mapped_column(
        enum_column(OptimizationMethod, "optimization_method", 32)
    )
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    weights: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    expected_return: Mapped[Decimal | None] = mapped_column(RATIO)  # annualised, an estimate
    expected_volatility: Mapped[Decimal | None] = mapped_column(RATIO)
    sharpe_ratio: Mapped[Decimal | None] = mapped_column(RATIO)
    data_start: Mapped[date | None]
    data_end: Mapped[date | None]
    status: Mapped[RunStatus] = mapped_column(enum_column(RunStatus, "opt_run_status", 16))
    # The whole run as returned by the API, on its EQUAL_WEIGHT row only.
    report: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class MLModel(TimestampMixin, Base):
    __tablename__ = "ml_models"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        CheckConstraint("version > 0", name="version_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[int]
    task: Mapped[MLTask] = mapped_column(enum_column(MLTask, "ml_task", 32))
    algorithm: Mapped[str] = mapped_column(String(100))
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    model_uri: Mapped[str | None] = mapped_column(String(500))
    features: Mapped[list[str]] = mapped_column(JSONB, default=list)
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    train_start: Mapped[date | None]
    train_end: Mapped[date | None]
    test_end: Mapped[date | None]
    status: Mapped[MLModelStatus] = mapped_column(
        enum_column(MLModelStatus, "ml_model_status", 16),
        default=MLModelStatus.TRAINED,
        server_default="TRAINED",
    )
    description: Mapped[str | None] = mapped_column(Text)
    deployed_at: Mapped[datetime | None]


class MLPrediction(CreatedAtMixin, Base):
    """One forecast: a model's output for one stock, made from features at `as_of_date`.

    Only DEPLOYED models write predictions. `details` keeps what is needed to read the number,
    e.g. the stock's current volatility next to a volatility forecast.
    """

    __tablename__ = "ml_predictions"
    __table_args__ = (
        UniqueConstraint("model_id", "instrument_id", "as_of_date"),
        CheckConstraint("horizon_days > 0", name="horizon_positive"),
        Index("ix_ml_predictions_as_of_date", "as_of_date"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ml_models.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    as_of_date: Mapped[date]
    horizon_days: Mapped[int]
    prediction: Mapped[float]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=json_default)
    # SHAP values behind this forecast (base, output, per-feature value/shap/percentile).
    # NULL only for forecasts stored before Milestone 7.
    explanation: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
