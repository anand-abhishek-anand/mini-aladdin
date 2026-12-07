"""Registering instruments that are not in the seeded universe."""

from __future__ import annotations

import re
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.errors import ConflictError, DomainValidationError, ExternalServiceError
from app.models import Instrument
from app.models.enums import Exchange, InstrumentType, SyncTrigger
from app.providers.base import NoDataError, ProviderError, SymbolNotFoundError
from app.repositories import market_repository as repo
from app.services.market_data_service import MarketDataService

# Yahoo-style symbols: RELIANCE.NS (NSE), 500325.BO (BSE), ^NSEI (index), BAJAJ-AUTO.NS, M&M.NS
SYMBOL_PATTERN = re.compile(r"^(\^[A-Z0-9.\-]{2,20}|[A-Z0-9&\-]{1,20}\.(NS|BO))$")
VERIFY_LOOKBACK_DAYS = 14


def classify_symbol(symbol: str) -> tuple[Exchange, InstrumentType]:
    """Infer exchange and type from the Yahoo suffix convention."""
    if not SYMBOL_PATTERN.match(symbol):
        raise DomainValidationError(
            "Symbols must look like RELIANCE.NS (NSE), 500325.BO (BSE) or ^NSEI (index)",
            code="INVALID_SYMBOL",
            details={"symbol": symbol},
        )
    if symbol.startswith("^"):
        return Exchange.INDEX, InstrumentType.INDEX
    return (Exchange.NSE if symbol.endswith(".NS") else Exchange.BSE), InstrumentType.EQUITY


def register_instrument(
    session: Session,
    market: MarketDataService,
    *,
    symbol: str,
    name: str,
    sector: str | None,
    industry: str | None,
    sync_history: bool,
) -> Instrument:
    symbol = symbol.strip().upper()
    exchange, instrument_type = classify_symbol(symbol)
    if repo.get_instrument_by_symbol(session, symbol) is not None:
        raise ConflictError(f"{symbol} is already registered", code="INSTRUMENT_EXISTS")

    # Only a real provider can confirm a symbol exists; the demo generator invents prices
    # for any string, so it must never be used to "verify" anything.
    provider = market.registry.get(None)
    if provider.info.is_synthetic:
        raise DomainValidationError(
            "Registering new instruments needs a real market data provider "
            "(set MARKET_DATA_PROVIDER=yfinance)",
            code="REAL_PROVIDER_REQUIRED",
        )
    today = market.today_ist()
    try:
        provider.fetch_daily_bars(symbol, today - timedelta(days=VERIFY_LOOKBACK_DAYS), today)
    except (SymbolNotFoundError, NoDataError) as exc:
        raise DomainValidationError(
            f"{provider.info.label} has no recent prices for {symbol}; check the symbol",
            code="SYMBOL_NOT_FOUND",
        ) from exc
    except ProviderError as exc:
        raise ExternalServiceError(f"Could not verify {symbol}: {exc}", code=exc.code) from exc

    instrument = Instrument(
        symbol=symbol,
        exchange=exchange,
        instrument_type=instrument_type,
        name=name.strip(),
        sector=sector,
        industry=industry,
        currency="INR",
    )
    session.add(instrument)
    session.commit()
    if sync_history:
        market.sync_instrument(symbol, trigger=SyncTrigger.REGISTRATION)
    return instrument
