# SPDX-License-Identifier: AGPL-3.0-or-later
"""How much work each kind has that has not been made into a job yet: a bar's denominator.

Counted from what Sift records as done; an old answer is served while one count runs behind it."""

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
"""How many files are waiting for one kind of work, and have no job for it yet."""

KindCounter = Callable[[], Awaitable[Mapping[str, int]]]
"""The same, split by the files' media kind (`video`, `image`, `gif`)."""


@dataclass(frozen=True, slots=True)
class Standing:
    """One kind of work at one moment, and whether what nothing is on its way for needs a run of
    its task (True) or is handed out by itself."""

    owed: Owed
    on_request: bool = True


TogetherCounter = Callable[[], Awaitable[Mapping[str, Standing]]]
"""Several kinds of work counted at one moment, by job type."""

#: The dashboard re-reads several times a second during an import; a backlog moves slowly.
FRESH_FOR_SECONDS = 5.0

#: An answer is reused for at least ten times what counting it last cost.
COUNTING_SHARE = 0.1


@dataclass(frozen=True, slots=True)
class Ahead:
    """One count of what is still to come, every part of it taken on the same cycle."""

    waiting: dict[str, int] = field(default_factory=dict)
    """Files waiting for each kind of work that have no job for it yet. See `WorkAhead.waiting`."""
    by_kind: dict[str, dict[str, int]] = field(default_factory=dict)
    """What is waiting, split by media kind. See `WorkAhead.waiting_by_kind`."""
    done: dict[str, int] = field(default_factory=dict)
    """Files that have each kind of work, counted, where a counter can say."""
    coming: dict[str, int] = field(default_factory=dict)
    """Of what is waiting, what is handed out by itself later: files not read yet."""
    standing: dict[str, int] = field(default_factory=dict)
    """Of what is waiting, read files that only a run of their task reaches."""
    arriving: dict[str, dict[str, int]] = field(default_factory=dict)
    """The read files waiting that a live job is on its way to, by media kind."""
    lengths: dict[str, dict[int, int]] = field(default_factory=dict)
    """The videos of `by_kind` by their length in seconds, where a counter can say."""
    lengths_arriving: dict[str, dict[int, int]] = field(default_factory=dict)
    """The videos of `arriving`, the same."""
    unread: FilesToRead | None = None
    """What the folder walks have still to read, so a file is counted read or unread, never both."""
    settled: bool = True
    """False while a run has ended since this count and the count after it is still running."""
    recount_in: float | None = None
    """While not settled, the seconds until the count after the run's end lands, as the last
    count took; None when settled, and before the first count lands."""
    ended: frozenset[str] = frozenset()
    """The kinds of work a job of which has ended since this count: only theirs is it wrong for."""
    asked_anew: frozenset[str] = frozenset()
    """The kinds a press has given other files to do since this count, which says nothing of them."""
    counted_at: float = 0.0
    """When this count began, in wall seconds."""
    known: bool = True
    """False before this process's first count has landed: every count in it is empty, and that
    count is under way."""


@dataclass(frozen=True, slots=True)
class Run:
    """How big one kind's current run is, and how much of it is finished."""

    total: int
    done: int
    left: int


