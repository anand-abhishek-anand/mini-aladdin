"""Request limits: how often one address, one account or the whole site may do something.

A **fixed window** counts events in blocks of time ("10 per 15 minutes"). It needs one counter per
key and no history. Its known weakness: someone can use the end of one block and the start of the
next, so a short burst can reach twice the limit. For guessing passwords that difference is
irrelevant.

Counters live in Redis, so a restart does not reset them. If Redis is missing or fails, counting
continues in this process: a broken cache must not switch off the protection of the login page.
"""

from __future__ import annotations

import hashlib
import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import redis
from fastapi import Request

from app.core.config import Settings
from app.core.errors import RateLimitedError

logger = logging.getLogger(__name__)
MINUTE, HOUR, DAY = 60, 3600, 86_400


@dataclass(frozen=True)
class Rule:
    name: str
    limit: int
    seconds: int
    what: str  # completes "Too many ...": shown to the user


# Guessing passwords. Three counters, because each alone is easy to avoid or to abuse: per address
# (one machine, many accounts), per address and account (one machine, one account), and per
# account (many machines). The last is generous: a low one would let a stranger lock you out.
LOGIN_ADDRESS = Rule("login-ip", 60, 5 * MINUTE, "sign-in attempts")
LOGIN_PAIR = Rule("login-pair", 10, 15 * MINUTE, "sign-in attempts")
LOGIN_ACCOUNT = Rule("login-account", 100, HOUR, "sign-in attempts")
REGISTER_ADDRESS = Rule("register-ip", 10, HOUR, "new accounts from this address")
REGISTER_ALL = Rule("register-all", 100, DAY, "new accounts today")
REFRESH_ADDRESS = Rule("refresh-ip", 120, MINUTE, "requests")
PASSWORD_USER = Rule("password-user", 5, 15 * MINUTE, "password changes")

REQUESTS_USER = Rule("requests-user", 300, MINUTE, "requests")
CALCULATIONS_USER = Rule("calculations-user", 30, MINUTE, "calculations")
UPLOADS_USER = Rule("uploads-user", 30, HOUR, "uploads")
# Yahoo blocks an address that asks too often, and everyone here shares the server's.
SYNC_USER = Rule("sync-user", 30, HOUR, "price updates")
SYNC_ALL = Rule("sync-all", 300, HOUR, "price updates on this site")
MCP_ADDRESS = Rule("mcp-ip", 240, MINUTE, "requests")
MCP_USER = Rule("mcp-user", 60, MINUTE, "requests")  # one tool call is two or three requests


class Counter(Protocol):
    def add(self, key: str, seconds: int) -> int:
        """Count one event and return the total in the current window."""
        ...


class MemoryCounter:
    def __init__(self) -> None:
        self._counts: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def add(self, key: str, seconds: int) -> int:
        now = time.monotonic()
        with self._lock:
            if len(self._counts) > 10_000:  # forget finished windows
                self._counts = {k: v for k, v in self._counts.items() if v[1] > now}
            count, ends = self._counts.get(key, (0, now + seconds))
            self._counts[key] = (count + 1, ends)
            return count + 1


class RedisCounter:
    _BACKOFF_SECONDS = 30.0

    def __init__(self, url: str) -> None:
        self._client = redis.Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
        self._spare = MemoryCounter()
        self._down_until = 0.0

    def add(self, key: str, seconds: int) -> int:
        if time.monotonic() >= self._down_until:
            try:
                # One transaction: a counter can never be left without an expiry date.
                with self._client.pipeline(transaction=True) as pipe:
                    pipe.incr(key)
                    pipe.expire(key, seconds)
                    return int(pipe.execute()[0])
            except redis.RedisError as exc:
                logger.warning("redis unavailable (%s); limits counted here", type(exc).__name__)
                self._down_until = time.monotonic() + self._BACKOFF_SECONDS
        return self._spare.add(key, seconds)


class RateLimiter:
    def __init__(
        self,
        counter: Counter,
        *,
        enabled: bool = True,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.counter = counter
        self.enabled = enabled
        self.clock = clock

    def check(self, rule: Rule, key: str = "all") -> None:
        """Count one event; raise RateLimitedError when the rule's limit is passed."""
        if not self.enabled:
            return
        now = self.clock()
        window = int(now // rule.seconds)
        # Hashed: keys can hold email addresses, and these do not belong in a cache.
        digest = hashlib.sha256(key.encode()).hexdigest()[:32]
        count = self.counter.add(f"limit:{rule.name}:{window}:{digest}", rule.seconds)
        if count <= rule.limit:
            return
        wait = max(1, math.ceil((window + 1) * rule.seconds - now))
        if count == rule.limit + 1:  # once per window, not once per refused request
            logger.warning("rate limit %s reached", rule.name)
        raise RateLimitedError(f"Too many {rule.what}. Try again in {_spell(wait)}.", wait)


def _spell(seconds: int) -> str:
    for size, unit in ((HOUR, "hour"), (MINUTE, "minute")):
        if seconds > size:
            number = math.ceil(seconds / size)
            return f"{number} {unit}s" if number > 1 else f"1 {unit}"
    return f"{seconds} seconds" if seconds > 1 else "1 second"


def build_limiter(settings: Settings) -> RateLimiter:
    counter = RedisCounter(settings.redis_url) if settings.redis_url else MemoryCounter()
    return RateLimiter(counter, enabled=settings.rate_limits_enabled)


def get_limiter(request: Request) -> RateLimiter:
    limiter: RateLimiter = request.app.state.limiter
    return limiter


def address(request: Request) -> str:
    """The visitor's address. Behind a proxy it comes from a header, and only a trusted proxy's
    header is believed (FORWARDED_ALLOW_IPS): otherwise anyone could send a new one each time."""
    return request.client.host if request.client else "unknown"
