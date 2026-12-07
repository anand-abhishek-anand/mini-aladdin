"""Shared FastAPI dependencies (overridable in tests via app.dependency_overrides)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.cache import Cache, get_cache
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.providers.registry import ProviderRegistry, get_provider_registry
from app.services.market_data_service import MarketDataService

DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_market_service(
    db: DbSession,
    settings: AppSettings,
    registry: Annotated[ProviderRegistry, Depends(get_provider_registry)],
    cache: Annotated[Cache, Depends(get_cache)],
) -> MarketDataService:
    return MarketDataService(db, registry=registry, cache=cache, settings=settings)


MarketService = Annotated[MarketDataService, Depends(get_market_service)]
