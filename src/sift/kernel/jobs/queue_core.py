# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every part of the queue shares: the database, the clock, and the one door its writes use."""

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

#: The longest a whole-table work summary stays true: `WorkAhead`'s five seconds, for one dashboard.
SUMMARY_FRESH_FOR_SECONDS = 5

#: How long the last claim's types at their cap are believed, when nothing has claimed since.
FULL_FRESH_FOR_SECONDS = 60

#: A read of every live row that cost this much or more is kept for `KEPT_FOR_COST` times what it
#: cost, so however long the queue it takes at most a tenth of the time of the screens that poll
#: it, and never for longer than the longest. A cheaper read is read every time.
KEPT_FROM_SECONDS = 0.1
KEPT_FOR_COST = 10
KEPT_LONGEST_SECONDS = 10.0

log = get_logger(__name__)

#: The urgency of the job running in this task, if any: what a settle it asks for inherits.
ASKED_AT: ContextVar[int | None] = ContextVar("jobs_asked_at", default=None)


#: The storage each asset is read from, by lane key: None for no library folder, left out if unknown.
StoragesOf = Callable[[Sequence[str]], Awaitable[Mapping[str, str | None]]]


class Arrival(NamedTuple):
    """A row just queued, as much of it as says whether a worker could take it now."""

    job_type: str
    family: str
    timing: str | None
    run_after: int | None
    #: A walk the claim may run beside one at its type's cap: some named files, one folder, or a
    #: whole root a person pressed.
    beside_the_cap: bool = False


def arrival_of(
    job_type: str, family: str, timing: str | None, run_after: int | None, payload: str
) -> Arrival:
    """The row just queued, `payload` as it was written."""
    named = json.loads(payload)
    walk = "root_id" in named and "asset_id" not in named
    beside = walk and (timing == AT_NOW or "paths" in named or "folder_id" in named)
    return Arrival(job_type, family, timing, run_after, beside)


