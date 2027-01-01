# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.db import Connection, Database, Row
from sift.kernel.jobs.queue_rows import WorkSummary
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET
from sift.kernel.jobs.switchboard import QuietHold, Switchboard
from sift.kernel.log import get_logger

SUMMARY_FRESH_FOR_SECONDS = 5

FULL_FRESH_FOR_SECONDS = 60

KEPT_FROM_SECONDS = 0.1
KEPT_FOR_COST = 10
KEPT_LONGEST_SECONDS = 10.0

log = get_logger(__name__)

ASKED_AT: ContextVar[int | None] = ContextVar("jobs_asked_at", default=None)


StoragesOf = Callable[[Sequence[str]], Awaitable[Mapping[str, str | None]]]


class Arrival(NamedTuple):
    job_type: str
    family: str
    timing: str | None
    run_after: int | None
    beside_the_cap: bool = False


def arrival_of(
    job_type: str, family: str, timing: str | None, run_after: int | None, payload: str
) -> Arrival:
    named = json.loads(payload)
    walk = "root_id" in named and "asset_id" not in named
    beside = walk and (timing == AT_NOW or "paths" in named or "folder_id" in named)
    return Arrival(job_type, family, timing, run_after, beside)


@dataclass(slots=True)
class _Kept:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    loop: asyncio.AbstractEventLoop | None = None
    answer: Any = None
    taken: float = 0.0
    cost: float = 0.0
    refreshing: asyncio.Task[None] | None = None


