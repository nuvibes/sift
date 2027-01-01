# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from contextvars import Context, ContextVar
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import foreground
from sift.kernel.db_judged import _JudgedWriter
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.db import Database

log = get_logger(__name__)

CHECKPOINT_INTERVAL_SECONDS = 300.0

LOG_LOOK_SECONDS = 0.25
COPY_BACK_AT_BYTES = 1024 * 1024
MUST_COPY_AT_BYTES = 8 * 1024 * 1024


RECLAIM_WORTH_SAYING_BYTES = 8 * 1024 * 1024


def _log_bytes(database_path: Path) -> int:
    try:
        return (database_path.parent / (database_path.name + "-wal")).stat().st_size
    except OSError:
        return 0


WRITE_HELD_BUDGET_MS = 250
WRITER_HELD_SECONDS = 5.0
WRITE_HELD_SAY_SECONDS = 5.0
HOLDS_MINUTE_SECONDS = 60.0


class _WaitsSaid:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._said = 0.0
        self._quietly = 0
        self._worst_ms = 0.0

    def waited(self, waited_ms: float) -> None:
        if waited_ms < WRITE_HELD_BUDGET_MS:
            return
        now = self._clock()
        self._quietly += 1
        self._worst_ms = max(self._worst_ms, waited_ms)
        if now - self._said < WRITE_HELD_SAY_SECONDS:
            return
        log.info(
            "db.write_waited",
            waited_ms=round(waited_ms),
            worst_ms=round(self._worst_ms),
            blocks=self._quietly,
        )
        self._said, self._quietly, self._worst_ms = now, 0, 0.0


class _HeldSaid:
    def __init__(self) -> None:
        self._said = 0.0
        self._quietly = 0

    def held(self, held_ms: float, block: _JudgedWriter, waited_ms: float, every: float) -> None:
        now = time.monotonic()
        self._quietly += 1
        if now - self._said < every:
            return
        statement, statement_ms = block.costliest()
        told = block.statements_ms + block.commit_ms + block.rollback_ms
        log.debug(
            "db.write_held",
            held_ms=round(held_ms),
            statements=block.statements,
            statement=statement,
            statement_ms=round(statement_ms),
            statements_ms=round(block.statements_ms),
            commit_ms=round(block.commit_ms),
            rollback_ms=round(block.rollback_ms),
            other_ms=round(max(0.0, held_ms - told)),
            waited_ms=round(waited_ms),
            blocks=self._quietly,
        )
        self._said, self._quietly = now, 0


class _HoldsMinute:
    def __init__(self, *, every: float = HOLDS_MINUTE_SECONDS) -> None:
        self._every = every
        self._blocks = 0
        self._total_ms = 0.0
        self._longest: tuple[float, str | None] = (0.0, None)
        self._next: asyncio.TimerHandle | None = None

    def held(self, held_ms: float, block: _JudgedWriter) -> None:
        self._blocks += 1
        self._total_ms += held_ms
        if held_ms > self._longest[0]:
            self._longest = (held_ms, block.costliest()[0])
        if self._next is None:
            self._next = asyncio.get_running_loop().call_later(
                self._every, self.say, context=Context()
            )

    def say(self) -> None:
        if self._next is not None:
            self._next.cancel()
            self._next = None
        if self._blocks == 0:
            return
        longest_ms, statement = self._longest
        log.debug(
            "db.write_holds",
            blocks=self._blocks,
            longest_ms=round(longest_ms),
            total_ms=round(self._total_ms),
            statement=statement,
        )
        self._blocks, self._total_ms, self._longest = 0, 0.0, (0.0, None)


PAGE_HOLD_TARGET_MS = 25.0

PRESS_HOLD_TARGET_MS = WRITE_HELD_BUDGET_MS * 0.4
PRESS_FIRST_PAGE = 25
PRESS_MOST_PAGE = 5000

PAGE_PAUSE_SHARE = 0.25
TRY_LARGER_EVERY = 16


class WriterTime:
    __slots__ = ("_of", "ms")

    def __init__(self) -> None:
        self.ms = 0.0
        self._of = asyncio.current_task()

    def add(self, held_ms: float) -> None:
        if asyncio.current_task() is self._of:
            self.ms += held_ms


JOB_PASSED_OVER_SECONDS = 2.0


REQUEST_NEXT_SECONDS = 0.01


class WriteTurn:
    def __init__(self) -> None:
        self._held = False
        self._requests: deque[asyncio.Future[None]] = deque()
        self._jobs: deque[tuple[asyncio.Future[None], float]] = deque()
        self._job_went_first = False
        self._by_request = False
        self._kept: asyncio.TimerHandle | None = None

    def locked(self) -> bool:
        return self._held

    async def __aenter__(self) -> None:
        request = foreground.serving()
        if not self._held:
            self._held = True
            self._by_request = request
            return
        if request and self._kept is not None:
            self._kept.cancel()
            self._kept = None
            self._by_request = True
            return
        waiting: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        if request:
            self._requests.append(waiting)
        else:
            self._jobs.append((waiting, time.monotonic()))
        try:
            await waiting
        except asyncio.CancelledError:
            if waiting.done() and not waiting.cancelled():
                self._pass_on()
            raise

    async def __aexit__(self, *failure: object) -> None:
        self._pass_on()

    def _pass_on(self) -> None:
        self._forget_the_gone()
        if (
            self._by_request
            and REQUEST_NEXT_SECONDS > 0
            and self._jobs
            and not self._requests
            and time.monotonic() - self._jobs[0][1] < JOB_PASSED_OVER_SECONDS
        ):
            self._by_request = False
            self._kept = asyncio.get_running_loop().call_later(
                REQUEST_NEXT_SECONDS, self._kept_long_enough
            )
            return
        self._give()

    def _kept_long_enough(self) -> None:
        self._kept = None
        self._forget_the_gone()
        self._give()

    def _forget_the_gone(self) -> None:
        while self._requests and self._requests[0].done():
            self._requests.popleft()
        while self._jobs and self._jobs[0][0].done():
            self._jobs.popleft()

    def _give(self) -> None:
        job_first = (
            bool(self._requests and self._jobs)
            and not self._job_went_first
            and time.monotonic() - self._jobs[0][1] >= JOB_PASSED_OVER_SECONDS
        )
        self._job_went_first = job_first
        self._by_request = bool(self._requests) and not job_first
        if self._by_request:
            self._requests.popleft().set_result(None)
        elif self._jobs:
            self._jobs.popleft()[0].set_result(None)
        else:
            self._held = False


