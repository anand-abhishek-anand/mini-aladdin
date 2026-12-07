"""A small cache abstraction with Redis and no-op backends.

The cache is an *optimisation*, never a source of truth, so every Redis failure is swallowed
(logged, treated as a cache miss) and the request continues against PostgreSQL. After an error
the Redis backend backs off for a while, so a dead Redis does not add a timeout to every
request.

Invalidation uses **version keys**: cached price keys embed a per-symbol version number
(`prices:v3:RELIANCE.NS:...`). A sync bumps the version (`INCR`), so all old keys become
unreachable at once and simply expire by TTL. That is O(1), with no scanning for keys to delete.
"""

from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import Protocol

import redis

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Cache(Protocol):
    enabled: bool

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str, ttl_seconds: int) -> None: ...
    def incr(self, key: str) -> None: ...


class NullCache:
    """Used when REDIS_URL is not configured: every lookup is a miss."""

    enabled = False

    def get(self, key: str) -> str | None:
        return None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        return None

    def incr(self, key: str) -> None:
        return None


class InMemoryCache:
    """Process-local cache, used by tests (TTL is ignored)."""

    enabled = True

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        self.store[key] = value

    def incr(self, key: str) -> None:
        self.store[key] = str(int(self.store.get(key, "0")) + 1)


class RedisCache:
    enabled = True
    _BACKOFF_SECONDS = 30.0

    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(
            url, decode_responses=True, socket_timeout=0.5, socket_connect_timeout=0.5
        )
        self._disabled_until = 0.0

    def _available(self) -> bool:
        return time.monotonic() >= self._disabled_until

    def _failed(self, exc: Exception) -> None:
        logger.warning("redis unavailable (%s); caching paused", exc.__class__.__name__)
        self._disabled_until = time.monotonic() + self._BACKOFF_SECONDS

    def get(self, key: str) -> str | None:
        if not self._available():
            return None
        try:
            value = self._client.get(key)
        except redis.RedisError as exc:
            self._failed(exc)
            return None
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if not self._available():
            return
        try:
            self._client.set(key, value, ex=ttl_seconds)
        except redis.RedisError as exc:
            self._failed(exc)

    def incr(self, key: str) -> None:
        # Invalidation must not be skipped silently because of the back-off window.
        try:
            self._client.incr(key)
        except redis.RedisError as exc:
            self._failed(exc)


@lru_cache
def get_cache() -> Cache:
    url = get_settings().redis_url
    return RedisCache(url) if url else NullCache()
