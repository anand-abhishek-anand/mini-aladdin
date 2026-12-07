"""Which providers exist, and which one is the default (from settings)."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.core.errors import DomainValidationError
from app.providers.base import MarketDataProvider, ProviderInfo
from app.providers.demo_provider import DemoProvider
from app.providers.yfinance_provider import YFinanceProvider


class ProviderRegistry:
    def __init__(self, providers: list[MarketDataProvider], default: str) -> None:
        self._providers = {provider.name: provider for provider in providers}
        if default not in self._providers:
            raise ValueError(f"default provider {default!r} is not registered")
        self.default_name = default

    def get(self, name: str | None = None) -> MarketDataProvider:
        key = name or self.default_name
        try:
            return self._providers[key]
        except KeyError:
            raise DomainValidationError(
                f"Unknown market data provider {key!r}",
                code="UNKNOWN_PROVIDER",
                details={"available": sorted(self._providers)},
            ) from None

    def infos(self) -> list[ProviderInfo]:
        return [provider.info for provider in self._providers.values()]

    def is_synthetic(self, source: str) -> bool:
        provider = self._providers.get(source)
        return provider.info.is_synthetic if provider else False


@lru_cache
def get_provider_registry() -> ProviderRegistry:
    settings = get_settings()
    return ProviderRegistry(
        [
            YFinanceProvider(
                timeout_seconds=settings.yfinance_timeout_seconds,
                max_retries=settings.yfinance_max_retries,
            ),
            DemoProvider(),
        ],
        default=settings.market_data_provider,
    )
