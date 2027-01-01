# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit

from sift.kernel.ratelimit import (
    DEFAULT_BACKOFF_SEC,
    Clock,
    HostRateLimiter,
    Sleep,
    parse_retry_after,
)
from sift.slices.download.sources.tuning import RunPolicy

_DEFAULT_INTERVALS: dict[str, float] = {
    "www.tikwm.com": 1.0,
    "tikwm.com": 1.0,
    "instasave.website": 4.5,
    "api.instasave.website": 4.5,
}

_DEFAULT_BURSTS: dict[str, int] = {
    "instasave.website": 3,
    "api.instasave.website": 3,
}

_DEFAULT_JITTER_FRAC = 0.3

LIMITER = HostRateLimiter(
    default_interval=0.0,
    intervals=_DEFAULT_INTERVALS,
    bursts=_DEFAULT_BURSTS,
    jitter_frac=_DEFAULT_JITTER_FRAC,
)


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


RATE_LIMIT_CODES: frozenset[str] = frozenset({"http-429", "rate-limited"})

AROUND_THE_TOOL: frozenset[str] = frozenset({"pacing.wait_after_too_many_requests"})


def note_too_many_requests(
    url: str,
    policy: RunPolicy,
    *,
    retry_after: float | None = None,
    limiter: HostRateLimiter | None = None,
) -> float:
    wait = max(policy.pacing.wait_after_too_many_requests, retry_after or 0.0)
    (limiter or LIMITER).note_retry_after(host_of(url), wait)
    return wait


def middleman_backoff(measured: float, policy: RunPolicy | None) -> float:
    if policy is None or not policy.pacing.wait_chosen:
        return measured
    return max(measured, policy.pacing.wait_after_too_many_requests)


async def wait_out_backoff(url: str, *, limiter: HostRateLimiter | None = None) -> None:
    await (limiter or LIMITER).acquire(host_of(url))


class Pacer:
    def __init__(
        self, seconds: float, *, clock: Clock = time.monotonic, sleep: Sleep = asyncio.sleep
    ) -> None:
        self._seconds = max(0.0, seconds)
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self._lock = asyncio.Lock()

    @classmethod
    def for_policy(cls, policy: RunPolicy) -> Pacer:
        return cls(policy.pacing.seconds_between_requests)

    async def wait(self) -> None:
        if self._seconds <= 0:
            return
        async with self._lock:
            now = self._clock()
            if self._last is not None:
                due = self._last + self._seconds
                if due > now:
                    await self._sleep(due - now)
                    now = self._clock()
            self._last = now


__all__ = [
    "AROUND_THE_TOOL",
    "DEFAULT_BACKOFF_SEC",
    "LIMITER",
    "RATE_LIMIT_CODES",
    "HostRateLimiter",
    "Pacer",
    "host_of",
    "middleman_backoff",
    "note_too_many_requests",
    "parse_retry_after",
    "wait_out_backoff",
]
