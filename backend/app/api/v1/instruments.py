"""Instrument search, registration, price history, sync and data-quality endpoints.

Symbols contain characters such as ^ and &; clients must URL-encode them
(`^NSEI` -> `%5ENSEI`, `M&M.NS` -> `M%26M.NS`).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import PRICE_UPDATE, AdminUser, CurrentUser, DbSession, MarketService
from app.api.v1.converters import freshness_out, sync_run_out
from app.models.enums import Exchange, InstrumentType
from app.repositories import market_repository as repo
from app.schemas.market import (
    DataStatusResponse,
    InstrumentCreate,
    InstrumentListItem,
    InstrumentOut,
    InstrumentSearchResponse,
    PriceBar,
    PriceHistoryResponse,
    SourceCoverageOut,
    SyncRequest,
    SyncRunOut,
)
from app.services.instrument_service import register_instrument

router = APIRouter(prefix="/instruments", tags=["instruments"])


@router.get("", response_model=InstrumentSearchResponse, summary="Search instruments")
def search(
    db: DbSession,
    market: MarketService,
    q: Annotated[str | None, Query(max_length=100, description="Symbol or name")] = None,
    exchange: Exchange | None = None,
    instrument_type: InstrumentType | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InstrumentSearchResponse:
    items, total = repo.search_instruments(
        db, q, exchange=exchange, instrument_type=instrument_type, limit=limit, offset=offset
    )
    source = market.resolve_source(None)
    latest = repo.latest_trade_dates(db, [i.id for i in items], source)
    return InstrumentSearchResponse(
        items=[
            InstrumentListItem.model_validate(
                {
                    **InstrumentOut.model_validate(i).model_dump(),
                    "latest_trade_date": latest.get(i.id),
                }
            )
            for i in items
        ],
        total=total,
        limit=limit,
        offset=offset,
        source=source,
    )


@router.post(
    "",
    response_model=InstrumentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register an NSE/BSE symbol not in the default universe (ADMIN)",
)
def create(
    body: InstrumentCreate, _admin: AdminUser, db: DbSession, market: MarketService
) -> InstrumentOut:
    # ADMIN only: the list is shared, so a wrong name or sector would reach every user's risk page.
    instrument = register_instrument(
        db,
        market,
        symbol=body.symbol,
        name=body.name,
        sector=body.sector,
        industry=body.industry,
        sync_history=body.sync_history,
    )
    return InstrumentOut.model_validate(instrument)


@router.get("/{symbol}", response_model=InstrumentOut, summary="Instrument details")
def detail(symbol: str, market: MarketService) -> InstrumentOut:
    return InstrumentOut.model_validate(market.get_instrument(symbol))


@router.get(
    "/{symbol}/prices",
    response_model=PriceHistoryResponse,
    summary="Stored daily OHLCV history",
)
def prices(
    symbol: str,
    market: MarketService,
    source: Annotated[str | None, Query(description="Provider name; default from settings")] = None,
    start: date | None = None,
    end: date | None = None,
) -> PriceHistoryResponse:
    history = market.price_history(symbol, source=source, start=start, end=end)
    provider = market.registry.get(history.source)
    return PriceHistoryResponse(
        symbol=history.instrument.symbol,
        name=history.instrument.name,
        source=history.source,
        provider_label=provider.info.label,
        is_synthetic=history.is_synthetic,
        disclaimer=provider.info.disclaimer,
        start=start,
        end=end,
        count=len(history.bars),
        served_from_cache=history.served_from_cache,
        freshness=freshness_out(history.freshness),
        bars=[PriceBar.model_validate(bar) for bar in history.bars],
    )


@router.post(
    "/{symbol}/sync",
    dependencies=[PRICE_UPDATE],
    response_model=SyncRunOut,
    summary="Fetch, validate and store prices from a provider (synchronous)",
)
def sync(
    symbol: str, market: MarketService, user: CurrentUser, body: SyncRequest | None = None
) -> SyncRunOut:
    request = body or SyncRequest()
    run = market.sync_instrument(
        symbol,
        provider_name=request.provider,
        start=request.start,
        end=request.end,
        user_id=user.id,
    )
    return sync_run_out(run, symbol.upper())


@router.get(
    "/{symbol}/data-status",
    response_model=DataStatusResponse,
    summary="Freshness, coverage, quality report and recent sync runs",
)
def data_status(
    symbol: str, market: MarketService, source: str | None = None
) -> DataStatusResponse:
    result = market.data_status(symbol, source=source)
    return DataStatusResponse(
        symbol=result.instrument.symbol,
        source=result.source,
        is_synthetic=result.is_synthetic,
        freshness=freshness_out(result.freshness),
        coverage=[SourceCoverageOut(**vars(c)) for c in result.coverage],
        quality=result.quality,
        recent_runs=[sync_run_out(run, sym) for run, sym in result.recent_runs],
    )
