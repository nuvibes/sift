# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any

from sift.kernel import lanes
from sift.kernel.log import get_logger

log = get_logger(__name__)

MOST_AT_ONCE = 4

ALONE_FROM = 64 * 1024 * 1024

WINDOW_FILES = 16
WINDOW_SECONDS = 2.0

MARGIN = 1.15

PROBE_EVERY = 300.0

Room = Callable[[int], Awaitable[str | None]]


class Held(Exception):
    pass


@dataclass
class Pace:
    cap: int = MOST_AT_ONCE
    width: int = 1
    rates: dict[int, float] = field(default_factory=dict)
    probing: bool = False
    probe_after: float = 0.0
    clock: Callable[[], float] = time.monotonic
    _since: float = 0.0
    _files: int = 0
    _bytes: int = 0

    def restart(self) -> None:
        self._since, self._files, self._bytes = self.clock(), 0, 0

    def landed(self, size: int) -> None:
        self._files += 1
        self._bytes += size
        now = self.clock()
        elapsed = now - self._since
        if self._files >= WINDOW_FILES and elapsed >= WINDOW_SECONDS:
            self._decide(self._bytes / elapsed, now)
            self.restart()

    def _decide(self, rate: float, now: float) -> None:
        below, was = self.step(-1), self.width
        self.rates[was] = rate
        wanted = self.rates.get(below, 0.0) * (MARGIN if self.probing else 1.0)
        if was > below and rate < wanted:
            self.width, self.probe_after = below, now + PROBE_EVERY
        elif was < self.cap and now >= self.probe_after:
            self.width = self.step(1)
        self.probing = self.width > was
        if self.width != was:
            log.info("organize.move_width", width=self.width, was=was, bytes_per_second=int(rate))

    def step(self, by: int) -> int:
        ladder = sorted({one for one in (1, 2, 4) if one < self.cap} | {self.cap})
        at = ladder.index(self.width) if self.width in ladder else 0
        return ladder[max(0, min(len(ladder) - 1, at + by))]


_SETTLED: dict[str, Pace] = {}


def pace_for(inside: Path) -> Pace:
    key = lanes.storage_for(inside).key
    pace = _SETTLED.setdefault(key, Pace())
    pace.cap = max(1, min(MOST_AT_ONCE, lanes.set_for_share(inside) or MOST_AT_ONCE))
    if pace.probing:
        pace.width, pace.probing = pace.step(-1), False
    pace.width = min(pace.width, pace.cap)
    return pace


@dataclass(frozen=True, slots=True)
class _Flying:
    size: int
    key: str
    alone: bool


class Flight:
    def __init__(self, pace: Pace) -> None:
        self._pace = pace
        self._flying: dict[asyncio.Task[None], _Flying] = {}
        self._failed: BaseException | None = None

    async def __aenter__(self) -> Flight:
        self._pace.restart()
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        raised: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        while self._flying:
            await self._land_one(quiet=True)
        if raised is None and self._failed is not None:
            raise self._failed
        if raised is not None and self._failed not in (None, raised):
            log.warning("organize.flight_failure_after_stop", error=repr(self._failed))

    @property
    def in_flight(self) -> int:
        return sum(one.size for one in self._flying.values())

    async def start(
        self,
        work: Callable[[], Coroutine[Any, Any, None]],
        *,
        size: int | None,
        key: str,
        room: Room,
    ) -> None:
        alone = size is None or size >= ALONE_FROM
        self._reap()
        while self._flying and (
            alone or len(self._flying) >= self._pace.width or key in self._keys()
        ):
            await self._land_one()
        need = size or 0
        while (why := await room(need + self.in_flight)) is not None:
            if not self._flying:
                raise Held(why)
            await self._land_one()
            self._pace.restart()
        self._reap()
        self._flying[asyncio.create_task(work())] = _Flying(need, key, alone)
        if alone:
            while self._flying:
                await self._land_one()
            self._pace.restart()

    def _keys(self) -> set[str]:
        return {one.key for one in self._flying.values()}

    def _reap(self) -> None:
        for task in [one for one in self._flying if one.done()]:
            self._landed(task)
        self._raise_failed()

    async def _land_one(self, *, quiet: bool = False) -> None:
        done, _ = await asyncio.wait(self._flying, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            self._landed(task)
        if not quiet:
            self._raise_failed()

    def _landed(self, task: asyncio.Task[None]) -> None:
        flown = self._flying.pop(task)
        if task.cancelled():
            return
        failure = task.exception()
        if failure is None:
            if not flown.alone:
                self._pace.landed(flown.size)
        elif self._failed is None:
            self._failed = failure

    def _raise_failed(self) -> None:
        if self._failed is not None:
            raise self._failed