TIMED_WRITES: ContextVar[WriterTime | None] = ContextVar("db_timed_writes", default=None)


@contextmanager
def timed_writes() -> Iterator[WriterTime]:
    held = WriterTime()
    token = TIMED_WRITES.set(held)
    try:
        yield held
    finally:
        TIMED_WRITES.reset(token)


class PagePacer:
    def __init__(
        self,
        first: int,
        *,
        most: int,
        least: int = 1,
        target_ms: float = PAGE_HOLD_TARGET_MS,
        apart: bool = False,
    ) -> None:
        self.size = max(least, min(most, first))
        self.pause = 0.0
        self._least = least
        self._most = most
        self._target_ms = target_ms
        self._apart = apart
        self._latest: tuple[int, float] | None = None
        self._other: tuple[int, float] | None = None
        self._stuck = 0

    def held(self, held_ms: float, *, carried: int | None = None) -> None:
        self.pause = held_ms * PAGE_PAUSE_SHARE / 1000
        size = self.size if carried is None else min(carried, self.size)
        if size <= 0:
            return
        wanted = size * self._target_ms / max(held_ms, 1.0)
        if self._apart:
            wanted = max(wanted, self._uncut(size, held_ms))
            if size == self.size == self._least and wanted < size + 1:
                if self._stuck % TRY_LARGER_EVERY == 0:
                    wanted = 2 * size
                self._stuck += 1
        grown = self.size if size < self.size else 2 * self.size
        self.size = int(max(self._least, min(self._most, grown, wanted)))

    def _uncut(self, page: int, held_ms: float) -> float:
        if self._latest is not None and self._latest[0] != page:
            self._other = self._latest
        self._latest = (page, held_ms)
        if self._other is None:
            return 0.0
        size, other_ms = self._other
        each_ms = (held_ms - other_ms) / (page - size)
        if held_ms - each_ms * page <= self._target_ms:
            return 0.0
        return self._target_ms / each_ms if each_ms > 0 else 2.0 * max(page, size)


def _writer_still_held(
    connection: _JudgedWriter, began: float, every: float, next_one: list[asyncio.TimerHandle]
) -> None:
    statement, statement_ms = connection.costliest()
    committing = connection.committing
    running_ms = 0.0 if committing is None else (time.monotonic() - committing) * 1000
    log.debug(
        "db.writer_held",
        seconds=round(time.monotonic() - began, 1),
        statements=connection.statements,
        statement=statement,
        statement_ms=round(statement_ms),
        statements_ms=round(connection.statements_ms),
        commit_ms=round(connection.commit_ms + running_ms),
    )
    next_one[:] = [
        asyncio.get_running_loop().call_later(
            every, _writer_still_held, connection, began, every, next_one
        )
    ]


async def keep_the_log_folded(
    database: Database,
    stop: asyncio.Event,
    *,
    interval: float = CHECKPOINT_INTERVAL_SECONDS,
    look: float = LOG_LOOK_SECONDS,
    copy_at: int = COPY_BACK_AT_BYTES,
    must_copy_at: int = MUST_COPY_AT_BYTES,
) -> None:
    step = min(look, interval)
    looks_per_fold = max(1, round(interval / step))
    looks = 0
    while not stop.is_set():
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=step)
        if stop.is_set():
            return
        looks += 1
        if database.damage.writing_stopped:
            continue
        try:
            before = await asyncio.to_thread(_log_bytes, database.path)
            if looks < looks_per_fold or database.writer_is_held():
                await _copy_back_past(database, before, copy_at, must_copy_at)
                continue
            folded, remaining = await database.fold_the_log_back(between_writes=True)
            if remaining < 0:
                continue
            looks = 0
            after = await asyncio.to_thread(_log_bytes, database.path)
            _say_folded(folded, before, after, remaining)
        except Exception:
            log.exception("db.log_fold_failed")


async def _copy_back_past(database: Database, size: int, copy_at: int, must_copy_at: int) -> None:
    if size >= must_copy_at:
        await database.copy_the_log_back()
    elif size >= copy_at:
        await database.copy_the_log_back(between_writes=True)


def _say_folded(folded: bool, before: int, after: int, remaining: int) -> None:
    if folded and before - after >= RECLAIM_WORTH_SAYING_BYTES:
        log.info(
            "db.log_folded",
            reclaimed_mb=round((before - after) / 1_000_000, 1),
            log_mb=round(after / 1_000_000, 1),
        )
    elif not folded:
        log.debug("db.log_busy", log_mb=round(after / 1_000_000, 1), pages=remaining)
