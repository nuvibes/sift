# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from time import monotonic, time

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.content.identity_owed import Owed
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.log import get_logger

log = get_logger(__name__)

Counter = Callable[[], Awaitable[int]]

KindCounter = Callable[[], Awaitable[Mapping[str, int]]]


@dataclass(frozen=True, slots=True)
class Standing:
    owed: Owed
    on_request: bool = True


TogetherCounter = Callable[[], Awaitable[Mapping[str, Standing]]]

FRESH_FOR_SECONDS = 5.0

COUNTING_SHARE = 0.1


@dataclass(frozen=True, slots=True)
class Ahead:
    waiting: dict[str, int] = field(default_factory=dict)
    by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    done: dict[str, int] = field(default_factory=dict)
    coming: dict[str, int] = field(default_factory=dict)
    standing: dict[str, int] = field(default_factory=dict)
    arriving: dict[str, dict[str, int]] = field(default_factory=dict)
    lengths: dict[str, dict[int, int]] = field(default_factory=dict)
    lengths_arriving: dict[str, dict[int, int]] = field(default_factory=dict)
    unread: FilesToRead | None = None
    settled: bool = True
    recount_in: float | None = None
    ended: frozenset[str] = frozenset()
    asked_anew: frozenset[str] = frozenset()
    counted_at: float = 0.0
    known: bool = True


@dataclass(frozen=True, slots=True)
class Run:
    total: int
    done: int
    left: int


