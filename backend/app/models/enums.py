"""Enumerations shared by models, schemas and services (one definition, no drift)."""

from enum import StrEnum


class UserRole(StrEnum):
    USER = "USER"
    ADMIN = "ADMIN"


class PortfolioStatus(StrEnum):
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    INDEX = "INDEX"


class InstrumentType(StrEnum):
    EQUITY = "EQUITY"
    ETF = "ETF"
    INDEX = "INDEX"
    MUTUAL_FUND = "MUTUAL_FUND"


class TransactionType(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    DIVIDEND = "DIVIDEND"
    SPLIT_ADJUSTMENT = "SPLIT_ADJUSTMENT"


class TransactionStatus(StrEnum):
    ACTIVE = "ACTIVE"
    REVERSED = "REVERSED"


class CashEntryType(StrEnum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    TRADE_PRINCIPAL = "TRADE_PRINCIPAL"
    FEE = "FEE"
    TAX = "TAX"
    DIVIDEND = "DIVIDEND"
    REVERSAL = "REVERSAL"


class RiskAnalysisType(StrEnum):
    HISTORICAL_VAR = "HISTORICAL_VAR"
    PARAMETRIC_VAR = "PARAMETRIC_VAR"
    MONTE_CARLO_VAR = "MONTE_CARLO_VAR"
    STRESS_TEST = "STRESS_TEST"
    RISK_DECOMPOSITION = "RISK_DECOMPOSITION"


class OptimizationMethod(StrEnum):
    EQUAL_WEIGHT = "EQUAL_WEIGHT"
    MIN_VARIANCE = "MIN_VARIANCE"
    MEAN_VARIANCE = "MEAN_VARIANCE"
    MAX_SHARPE = "MAX_SHARPE"
    RISK_PARITY = "RISK_PARITY"


class RunStatus(StrEnum):
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class MLTask(StrEnum):
    VOLATILITY_FORECAST = "VOLATILITY_FORECAST"
    REGIME_DETECTION = "REGIME_DETECTION"
    DOWNSIDE_RISK = "DOWNSIDE_RISK"
    ANOMALY_DETECTION = "ANOMALY_DETECTION"
    RETURN_FORECAST = "RETURN_FORECAST"


class MLModelStatus(StrEnum):
    TRAINED = "TRAINED"
    VALIDATED = "VALIDATED"
    DEPLOYED = "DEPLOYED"
    RETIRED = "RETIRED"


class SyncStatus(StrEnum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class SyncTrigger(StrEnum):
    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"
    REGISTRATION = "REGISTRATION"


class MessageRole(StrEnum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"
