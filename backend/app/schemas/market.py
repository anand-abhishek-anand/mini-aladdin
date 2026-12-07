"""Request/response models for the market-data API."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.engines.market_data.freshness import FreshnessStatus
from app.models.enums import Exchange, InstrumentType, SyncStatus, SyncTrigger


class FreshnessOut(BaseModel):
    status: FreshnessStatus
    latest_trade_date: date | None
    expected_trade_date: date
    lag_weekdays: int | None
    last_synced_at: datetime | None
    message: str


class InstrumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    exchange: Exchange
    name: str
    isin: str | None
    instrument_type: InstrumentType
    sector: str | None
    industry: str | None
    currency: str
    data_provider: str | None
    last_synced_at: datetime | None


class InstrumentListItem(InstrumentOut):
    latest_trade_date: date | None = Field(
        description="Latest stored bar from the default provider"
    )


class InstrumentSearchResponse(BaseModel):
    items: list[InstrumentListItem]
    total: int
    limit: int
    offset: int
    source: str


class InstrumentCreate(BaseModel):
    symbol: str = Field(min_length=2, max_length=32, examples=["IRCTC.NS"])
    name: str = Field(min_length=1, max_length=200, examples=["Indian Railway Catering"])
    sector: str | None = Field(default=None, max_length=100)
    industry: str | None = Field(default=None, max_length=150)
    sync_history: bool = True


class PriceBar(BaseModel):
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    adj_close: float | None
    volume: int | None


class PriceHistoryResponse(BaseModel):
    symbol: str
    name: str
    source: str
    provider_label: str
    is_synthetic: bool
    disclaimer: str
    start: date | None
    end: date | None
    count: int
    served_from_cache: bool
    freshness: FreshnessOut
    bars: list[PriceBar]


class SyncRequest(BaseModel):
    provider: str | None = Field(default=None, examples=["yfinance", "demo"])
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def _check_range(self) -> SyncRequest:
        if self.start and self.end and self.start > self.end:
            raise ValueError("start must be on or before end")
        return self


class SyncRunOut(BaseModel):
    id: int
    symbol: str
    provider: str
    trigger: SyncTrigger
    status: SyncStatus
    requested_start: date
    requested_end: date
    rows_received: int
    rows_inserted: int
    rows_updated: int
    rows_rejected: int
    issues: dict[str, Any]
    error_code: str | None
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None


class SourceCoverageOut(BaseModel):
    source: str
    is_synthetic: bool
    bar_count: int
    first_date: date
    last_date: date


class DataStatusResponse(BaseModel):
    symbol: str
    source: str
    is_synthetic: bool
    freshness: FreshnessOut
    coverage: list[SourceCoverageOut]
    quality: dict[str, Any]
    recent_runs: list[SyncRunOut]


class ProviderOut(BaseModel):
    name: str
    label: str
    is_synthetic: bool
    description: str
    disclaimer: str
    is_default: bool


class BenchmarkOut(BaseModel):
    code: str
    name: str
    symbol: str
    description: str | None


class JobAccepted(BaseModel):
    task_id: str
    status: str = "QUEUED"


class JobStatus(BaseModel):
    task_id: str
    state: str
    result: dict[str, Any] | None = None