class WorkAhead:
    """What is still to come per job type, counted rarely and shared by everything that asks."""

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
        #: None while no answer can be handed out (nothing counted, or `observe` found it wrong).
        self._asked_at: float | None = None
        #: What the last whole count cost, in seconds. See `COUNTING_SHARE`.
        self._cost = 0.0
        #: The one running count, and how often the answer was wrong when it began.
        self._counting: asyncio.Task[None] | None = None
        self._asked_anew: frozenset[str] = frozenset()
        self._counting_from = -1
        self._counting_began = 0.0
        self._counting_finished: dict[str, int] = {}
        self._wrong = 0
        #: Whether any count has landed, whether an answer known wrong was handed out since, and
        #: how often the answer was wrong when the last count to land began.
        self._counted_once = False
        self._handed_unsettled = False
        self._read_since = False
        self._landed = -1
        self._counted_at = 0.0
        #: What made the answer wrong and a page waits to see (a run's end, a press, the first
        #: count), how many there were when the running count began, and when one was last told.
        self._ends = 1
        self._counting_ends = self._told_ends = 0
        self._runs: dict[str, int] = {}
        #: Finished jobs per kind at the count and now, and the kinds busy now (`observe`).
        self._finished_when_counted: dict[str, int] = {}
        self._finished_now: dict[str, int] = {}
        self._busy_now: frozenset[str] = frozenset()

    def register(self, job_type: str, counter: Counter) -> None:
        """Say how to count what is waiting for one kind of work; a second call replaces it."""
        self._counters[job_type] = counter

    def register_together(self, counter: TogetherCounter) -> None:
        """Count several kinds of work at one moment: what each has done, left and on its way."""
        self._together.append(counter)

    def register_done(self, job_type: str, counter: Counter) -> None:
        """Say how to count the files that have this work: with what is left, a bar's whole."""
        # Without one, a finished library's bar is nought over nought and draws empty.
        self._done_counters[job_type] = counter

    def register_kinds(self, job_type: str, counter: KindCounter) -> None:
        """Say how to split waiting work by media kind, a mix the time estimate prices by."""
        self._kind_counters[job_type] = counter

    async def counted(self, *, wait: bool = True) -> Ahead:
        """Waiting, wanted and the media split from one count, so all three share a cycle. With
        `wait` False even a process's first read is answered immediately, said not `known`."""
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
        """What the walks had still to read at `counted`, and whether one waits uncounted now."""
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
        """Waiting work per media kind, on the same cycle as `waiting`."""
        return (await self.counted()).by_kind

    async def waiting(self) -> dict[str, int]:
        """Files waiting per kind with no job yet; a failed counter is absent, never nought."""
        return (await self.counted()).waiting

    def observe(self, busy: Iterable[str], finished: Mapping[str, int]) -> None:
        """Note what the queue finished and holds; a run ended since the count makes it wrong."""
        # A moved finished count, not a busy-to-idle edge, so a run shorter than two reads counts.
        now_busy = frozenset(busy)

        def moved(since: Mapping[str, int]) -> bool:
            return any(
                kind not in now_busy and since.get(kind) != done for kind, done in finished.items()
            )

        # A run ending after the running count began makes both answers wrong; one ending
        # before leaves that count right, or every read during a count would restart it.
        if self._counting is not None and moved(self._counting_finished):
            self._asked_at = None
            self._wrong += 1
        elif moved(self._finished_when_counted):
            self._asked_at = None
        self._busy_now = now_busy
        self._finished_now = dict(finished)

    def moved_by_hand(self, *asked_anew: str) -> None:
        """What is waiting was changed by a press and not by a job, which `observe` cannot see: the
        answer is wrong, and so is that of a count already running. The kinds `asked_anew` have
        other files to do now, so the old answer is not theirs even while a count runs."""
        self._asked_anew |= {*asked_anew}
        self._asked_at = None
        self._wrong += 1
        self._ends += 1

    def run_ended(self) -> None:
        """A run ended: the count after it is told as an end is, so the page that read the count
        from before it reads again whatever its pace."""
        self._ends += 1

    async def _ask(self, *, wait: bool = True) -> None:
        """Ensure an answer. Once there is one, a read never waits: an old answer is served while
        a count runs behind it, and one a run's end made wrong is served unsettled until the count
        begun after that end lands and the Tasks page is told to read again. Without `wait` the
        first read is told the same way once the first count lands."""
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
        # Only the first read of a process that waits: there is nothing yet to hand out.
        needed = self._wrong
        while True:
            task, began = self._counting, self._counting_from
            if task is None:
                # One begun at or after `needed` may have landed while this read slept.
                if self._landed >= needed:
                    return
                task, began = self._begin(), self._wrong
            # Shielded: a reader leaving must not cancel the count others wait for.
            await asyncio.shield(task)
            if began >= needed:
                return

    def _recount_in(self) -> float:
        """Seconds until the running count lands, at what the last one took; at least one."""
        spent = monotonic() - self._counting_began if self._counting is not None else 0.0
        return max(1.0, self._cost - spent)

    def _begin(self) -> asyncio.Task[None]:
        """Start the one count. Only ever called with none running."""
        self._counting_began = monotonic()
        # Finished as of the start, so a run ending during the count still shows as moved.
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
        # Found wrong again while it ran: newest, not settled, and counted again immediately.
        if self._wrong != wrong:
            self._begin()
            return
        self._asked_at, self._asked_anew = started, frozenset()
        ended, self._told_ends = self._counting_ends > self._told_ends, self._counting_ends
        if self._handed_unsettled:
            self._handed_unsettled = False
            # Whoever was handed the unsettled answer reads again; nothing else would ask.
            announce_now(EVERY_ADMIN, About.JOBS)
            # Once an end: a pass is idle for a moment between two of its files all through an
            # import, and a page told of each would never stop reading.
            if ended:
                announce_now(EVERY_ADMIN, About.ENDED)
        elif self._read_since and before != (self._answer, self._done, unread):
            # Counted behind a read that was handed the count before: with nothing running, no other
            # change would send that page to read this one.
            announce_now(EVERY_ADMIN, About.JOBS)
        self._read_since = False

    async def _count(self, counters: Mapping[str, Counter]) -> dict[str, int]:
        counted: dict[str, int] = {}
        for job_type, counter in counters.items():
            try:
                counted[job_type] = max(0, await counter())
            # One broken counter must not blind the rest (see `waiting`).
            except Exception as exc:
                log.warning("work_ahead.counter_failed", job_type=job_type, error=str(exc))
        return counted

    async def _at_one_moment(self) -> dict[str, tuple[Owed, bool]]:
        """Every kind the counters of several count, each with whether it waits for a run."""
        found: dict[str, tuple[Owed, bool]] = {}
        for counter in self._together:
            try:
                for job_type, one in (await counter()).items():
                    found[job_type] = (one.owed, one.on_request)
            # One broken counter must not blind the rest (see `waiting`).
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
            # One broken counter must not blind the rest (see `waiting`).
            except Exception as exc:
                log.warning("work_ahead.counter_failed", job_type=job_type, error=str(exc))
        return split

    def run_of(self, job_type: str, *, left: int, done_already: int, busy: bool) -> Run:
        """The run of a kind nothing counts the finished files of: a size fixed at its start that
        only grows, so `done` never falls."""
        if not busy:
            self._runs.pop(job_type, None)
            return Run(total=left, done=0, left=left)

        total = max(self._runs.get(job_type, done_already + left), left)
        self._runs[job_type] = total
        return Run(total=total, done=total - left, left=left)
