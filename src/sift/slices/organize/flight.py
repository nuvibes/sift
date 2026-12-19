# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several small files of one move copied at once, as many as the target takes fastest.

Files start in the order given. A file of `ALONE_FROM` bytes or more, or of a size not known, goes
with nothing else in flight. Two files bound for the same name are never in flight together. A file
starts only while the target has room for it and every file in flight beside it. A file that fails
stops new ones starting; those in flight finish their step before the failure is raised, so a stop
never leaves a copy part way that nothing is carrying on.

How many go at once is found by the move itself (`Pace`): one at first, then two, then four, each
kept only while it moves the small files clearly faster than the width below it. What each storage
settled at is remembered for the next move there while Sift runs.
"""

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

#: The most files of one move in flight at once.
MOST_AT_ONCE = 4

#: The size from which a file goes alone: 64 MB. One large file gains nothing beside others, and
#: two large copies to a slow link only fight over it.
ALONE_FROM = 64 * 1024 * 1024

#: One measurement: at least this many small files and this many seconds, whichever comes later,
#: so one slow file decides nothing.
WINDOW_FILES = 16
WINDOW_SECONDS = 2.0

#: A wider width is kept only when it moves the bytes at least 15% faster than the one below.
MARGIN = 1.15

#: After a wider width was no better, or the target got slower, wider is not tried for 5 minutes.
PROBE_EVERY = 300.0

#: Why the target cannot take `bytes` more, or None when it can.
Room = Callable[[int], Awaitable[str | None]]


class Held(Exception):
    """The target cannot take files now, said in a sentence."""


@dataclass
class Pace:
    """How many small files go at once to one storage, found from how fast they go.

    Measured in bytes a second: below `ALONE_FROM` a window of sixteen or more files mixes sizes
    alike at either width, and bytes are what a move has to carry, where a count of files would
    favour a window that happened to hold small ones."""

    cap: int = MOST_AT_ONCE
    width: int = 1
    #: Bytes a second last measured at each width.
    rates: dict[int, float] = field(default_factory=dict)
    #: The width was just widened, and is kept only if it is clearly faster.
    probing: bool = False
    #: No wider width is tried before this time.
    probe_after: float = 0.0
    clock: Callable[[], float] = time.monotonic
    _since: float = 0.0
    _files: int = 0
    _bytes: int = 0

    def restart(self) -> None:
        """Begin a new window: at a new width, a new move, or after time that was not the
        target's (a large file, a wait for room)."""
        self._since, self._files, self._bytes = self.clock(), 0, 0

    def landed(self, size: int) -> None:
        """A small file finished; a window that is full decides the width."""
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
            # Not clearly faster than the width below, or slower than it was: back to it.
            self.width, self.probe_after = below, now + PROBE_EVERY
        elif was < self.cap and now >= self.probe_after:
            self.width = self.step(1)
        self.probing = self.width > was
        if self.width != was:
            log.info("organize.move_width", width=self.width, was=was, bytes_per_second=int(rate))

    def step(self, by: int) -> int:
        """The width one step down (-1) or up (1) from this one: 1, 2, 4, never past the cap."""
        ladder = sorted({one for one in (1, 2, 4) if one < self.cap} | {self.cap})
        at = ladder.index(self.width) if self.width in ladder else 0
        return ladder[max(0, min(len(ladder) - 1, at + by))]


#: What each storage settled at, by its key, while Sift runs.
_SETTLED: dict[str, Pace] = {}


def pace_for(inside: Path) -> Pace:
    """The pace of moves to the storage holding the file `inside`: where the last move there left
    it, a width it was still trying taken back, never past a number a person set for every share.
    Blocking."""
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
    """The files of one move in flight, used as `async with Flight(pace) as flight`."""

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
        """The bytes of every file in flight."""
        return sum(one.size for one in self._flying.values())

    async def start(
        self,
        work: Callable[[], Coroutine[Any, Any, None]],
        *,
        size: int | None,
        key: str,
        room: Room,
    ) -> None:
        """Start one file once it may; a large one is waited for before this returns. Raises
        `Held` where the target has no room even with nothing in flight, and the first failure of a
        file in flight."""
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
        """Take in every file already finished, and raise the first failure."""
        for task in [one for one in self._flying if one.done()]:
            self._landed(task)
        self._raise_failed()

    async def _land_one(self, *, quiet: bool = False) -> None:
        """Wait for the next file in flight to finish, and keep the first failure."""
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