class QueueCore:
    def __init__(
        self,
        database: Database,
        *,
        clock: Callable[[], float] = time.time,
        summary_fresh_for: int = SUMMARY_FRESH_FOR_SECONDS,
        switchboard: Switchboard | None = None,
    ) -> None:
        self._db = database
        self._clock = clock
        self._summary_fresh_for = summary_fresh_for
        self._switchboard = switchboard or Switchboard()
        self._work_summary: tuple[float, WorkSummary, float] | None = None
        self._kept: dict[tuple[object, ...], _Kept] = {}
        self._not_ready: tuple[int, frozenset[str]] | None = None
        self._stop_listeners: list[Callable[[Sequence[str]], None]] = []
        self._work_listeners: list[Callable[[], None]] = []
        self._anything_listeners: list[Callable[[], None]] = []
        self._retime_listeners: list[Callable[[], None]] = []
        self._end_listeners: list[Callable[[], None]] = []
        self._run_end_listeners: list[Callable[[], None]] = []
        self._quiet_seen: tuple[int, QuietHold] | None = None
        self._full: tuple[int, frozenset[str]] | None = None
        self.claim_stopped: str | None = None
        self.held_by: dict[str, str] = {}
        self.storages_of: StoragesOf | None = None
        self.reads_its_file: set[str] = set()
        self._free_seen: tuple[int, object, tuple[tuple[str, str, int], ...]] | None = None
        self._since_background = 0
        self._runs_recorded: dict[str, tuple[str, str, str]] = {}
        self._quiet_unrecorded: set[str] = set()
        self._settled_listeners: dict[str, list[tuple[Callable[[str], Awaitable[None]], bool]]] = {}
        self._settled_at_start: list[Row] = []
        self._canceled_listeners: dict[str, list[Callable[[], Awaitable[None]]]] = {}
        self._called_off_listeners: list[Callable[[set[str], set[str]], Awaitable[None]]] = []
        self.settling: set[str] = set()
        self.in_hand: dict[tuple[str, str], int] = {}
        self._pausing: set[str] = set()
        self._pause_listeners: list[Callable[[], None]] = []

    def _now(self) -> int:
        return int(self._clock())

    @property
    def switchboard(self) -> Switchboard:
        return self._switchboard

    def _writing(self) -> AbstractAsyncContextManager[Connection]:
        return telling(self._db, EVERY_ADMIN, About.JOBS)

    async def _kept_read(self, key: tuple[object, ...], read: Callable[[], Awaitable[Any]]) -> Any:
        kept = self._kept.setdefault(key, _Kept())
        if kept.cost >= KEPT_FROM_SECONDS:
            fresh = min(KEPT_LONGEST_SECONDS, kept.cost * KEPT_FOR_COST)
            if time.monotonic() - kept.taken >= fresh and (
                kept.refreshing is None or kept.refreshing.done()
            ):
                kept.refreshing = asyncio.create_task(_read_again(kept, read))
            return kept.answer
        running = asyncio.get_running_loop()
        if kept.loop is not running:
            kept.lock, kept.loop = asyncio.Lock(), running
        async with kept.lock:
            if kept.cost < KEPT_FROM_SECONDS:
                await _read_into(kept, read)
            return kept.answer

    def _hold_seen(self) -> QuietHold | None:
        if self._quiet_seen is None:
            return None
        hold = self._quiet_seen[1]
        over = not hold.open and hold.opens_at is not None and hold.opens_at <= self._now()
        return None if over else hold

    def _claimable_now(self, arrival: Arrival) -> bool:
        if arrival.run_after is not None and arrival.run_after > self._now():
            return False
        quiet = self._hold_seen()
        if (
            quiet is not None
            and not quiet.open
            and (
                arrival.timing == AT_QUIET
                or (arrival.timing is None and arrival.job_type in quiet.types)
            )
        ):
            return False
        if (
            self._full is not None
            and not arrival.beside_the_cap
            and self._now() - self._full[0] < FULL_FRESH_FOR_SECONDS
            and arrival.job_type in self._full[1]
        ):
            return False
        return self._not_ready is None or arrival.job_type not in self._not_ready[1]

    def _work_arrived(self, arrivals: Iterable[Arrival]) -> None:
        arrived = list(arrivals)
        self._look_again_for_free_ones()
        for _ in [arrival for arrival in arrived if self._claimable_now(arrival)]:
            _tell(self._work_listeners)
        if any(
            arrival.run_after is not None and arrival.run_after > self._now() for arrival in arrived
        ):
            _tell(self._retime_listeners)

    def _work_arrived_unknown(self) -> None:
        self._look_again_for_free_ones()
        _tell(self._anything_listeners)

    def _look_again_for_free_ones(self) -> None:
        if self._free_seen is not None and not self._free_seen[2]:
            self._free_seen = None

    def listen_for_anything(self, listener: Callable[[], None]) -> Callable[[], None]:
        return _listen(self._anything_listeners, listener)

    def listen_for_retime(self, listener: Callable[[], None]) -> Callable[[], None]:
        return _listen(self._retime_listeners, listener)

    def listen_for_ends(self, listener: Callable[[], None]) -> Callable[[], None]:
        return _listen(self._end_listeners, listener)

    def listen_for_run_ends(self, listener: Callable[[], None]) -> Callable[[], None]:
        return _listen(self._run_end_listeners, listener)

    def _pause_waits_for(self, held: set[str]) -> None:
        self._pausing = held & {job_id for job_id, _worker in self.in_hand}
        if not self._pausing:
            self._say_a_pause_landed()

    def put_down(self, job_id: str, worker_id: str) -> None:
        del self.in_hand[job_id, worker_id]
        if job_id in self._pausing:
            self._pausing.discard(job_id)
            if not self._pausing:
                self._say_a_pause_landed()

    def listen_for_pauses(self, listener: Callable[[], None]) -> Callable[[], None]:
        return _listen(self._pause_listeners, listener)

    def _say_a_pause_landed(self) -> None:
        _tell(self._pause_listeners)
        announce_now(EVERY_ADMIN, About.ENDED)

    def _say_a_run_ended(self) -> None:
        _tell(self._run_end_listeners)
        announce_now(EVERY_ADMIN, About.ENDED)


def _listen(
    listeners: list[Callable[[], None]], listener: Callable[[], None]
) -> Callable[[], None]:
    listeners.append(listener)

    def unlisten() -> None:
        if listener in listeners:
            listeners.remove(listener)

    return unlisten


async def _read_into(kept: _Kept, read: Callable[[], Awaitable[Any]]) -> None:
    began = time.monotonic()
    kept.answer = await read()
    kept.taken = time.monotonic()
    kept.cost = kept.taken - began


async def _read_again(kept: _Kept, read: Callable[[], Awaitable[Any]]) -> None:
    try:
        async with kept.lock:
            await _read_into(kept, read)
    except Exception:
        log.exception("job.kept_read_failed")


def _tell(listeners: list[Callable[[], None]]) -> None:
    for listener in list(listeners):
        try:
            listener()
        except Exception:
            log.exception("job.work_listener_failed")
