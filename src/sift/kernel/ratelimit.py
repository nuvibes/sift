# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable

from sift.kernel.numbers import as_float

DEFAULT_BACKOFF_SEC = 5.0

_INTERVAL_GROWTH = 1.5
_INTERVAL_DECAY = 0.8

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    seconds = as_float(value.strip())
    if seconds is None or seconds < 0:
        return None
    return seconds


class HostRateLimiter:
    def __init__(
        self,
        *,
        default_interval: float = 0.0,
        intervals: dict[str, float] | None = None,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
        max_interval_factor: float = 3.0,
        decay_after: int = 5,
        bursts: dict[str, int] | None = None,
        default_burst: int = 1,
        jitter_frac: float = 0.0,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._default = default_interval
        self._intervals = dict(intervals or {})
        self._clock = clock
        self._sleep = sleep
        self._max_factor = max_interval_factor
        self._decay_after = decay_after
        self._bursts = dict(bursts or {})
        self._default_burst = default_burst
        self._jitter_frac = max(0.0, jitter_frac)
        self._rand = rand
        self._locks: dict[str, asyncio.Lock] = {}
        self._blocked_until: dict[str, float] = {}
        self._tokens: dict[str, float] = {}
        self._updated: dict[str, float] = {}
        self._current: dict[str, float] = {}
        self._clean: dict[str, int] = {}

    def _base_interval(self, host: str) -> float:
        return self._intervals.get(host, self._default)

    def _interval(self, host: str) -> float:
        return self._current.get(host, self._base_interval(host))

    def _burst(self, host: str) -> int:
        return self._bursts.get(host, self._default_burst)

    def _lock(self, host: str) -> asyncio.Lock:
        lock = self._locks.get(host)
        if lock is None:
            lock = self._locks[host] = asyncio.Lock()
        return lock

    def _refill(self, host: str, now: float) -> None:
        cap = float(self._burst(host))
        refill = self._interval(host)
        if refill <= 0:
            self._tokens[host] = cap
            self._updated[host] = now
            return
        last = self._updated.get(host, now)
        cur = self._tokens.get(host, cap)
        self._tokens[host] = min(cap, cur + (now - last) / refill)
        self._updated[host] = now

    def pace(self, host: str, interval: float) -> None:
        self._intervals[host] = interval
        if self._current.get(host, 0.0) < interval:
            self._current.pop(host, None)

    async def acquire(self, host: str) -> None:
        async with self._lock(host):
            now = self._clock()
            self._refill(host, now)
            refill = self._interval(host)
            tokens = self._tokens[host]
            block_wait = max(0.0, self._blocked_until.get(host, 0.0) - now)
            token_wait = 0.0 if (tokens >= 1.0 or refill <= 0) else (1.0 - tokens) * refill
            if token_wait > 0.0 and self._jitter_frac > 0.0:
                token_wait *= 1.0 + self._jitter_frac * (2.0 * self._rand() - 1.0)
                token_wait = max(0.0, token_wait)
            wait = max(token_wait, block_wait)
            if wait > 0:
                await self._sleep(wait)
                self._refill(host, self._clock())
            self._tokens[host] -= 1.0
            self._note_clean(host)

    def _note_clean(self, host: str) -> None:
        streak = self._clean.get(host, 0) + 1
        if streak < self._decay_after:
            self._clean[host] = streak
            return
        self._clean[host] = 0
        base = self._base_interval(host)
        cur = self._current.get(host)
        if cur is not None and cur > base:
            self._current[host] = max(base, cur * _INTERVAL_DECAY)

    def note_retry_after(self, host: str, seconds: float) -> None:
        target = self._clock() + max(0.0, seconds)
        self._blocked_until[host] = max(self._blocked_until.get(host, 0.0), target)
        self._widen(host)

    def _widen(self, host: str) -> None:
        self._clean[host] = 0
        base = self._base_interval(host)
        if base <= 0:
            return
        cur = self._current.get(host, base)
        self._current[host] = min(base * self._max_factor, max(cur, base) * _INTERVAL_GROWTH)

    def set_jitter(self, frac: float) -> None:
        self._jitter_frac = max(0.0, frac)
