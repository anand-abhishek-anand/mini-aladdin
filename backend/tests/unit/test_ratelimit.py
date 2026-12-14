"""Request limits: windows, keys, and what happens when Redis is gone."""

from __future__ import annotations

import pytest

from app.core.errors import RateLimitedError
from app.core.ratelimit import MemoryCounter, RateLimiter, RedisCounter, Rule, _spell

RULE = Rule("test", 3, 60, "attempts")


class Clock:
    def __init__(self, now: float = 1_000_020.0) -> None:  # 1_000_020 is the start of a minute
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_the_limit_is_exact_and_ends_with_the_window() -> None:
    clock = Clock()
    limiter = RateLimiter(MemoryCounter(), clock=clock)
    for _ in range(3):
        limiter.check(RULE, "a")
    clock.now += 15
    with pytest.raises(RateLimitedError) as caught:
        limiter.check(RULE, "a")
    assert caught.value.headers == {"Retry-After": "45"}
    assert caught.value.message == "Too many attempts. Try again in 45 seconds."
    limiter.check(RULE, "b")  # someone else is not affected
    clock.now += 45
    limiter.check(RULE, "a")


def test_rules_do_not_share_counters() -> None:
    limiter = RateLimiter(MemoryCounter(), clock=Clock())
    for _ in range(3):
        limiter.check(RULE, "a")
    limiter.check(Rule("other", 3, 60, "attempts"), "a")


def test_email_addresses_are_not_stored_in_the_keys() -> None:
    keys: list[str] = []

    class Spy:
        def add(self, key: str, seconds: int) -> int:
            keys.append(key)
            return 1

    RateLimiter(Spy()).check(RULE, "asha@example.com")
    assert keys and "asha" not in keys[0]


def test_limits_still_hold_without_redis() -> None:
    limiter = RateLimiter(RedisCounter("redis://127.0.0.1:1/0"), clock=Clock())  # nothing there
    for _ in range(3):
        limiter.check(RULE, "a")
    with pytest.raises(RateLimitedError):
        limiter.check(RULE, "a")


@pytest.mark.parametrize(
    ("seconds", "text"),
    [
        (1, "1 second"),
        (60, "60 seconds"),
        (61, "2 minutes"),
        (3601, "2 hours"),
        (900, "15 minutes"),
    ],
)
def test_waiting_times_are_readable(seconds: int, text: str) -> None:
    assert _spell(seconds) == text