class WorkAhead:
    def __init__(
        self,
        *,
        fresh_for: float = FRESH_FOR_SECONDS,
        to_read: Callable[[], Awaitable[FilesToRead]] | None = None,
    ) -> None:
        self._counters: dict[str, Counter] = {}
        self._together: list[TogetherCounter] = []
        self._done: dict[str, int] = {}
        self._coming: dict[str, int] = {}
        self._to_read = to_read
        self._unread: FilesToRead | None = None
        self._standing: dict[str, int] = {}
        self._arriving: dict[str, dict[str, int]] = {}
        self._lengths: dict[str, dict[int, int]] = {}
        self._lengths_arriving: dict[str, dict[int, int]] = {}
        self._done_counters: dict[str, Counter] = {}
        self._kind_counters: dict[str, KindCounter] = {}
        self._by_kind: dict[str, dict[str, int]] = {}
        self._fresh_for = fresh_for
        self._answer: dict[str, int] = {}
        self._asked_at: float | None = None
        self._cost = 0.0
        self._counting: asyncio.Task[None] | None = None
        self._asked_anew: frozenset[str] = frozenset()
        self._counting_from = -1
        self._counting_began = 0.0
        self._counting_finished: dict[str, int] = {}
        self._wrong = 0
        self._counted_once = False
        self._handed_unsettled = False
        self._read_since = False
        self._landed = -1
        self._counted_at = 0.0
        self._ends = 1
        self._counting_ends = self._told_ends = 0
        self._runs: dict[str, int] = {}
        self._finished_when_counted: dict[str, int] = {}
        self._finished_now: dict[str, int] = {}
        self._busy_now: frozenset[str] = frozenset()

    def register(self, job_type: str, counter: Counter) -> None:
        self._counters[job_type] = counter

    def register_together(self, counter: TogetherCounter) -> None:
        self._together.append(counter)

    def register_done(self, job_type: str, counter: Counter) -> None:
        self._done_counters[job_type] = counter

    def register_kinds(self, job_type: str, counter: KindCounter) -> None:
        self._kind_counters[job_type] = counter

    async def counted(self, *, wait: bool = True) -> Ahead:
        await self._ask(wait=wait)
        settled = self._asked_at is not None
        known = self._counted_once
        return Ahead(
            settled=settled,
            known=known,
            counted_at=self._counted_at,
            recount_in=None if settled or not known else self._recount_in(),
            ended=frozenset(
                kind
                for kind, done in self._finished_now.items()
                if self._finished_when_counted.get(kind) != done
            ),
            asked_anew=self._asked_anew,
            waiting=dict(self._answer),
            by_kind={job_type: dict(kinds) for job_type, kinds in self._by_kind.items()},
            done=dict(self._done),
            coming=dict(self._coming),
            standing=dict(self._standing),
            arriving={job_type: dict(kinds) for job_type, kinds in self._arriving.items()},
            lengths={job_type: dict(one) for job_type, one in self._lengths.items()},
            lengths_arriving={one: dict(of) for one, of in self._lengths_arriving.items()},
            unread=self._unread,
        )

    async def unread_now(self, counted: Ahead) -> FilesToRead | None:
        if self._to_read is None or counted.unread is None:
            return None
        now = await self._to_read()
        return replace(
            now,
            by_kind=dict(counted.unread.by_kind),
            bytes=counted.unread.bytes,
            sized=counted.unread.sized,
        )

    async def waiting_by_kind(self) -> dict[str, dict[str, int]]:
        return (await self.counted()).by_kind

    async def waiting(self) -> dict[str, int]:
        return (await self.counted()).waiting

    def observe(self, busy: Iterable[str], finished: Mapping[str, int]) -> None:
        now_busy = frozenset(busy)

        def moved(since: Mapping[str, int]) -> bool:
            return any(
                kind not in now_busy and since.get(kind) != done for kind, done in finished.items()
            )

        if self._counting is not None and moved(self._counting_finished):
            self._asked_at = None
            self._wrong += 1
        elif moved(self._finished_when_counted):
            self._asked_at = None
        self._busy_now = now_busy
        self._finished_now = dict(finished)

    def moved_by_hand(self, *asked_anew: str) -> None:
        self._asked_anew |= {*asked_anew}
        self._asked_at = None
        self._wrong += 1
        self._ends += 1

    def run_ended(self) -> None:
        self._ends += 1

    async def _ask(self, *, wait: bool = True) -> None:
        if self._asked_at is not None:
            reuse_for = max(self._fresh_for, self._cost / COUNTING_SHARE)
            if monotonic() - self._asked_at >= reuse_for and self._counting is None:
                self._begin()
            self._read_since = self._counting is not None
            return
        if self._counted_once or not wait:
            self._handed_unsettled = True
            if self._counting is None:
                self._begin()
            return
        needed = self._wrong
        while True:
            task, began = self._counting, self._counting_from
            if task is None:
                if self._landed >= needed:
                    return
                task, began = self._begin(), self._wrong
            await asyncio.shield(task)
            if began >= needed:
                return

    def _recount_in(self) -> float:
        spent = monotonic() - self._counting_began if self._counting is not None else 0.0
        return max(1.0, self._cost - spent)

    def _begin(self) -> asyncio.Task[None]:
        self._counting_began = monotonic()
        self._counting_finished = dict(self._finished_now)
        self._counting_from = self._wrong
        self._counting_ends = self._ends
        task = asyncio.get_running_loop().create_task(
            self._recount(self._wrong, self._counting_finished), name="work_ahead.count"
        )
        self._counting = task
        return task

    async def _recount(self, wrong: int, finished: dict[str, int]) -> None:
        started, began = monotonic(), time()
        try:
            answer = await self._count(self._counters)
            done = await self._count(self._done_counters)
            by_kind = await self._split(self._kind_counters)
            apart = await self._at_one_moment()
            unread = await self._walks()
        finally:
            self._counting = None
        done = {one: n for one, n in done.items() if one in answer}
        before = (self._answer, self._done, self._unread)
        for job_type, (owed, _on_request) in apart.items():
            answer[job_type], done[job_type] = owed.waiting, owed.done
            by_kind[job_type] = {kind: n for kind, n in owed.left.items() if n > 0}
        self._answer, self._done, self._by_kind = answer, done, by_kind
        self._unread = unread
        self._coming = {
            one: owed.coming + (0 if on_request else owed.standing)
            for one, (owed, on_request) in apart.items()
        }
        self._standing = {
            one: owed.standing if on_request else 0 for one, (owed, on_request) in apart.items()
        }
        self._arriving = {
            one: {kind: n for kind, n in owed.under_way.items() if n > 0}
            for one, (owed, _on_request) in apart.items()
        }
        self._lengths = {one: dict(owed.lengths) for one, (owed, _on_request) in apart.items()}
        self._lengths_arriving = {
            one: dict(owed.lengths_under_way) for one, (owed, _on_request) in apart.items()
        }
        self._finished_when_counted = finished
        self._cost = monotonic() - started
        self._counted_once, self._landed, self._counted_at = True, wrong, began
        if self._wrong != wrong:
            self._begin()
            return
        self._asked_at, self._asked_anew = started, frozenset()
        ended, self._told_ends = self._counting_ends > self._told_ends, self._counting_ends
        if self._handed_unsettled:
            self._handed_unsettled = False
            announce_now(EVERY_ADMIN, About.JOBS)
            if ended:
                announce_now(EVERY_ADMIN, About.ENDED)
        elif self._read_since and before != (self._answer, self._done, unread):
            announce_now(EVERY_ADMIN, About.JOBS)
        self._read_since = False

    async def _count(self, counters: Mapping[str, Counter]) -> dict[str, int]:
        counted: dict[str, int] = {}
        for job_type, counter in counters.items():
            try:
                counted[job_type] = max(0, await counter())
            except Exception as exc:
                log.warning("work_ahead.counter_failed", job_type=job_type, error=str(exc))
        return counted

    async def _at_one_moment(self) -> dict[str, tuple[Owed, bool]]:
        found: dict[str, tuple[Owed, bool]] = {}
        for counter in self._together:
            try:
                for job_type, one in (await counter()).items():
                    found[job_type] = (one.owed, one.on_request)
            except Exception as exc:
                log.warning("work_ahead.counter_failed", error=str(exc))
        return found

    async def _walks(self) -> FilesToRead | None:
        try:
            return None if self._to_read is None else await self._to_read()
        except Exception as exc:
            log.warning("work_ahead.walks_failed", error=str(exc))
            return None

    async def _split(self, counters: Mapping[str, KindCounter]) -> dict[str, dict[str, int]]:
        split: dict[str, dict[str, int]] = {}
        for job_type, counter in counters.items():
            try:
                split[job_type] = {kind: n for kind, n in (await counter()).items() if n > 0}
            except Exception as exc:
                log.warning("work_ahead.counter_failed", job_type=job_type, error=str(exc))
        return split

    def run_of(self, job_type: str, *, left: int, done_already: int, busy: bool) -> Run:
        if not busy:
            self._runs.pop(job_type, None)
            return Run(total=left, done=0, left=left)

        total = max(self._runs.get(job_type, done_already + left), left)
        self._runs[job_type] = total
        return Run(total=total, done=total - left, left=left)