@dataclass(slots=True)
class _Kept:
    """One read's last answer, when it was taken and what it cost."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    #: The loop the lock belongs to: a lock used on another loop is replaced (the tests' loops).
    loop: asyncio.AbstractEventLoop | None = None
    answer: Any = None
    taken: float = 0.0
    cost: float = 0.0
    refreshing: asyncio.Task[None] | None = None


class QueueCore:
    """The state every part of the queue shares, one per database."""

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
        #: Whether each kind of work is switched off or can run here; a bare board allows all.
        self._switchboard = switchboard or Switchboard()
        self._work_summary: tuple[float, WorkSummary, float] | None = None
        self._kept: dict[tuple[object, ...], _Kept] = {}
        #: The types whose family cannot run here, and when that was asked (`_not_ready_types`).
        self._not_ready: tuple[int, frozenset[str]] | None = None
        #: Who is told that running jobs were asked to stop (`listen_for_stops`).
        self._stop_listeners: list[Callable[[Sequence[str]], None]] = []
        self._work_listeners: list[Callable[[], None]] = []
        #: Who is told rows may have become claimable with no arrival to name (`listen_for_anything`).
        self._anything_listeners: list[Callable[[], None]] = []
        #: Who is told a row was put off to a moment of its own (`listen_for_retime`).
        self._retime_listeners: list[Callable[[], None]] = []
        self._end_listeners: list[Callable[[], None]] = []
        self._run_end_listeners: list[Callable[[], None]] = []
        self._quiet_seen: tuple[int, QuietHold] | None = None
        #: The types at their cap as the last claim found them, and when: work of one wakes nobody,
        #: since the worker that ends the running one claims next.
        self._full: tuple[int, frozenset[str]] | None = None
        #: Why the last claim took nothing (`queue_claim.STOPPED_*`), and the kinds it held (`HELD_*`).
        self.claim_stopped: str | None = None
        self.held_by: dict[str, str] = {}
        #: How a row's storage is looked up as it is queued; None writes none.
        self.storages_of: StoragesOf | None = None
        #: The types seen to give way, whose rows wait for their file's storage; no other's do.
        self.reads_its_file: set[str] = set()
        #: The last look for tasks a pause leaves free: when, for what, and those found.
        self._free_seen: tuple[int, object, tuple[tuple[str, str, int], ...]] | None = None
        #: Claims since the background last had one (`BACKGROUND_TURN`).
        self._since_background = 0
        #: The types whose every run writes a history line, and their task (`record_runs_of`).
        self._runs_recorded: dict[str, tuple[str, str, str]] = {}
        #: Those of them whose run with nothing to say writes none.
        self._quiet_unrecorded: set[str] = set()
        #: Who is told that a job of a type has settled, and whether once (`listen_for_settled`).
        self._settled_listeners: dict[str, list[tuple[Callable[[str], Awaitable[None]], bool]]] = {}
        self._settled_at_start: list[Row] = []
        #: Who is told, once a cancel, that work of a type was canceled (`listen_for_canceled`).
        self._canceled_listeners: dict[str, list[Callable[[], Awaitable[None]]]] = {}
        #: Who is told what kinds of work and products a person called off as a whole.
        self._called_off_listeners: list[Callable[[set[str], set[str]], Awaitable[None]]] = []
        #: Finished jobs whose settle waits on a busy database: never reclaimed meanwhile.
        self.settling: set[str] = set()
        #: The jobs held by a worker of this process, each with its worker, and when the last
        #: heartbeat of each landed.
        self.in_hand: dict[tuple[str, str], int] = {}
        #: The running jobs the last pause still waits for, and who hears that it waits for none.
        self._pausing: set[str] = set()
        self._pause_listeners: list[Callable[[], None]] = []

    def _now(self) -> int:
        return int(self._clock())

    @property
    def switchboard(self) -> Switchboard:
        """The board this queue consults, read by the worker pool and by the passes screen."""
        return self._switchboard

    def _writing(self) -> AbstractAsyncContextManager[Connection]:
        """A write to the queue, every admin's dashboard told once it lands. Every write but the
        heartbeat (nothing on screen, every few seconds per job) goes through this."""
        return telling(self._db, EVERY_ADMIN, About.JOBS)

    async def _kept_read(self, key: tuple[object, ...], read: Callable[[], Awaitable[Any]]) -> Any:
        """`read`'s answer, kept by what it cost (`KEPT_FROM_SECONDS`): a cheap read is exact; a
        read of a long queue is answered from what was kept and read again behind the answer once
        it is older than `KEPT_FOR_COST` times its cost, so no request waits for it but the first.
        Callers asking together share one read."""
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
        """What quiet hours held back when last asked; None once the hour it named has come."""
        if self._quiet_seen is None:
            return None
        hold = self._quiet_seen[1]
        over = not hold.open and hold.opens_at is not None and hold.opens_at <= self._now()
        return None if over else hold

    def _claimable_now(self, arrival: Arrival) -> bool:
        """Whether the claim could take this row now, from what the queue already knows without a
        read: its moment, and quiet hours and readiness as last asked. A wrong no
        costs one idle poll, so what is not known counts as claimable."""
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
        """Tell every listener once per row queued that a worker could take now: one idle worker
        claims each, and a row that must wait wakes nobody. A listener that raises is logged."""
        arrived = list(arrivals)
        self._look_again_for_free_ones()
        for _ in [arrival for arrival in arrived if self._claimable_now(arrival)]:
            _tell(self._work_listeners)
        if any(
            arrival.run_after is not None and arrival.run_after > self._now() for arrival in arrived
        ):
            _tell(self._retime_listeners)

    def _work_arrived_unknown(self) -> None:
        """Rows may have become claimable that no arrival names (a retry, a resume, a reclaim):
        every idle worker claims."""
        self._look_again_for_free_ones()
        _tell(self._anything_listeners)

    def _look_again_for_free_ones(self) -> None:
        # Only where the last found none: each look walks the tasks a pause holds.
        if self._free_seen is not None and not self._free_seen[2]:
            self._free_seen = None

    def listen_for_anything(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear `_work_arrived_unknown`. Returns the call that stops it."""
        return _listen(self._anything_listeners, listener)

    def listen_for_retime(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear of a row queued to wait for a moment of its own, which an idle worker's wait for
        the next due row must now count. Returns the call that stops it."""
        return _listen(self._retime_listeners, listener)

    def listen_for_ends(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear, once a write, that rows of any type settled. Returns the call that stops it."""
        return _listen(self._end_listeners, listener)

    def listen_for_run_ends(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear that a whole run ended. Returns the call that stops it."""
        return _listen(self._run_end_listeners, listener)

    def _pause_waits_for(self, held: set[str]) -> None:
        """A pause was asked: it lands once none of these running jobs is in a worker's hand."""
        self._pausing = held & {job_id for job_id, _worker in self.in_hand}
        if not self._pausing:
            self._say_a_pause_landed()

    def put_down(self, job_id: str, worker_id: str) -> None:
        """A worker is done with a job, which may be the last one a pause waited for."""
        del self.in_hand[job_id, worker_id]
        if job_id in self._pausing:
            self._pausing.discard(job_id)
            if not self._pausing:
                self._say_a_pause_landed()

    def listen_for_pauses(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Hear that the last job a pause waited for has stopped. Returns the call that stops it."""
        return _listen(self._pause_listeners, listener)

    def _say_a_pause_landed(self) -> None:
        # Told as an end is: nothing moves after it, and what was counted while files did is wrong.
        _tell(self._pause_listeners)
        announce_now(EVERY_ADMIN, About.ENDED)

    def _say_a_run_ended(self) -> None:
        # Before the page, which reads as it is told.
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
    """A kept read taken again behind its answer; a failure keeps the old answer, logged."""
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
