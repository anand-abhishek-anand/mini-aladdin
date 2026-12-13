"""Import every model here so `Base.metadata` knows all tables (Alembic relies on this)."""

from app.models.analytics import (
    MLModel,
    MLPrediction,
    OptimizationResult,
    PortfolioSnapshot,
    RiskAnalysisResult,
)
from app.models.assistant import (
    ApiToken,
    ChatMessage,
    Conversation,
    Document,
    DocumentChunk,
)
from app.models.audit import AuditLog
from app.models.auth import RefreshToken
from app.models.base import Base
from app.models.market import Benchmark, DailyPrice, DataSyncRun, Instrument
from app.models.portfolio import CashLedgerEntry, Holding, Portfolio, Transaction
from app.models.user import User

__all__ = [
    "ApiToken",
    "AuditLog",
    "Base",
    "Benchmark",
    "CashLedgerEntry",
    "ChatMessage",
    "Conversation",
    "DailyPrice",
    "DataSyncRun",
    "Document",
    "DocumentChunk",
    "Holding",
    "Instrument",
    "MLModel",
    "MLPrediction",
    "OptimizationResult",
    "Portfolio",
    "PortfolioSnapshot",
    "RefreshToken",
    "RiskAnalysisResult",
    "Transaction",
    "User",
]
