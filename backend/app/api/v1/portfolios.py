"""Portfolio, transaction and holdings endpoints. Every route is scoped to the signed-in user.

Routers stay thin: parse input, call one service method, shape the output.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import AppSettings, CurrentUser, DbSession
from app.models import Portfolio, Transaction
from app.models.enums import TransactionType
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.repositories import market_repository as market_repo
from app.repositories import portfolio_repository as repo
from app.schemas.portfolio import (
    CashEntryOut,
    PortfolioCreate,
    PortfolioOut,
    PortfolioSummary,
    PortfolioUpdate,
    ReconcileReport,
    TransactionCreate,
    TransactionOut,
    TransactionPage,
    TransactionResult,
    TransactionReverse,
)
from app.services.portfolio_service import PortfolioService

router = APIRouter(prefix="/portfolios", tags=["portfolios"])


def get_portfolio_service(
    db: DbSession,
    settings: AppSettings,
    user: CurrentUser,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
) -> PortfolioService:
    return PortfolioService(db, settings, registry, user)


Service = Annotated[PortfolioService, Depends(get_portfolio_service)]


def portfolio_out(portfolio: Portfolio, transaction_count: int) -> PortfolioOut:
    return PortfolioOut(
        id=portfolio.id,
        name=portfolio.name,
        description=portfolio.description,
        base_currency=portfolio.base_currency,
        benchmark_code=portfolio.benchmark.code if portfolio.benchmark else None,
        status=portfolio.status,
        inception_date=portfolio.inception_date,
        created_at=portfolio.created_at,
        transaction_count=transaction_count,
    )


def transaction_out(txn: Transaction) -> TransactionOut:
    return TransactionOut(
        id=txn.id,
        sequence=txn.sequence,
        txn_type=txn.txn_type,
        trade_date=txn.trade_date,
        settlement_date=txn.settlement_date,
        symbol=txn.instrument.symbol if txn.instrument else None,
        instrument_name=txn.instrument.name if txn.instrument else None,
        quantity=txn.quantity,
        price=txn.price,
        gross_amount=txn.gross_amount,
        fees=txn.fees,
        taxes=txn.taxes,
        net_cash_amount=txn.net_cash_amount,
        split_ratio=txn.split_ratio,
        notes=txn.notes,
        status=txn.status,
        reverses_transaction_id=txn.reverses_transaction_id,
        created_at=txn.created_at,
    )


@router.get("", response_model=list[PortfolioOut], summary="Your portfolios")
def list_portfolios(service: Service, include_archived: bool = False) -> list[PortfolioOut]:
    return [portfolio_out(p, n) for p, n in service.list_owned(include_archived=include_archived)]


@router.post(
    "", response_model=PortfolioOut, status_code=status.HTTP_201_CREATED, summary="New portfolio"
)
def create_portfolio(body: PortfolioCreate, service: Service) -> PortfolioOut:
    return portfolio_out(service.create(body), 0)


@router.get("/{portfolio_id}", response_model=PortfolioOut, summary="One portfolio")
def get_portfolio(portfolio_id: uuid.UUID, service: Service, db: DbSession) -> PortfolioOut:
    portfolio = service.get(portfolio_id)
    return portfolio_out(portfolio, repo.transaction_count(db, portfolio.id))


@router.patch("/{portfolio_id}", response_model=PortfolioOut, summary="Rename / edit")
def update_portfolio(
    portfolio_id: uuid.UUID, body: PortfolioUpdate, service: Service, db: DbSession
) -> PortfolioOut:
    portfolio = service.update(portfolio_id, body)
    return portfolio_out(portfolio, repo.transaction_count(db, portfolio.id))


@router.post("/{portfolio_id}/archive", response_model=PortfolioOut, summary="Archive")
def archive_portfolio(portfolio_id: uuid.UUID, service: Service, db: DbSession) -> PortfolioOut:
    portfolio = service.archive(portfolio_id)
    return portfolio_out(portfolio, repo.transaction_count(db, portfolio.id))


@router.delete(
    "/{portfolio_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an empty portfolio",
)
def delete_portfolio(portfolio_id: uuid.UUID, service: Service) -> Response:
    service.delete(portfolio_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{portfolio_id}/summary",
    response_model=PortfolioSummary,
    summary="Cash, holdings, market value and P&L",
)
def portfolio_summary(
    portfolio_id: uuid.UUID, service: Service, price_source: str | None = None
) -> PortfolioSummary:
    return service.summary(portfolio_id, price_source)


@router.get("/{portfolio_id}/transactions", response_model=TransactionPage, summary="The ledger")
def list_transactions(
    portfolio_id: uuid.UUID,
    service: Service,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    txn_type: TransactionType | None = None,
    symbol: str | None = None,
) -> TransactionPage:
    portfolio = service.get(portfolio_id)
    instrument_id = None
    if symbol:
        instrument = market_repo.get_instrument_by_symbol(db, symbol)
        if instrument is None:
            return TransactionPage(items=[], total=0, limit=limit, offset=offset)
        instrument_id = instrument.id
    rows, total = repo.list_transactions(
        db, portfolio.id, limit=limit, offset=offset, txn_type=txn_type, instrument_id=instrument_id
    )
    return TransactionPage(
        items=[transaction_out(t) for t in rows], total=total, limit=limit, offset=offset
    )


@router.post(
    "/{portfolio_id}/transactions",
    response_model=TransactionResult,
    status_code=status.HTTP_201_CREATED,
    summary="Record a transaction",
)
def create_transaction(
    portfolio_id: uuid.UUID, body: TransactionCreate, service: Service
) -> TransactionResult:
    result = service.record(portfolio_id, body)
    return TransactionResult(
        transaction=transaction_out(result.transaction), warnings=result.warnings
    )


@router.post(
    "/{portfolio_id}/transactions/{transaction_id}/reverse",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Reverse (cancel) a transaction",
)
def reverse_transaction(
    portfolio_id: uuid.UUID, transaction_id: uuid.UUID, body: TransactionReverse, service: Service
) -> TransactionOut:
    return transaction_out(service.reverse(portfolio_id, transaction_id, body.reason))


@router.get(
    "/{portfolio_id}/cash-ledger", response_model=list[CashEntryOut], summary="Itemised cash"
)
def cash_ledger(
    portfolio_id: uuid.UUID,
    service: Service,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CashEntryOut]:
    portfolio = service.get(portfolio_id)
    rows = repo.list_cash_entries(db, portfolio.id, limit=limit, offset=offset)
    return [CashEntryOut.model_validate(r) for r in rows]


@router.get(
    "/{portfolio_id}/reconcile",
    response_model=ReconcileReport,
    summary="Check stored holdings and cash against a full ledger replay",
)
def reconcile(portfolio_id: uuid.UUID, service: Service) -> ReconcileReport:
    return service.reconcile(portfolio_id)
