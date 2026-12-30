# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many files may be read from one storage at the same time.

A network share collapses under concurrent seeking readers: a dozen together deliver about half
what two do, while the processor sits at a quarter. So the cap belongs to the STORAGE. Every read
of a library file takes a place in its storage's lane first, and a network lane has as many places
as that storage measured (two until it is), or the setting's number where one is set. A local
drive has no cap unless it measured worse with more readers (a spinning disk seeking between
them), or, never measured, the system says it has a seek penalty; an SSD keeps none. Each storage
has its own lane, so a read from a fast drive never waits behind a slow one's full lane.

**The lane is taken around the read, not around the job, and that is the whole design.** A job
that recognises faces reads a handful of frames and then computes for seconds; a job that
describes a picture reads once and then runs a model. Holding a lane for the job's whole life would
leave most of the workers idle for the length of every inference, so the lane is held for exactly
as long as the file is open. What the job count governs is the processor; what this governs is the
wire. The two are different resources, and a NAS install needs them counted apart: one knob
cannot be both.

**A place let go goes to a waiter**, never back to the reader that let it go: of one kind, the most
urgent job's, the oldest of equals, and the oldest of all in every `ORDINARY_TURN`th place that
would pass it, so no started job waits for ever. A reader taking its place again for every block (a swap's whole-file digest) would otherwise take it
back each time before anybody it woke has run, and two of them would hold both places of a
two-place share for the whole of their files.

**Three kinds of reader, and every fourth place to the kinds below.** A scan somebody or the
watcher asked for (`ahead_of_passes()`: a move, a rename, a pressed folder) is handed a place before
a reader that asked to go first (`first()`: a whole walk's reads, a swap somebody is watching), and
that before everything else (a probe, a picture, a fingerprint). Strictly so, the rest would wait
out a whole import; so of the places handed on while a lower kind also waits, every
`ORDINARY_TURN`th goes to the lower kinds, by the same rule.

**What a storage gives is recorded as it is read**: the bytes each read says it took
(`note_read`) over the time the lane had a reader in it, per minute for the last
`ACHIEVED_MINUTES`, so the screen can set what a share delivers against what it measured. While
anybody waits, each lane says once a minute how many hold its places, who waits, and the
minute's waits (`lanes.state`); each wait on its own only at Detailed (`lanes.waited`).

**A share somebody is watching from gives way.** A stream is read straight off its storage, not
through a place, and its first bytes queue on the link behind every file the lane's readers have
open; a take-in copy holds its place for a whole file. So while a stream from a storage is open
(`watching`), and for `VIEWING_LINGERS_SECONDS` after, its readers have half its places, never
none (`Lane.places`).
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Iterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sift.kernel import storage_memory
from sift.kernel.content.mounts import Storage, seek_penalty_of
from sift.kernel.log import get_logger, note_opened, note_storage_wait

log = get_logger(__name__)

#: How many files are read together from a network share nobody has measured or set: the number
#: seen to work, rather than a larger one nobody has shown holds.
NETWORK_READS_AT_A_TIME = 2

#: How many files are read together from a local spinning disk nobody has measured: each reader
#: past two costs every reader a seek.
SPINNING_READS_AT_A_TIME = 2

#: The most anybody may set by hand. Above this a share is being asked to do what the measurement
#: says it cannot; a person who wants more than this has a link nobody here has seen.
MAX_READS_AT_ONCE = 64

#: A wait worth reporting, in seconds: the same quarter second the loop and the pools warn at.
WAIT_WARN_SECONDS = 0.25

#: Of the places handed on while a lower kind of reader also waits, which one in how many goes to
#: the lower kinds. See the module docstring.
ORDINARY_TURN = 4

#: How long a claimed job that has not read yet counts for a place: past it, it does other work first.
EXPECTED_SECONDS = 2.0

#: Where reads hold a place for less than this, one job more than the places is claimed to wait for
#: the next: a place would otherwise stand empty for a claim's length between two short reads. And
#: how long that job waits before it gives way after all.
SHORT_READ_SECONDS = 0.25
AHEAD_SECONDS = 1.0

#: How urgent a read no job makes is, against the priorities jobs run at: somebody asked for it.
NO_JOB = 0

#: The kinds of reader, lowest first.
ORDINARY, FIRST, ASKED = 0, 1, 2

#: How often a lane with somebody waiting says so, in seconds.
REPORT_SECONDS = 60.0

#: How many whole minutes of reading the achieved rate is taken over.
ACHIEVED_MINUTES = 10

#: How long a share stays given way after a stream from it was asked for or closed, in seconds: a
#: player asks for its next range a moment after the last, and a place handed back between the two
#: would put that range's first bytes behind a whole file again.
VIEWING_LINGERS_SECONDS = 10.0

#: How long a read may wait for its storage's first answer, in seconds: a sleeping disk in a NAS
#: takes up to half a minute to spin up, and a share connects again after a quiet spell, first.
FIRST_ANSWER_SECONDS = 60.0

#: How long a read under way may go with nothing moving, in seconds: a block takes a fraction of a
#: second from a share that answers, and the longest honest pause is a second disk of a spanned
#: volume spinning up partway through a file.
NO_PROGRESS_SECONDS = 45.0

#: How long a tool killed while it reads may take to be gone, in seconds.
KILLED_GONE_SECONDS = 10.0

#: Reads given up on and still out, by storage key: that storage answers nothing new until they
#: return.
_STUCK: dict[str, int] = {}

#: What a job held for a storage that stopped answering says on its row.
STOPPED_ANSWERING = (
    "Waiting for the library folder to answer. The folder stopped answering during a read, so "
    "nothing was marked missing or unreadable."
)


class StoppedAnswering(Exception):
    """A read of `path` went unanswered past its allowance, or its storage has one still out."""

    def __init__(self, path: Path, storage: str) -> None:
        super().__init__(STOPPED_ANSWERING)
        self.path = path
        self.storage = storage


class Moved:
    """Handed to a read that reports progress, which calls it as bytes move (`where`: what it is
    reading now). Before the first call the read has `FIRST_ANSWER_SECONDS`; after each, `gap`."""

    __slots__ = ("abandoned", "at", "gap", "moved", "where")

    def __init__(self, gap: float) -> None:
        self.at = time.monotonic()
        self.gap = gap
        self.moved = False
        self.where: object = None
        #: Given up on: a read that can stop early does.
        self.abandoned = False

    def __call__(self, where: object = None) -> None:
        self.at = time.monotonic()
        self.moved = True
        if where is not None:
            self.where = where

    def deadline(self) -> float:
        return self.at + (self.gap if self.moved else FIRST_ANSWER_SECONDS)


def _storage_of_directory(directory: str) -> Storage:
    """Which storage a directory is on, remembered per storage (`storage_memory`): asked per read,
    so never put to the operating system per read."""
    return storage_memory.storage_of_folder(directory)


def storage_for(path: Path) -> Storage:
    """Which storage a file is on, by its folder."""
    return _storage_of_directory(str(path.parent))


def storage_key_of_folder(folder: Path) -> str:
    """The key of the lane a folder's files are read in, as `storage_for` names it."""
    return _storage_of_directory(str(folder)).key


@dataclass(slots=True)
class _Waiter:
    """A reader waiting for a place, and the priority of the job it reads for."""

    urgency: int
    place: asyncio.Future[None]


@dataclass
class Lane:
    """One storage's places, and who is waiting for one."""

    storage: Storage
    limit: int
    """How many may read together; zero means no cap."""
    active: int = 0
    waiting: int = 0
    waits: int = 0
    """How many reads had to wait at all."""
    worst_wait: float = 0.0
    #: Since the last `lanes.state`: the reads that waited, their seconds, and the longest.
    said_waits: int = 0
    said_waited: float = 0.0
    said_worst: float = 0.0
    #: Seconds waited in all, by readers of a kind above the ordinary and by the rest.
    urgent_wait: float = 0.0
    ordinary_wait: float = 0.0
    #: Who is waiting, oldest first, by kind (`ORDINARY`, `FIRST`, `ASKED`).
    _waiters: tuple[list[_Waiter], ...] = field(default_factory=lambda: ([], [], []))
    #: How many places went past an older waiter, by kind.
    _passed: list[int] = field(default_factory=lambda: [0, 0, 0])
    #: The jobs claimed to read here that have not yet (`expect`).
    _expected: dict[str, asyncio.TimerHandle] = field(default_factory=dict)
    #: How long a read holds a place here, in seconds, the latest weighing most.
    held_for: float = AHEAD_SECONDS
    #: Whether queued jobs may wait for this storage: then every place freed is said (`on_room`).
    rows_wait: bool = False
    #: The reads holding a place for a whole file start to end (`whole_file`), and who waits to.
    whole: int = 0
    _whole_waiters: deque[asyncio.Future[None]] = field(default_factory=deque)
    #: How many places were handed on while a lower kind also waited, by kind. See `_next`.
    _contested: list[int] = field(default_factory=lambda: [0, 0, 0])
    #: Bytes read here since Sift started, by what the reads said (`note_read`).
    bytes_read: int = 0
    #: Per minute of the clock (`time.monotonic() // 60`): bytes read and seconds with a reader in.
    _minutes: dict[float, list[float]] = field(default_factory=dict)
    #: Since when a reader has held a place (`time.monotonic`), or None while nobody does.
    _busy_since: float | None = None
    #: The pending once-a-minute report while somebody waits, or None.
    _report: asyncio.TimerHandle | None = None
    #: The streams from this storage open now, and until when (`time.monotonic`) it gives way.
    viewers: int = 0
    viewed_until: float = float("-inf")
    #: The pending end of the giving way, or None.
    _unview: asyncio.TimerHandle | None = None

    @property
    def viewed(self) -> bool:
        """Whether a stream from this storage is open, or was asked for a moment ago."""
        return self.viewers > 0 or time.monotonic() < self.viewed_until

    @property
    def places(self) -> int:
        """How many may read together now: every place, or half (never none) while it is viewed."""
        if self.capped and self.viewed:
            return max(1, self.limit // 2)
        return self.limit

    def looked_at(self) -> None:
        """A stream from here was asked for or closed: give way for `VIEWING_LINGERS_SECONDS`."""
        if not self.capped:
            return
        if not self.viewed:
            log.info("lanes.giving_way", storage=self.storage.key, places=max(1, self.limit // 2))
        self.viewed_until = time.monotonic() + VIEWING_LINGERS_SECONDS
        if self._unview is None:
            self._unview = asyncio.get_running_loop().call_later(
                VIEWING_LINGERS_SECONDS, self._view_lapsed
            )

    def _view_lapsed(self) -> None:
        """The giving way ends, or is looked at again when a stream is open or was asked for since:
        the stream's close or the later ask set it going again."""
        self._unview = None
        if self.viewers:
            return
        left = self.viewed_until - time.monotonic()
        if left > 0:
            self._unview = asyncio.get_running_loop().call_later(left, self._view_lapsed)
            return
        log.info("lanes.given_way", storage=self.storage.key, places=self.limit)
        self.hand_on()
        self.say_places()

    @property
    def capped(self) -> bool:
        return self.limit > 0

    def _free_for(self, rank: int) -> bool:
        """Whether a reader arriving now may take a place without queueing: one is free and nobody
        of its kind or above is waiting for it."""
        if not self.capped:
            return True
        return self.active < self.places and not any(self._waiters[rank:])

    def hand_on(self) -> None:
        """Give every free place to the next waiter (`_next`), passing over one given up."""
        while not self.capped or self.active < self.places:
            waiter = self._next()
            if waiter is None:
                return
            if waiter.done():
                continue
            self._occupy()
            waiter.set_result(None)

    def _next(self) -> asyncio.Future[None] | None:
        """The first waiter (`_first_of`) of the highest kind waiting, except every
        `ORDINARY_TURN`th place handed on while a lower kind also waits, which goes to the lower
        kinds by the same rule."""
        ranks = [rank for rank in (ASKED, FIRST, ORDINARY) if self._waiters[rank]]
        for at, rank in enumerate(ranks):
            if at + 1 < len(ranks):
                self._contested[rank] += 1
                if self._contested[rank] % ORDINARY_TURN == 0:
                    continue
            return self._first_of(rank)
        return None

    def _first_of(self, rank: int) -> asyncio.Future[None]:
        """The most urgent waiter of a kind, or the oldest in its turn (`ORDINARY_TURN`)."""
        waiters = self._waiters[rank]
        first = min(range(len(waiters)), key=lambda at: waiters[at].urgency)
        if first:
            self._passed[rank] += 1
            if self._passed[rank] % ORDINARY_TURN == 0:
                first = 0
        return waiters.pop(first).place

    async def take(self, rank: int) -> float | None:
        """Take a place, queueing for one when none is free. How long it waited, or None when it
        did not wait at all."""
        if self._free_for(rank):
            self._occupy()
            return None
        began = time.monotonic()
        loop = asyncio.get_running_loop()
        waiter: asyncio.Future[None] = loop.create_future()
        queue = self._waiters[rank]
        waiting = _Waiter(_URGENCY.get(), waiter)
        queue.append(waiting)
        if self._report is None:
            self._report = loop.call_later(REPORT_SECONDS, self._say_state)
        self.waiting += 1
        self.waits += 1
        try:
            await waiter
        except BaseException:
            if waiter.done() and not waiter.cancelled():
                # Handed a place in the same moment it was given up: the place goes on.
                self._vacate()
                self.hand_on()
            else:
                with contextlib.suppress(ValueError):
                    queue.remove(waiting)
            raise
        finally:
            self.waiting -= 1
        return time.monotonic() - began

    async def take_ahead(self, rank: int, job_id: str) -> float | None:
        """`take` for a job's first read with no place free: the one claimed ahead waits a moment
        for the next, and any other gives way (`GaveWay`) for its worker to claim something else."""
        if job_id in self._expected and self.held_for < SHORT_READ_SECONDS and not self.waiting:
            try:
                async with asyncio.timeout(AHEAD_SECONDS):
                    return await self.take(rank)
            except TimeoutError:
                # A long read is under way: none is claimed ahead until they are short again.
                self.held_for = AHEAD_SECONDS
        log.info("lanes.job_gave_way", storage=self.storage.key, active=self.active)
        raise GaveWay(self.storage.key)

    @property
    def full(self) -> bool:
        """Whether an ordinary reader arriving now would wait: every place taken, or somebody
        already waiting for one."""
        return self.capped and (self.active >= self.places or self.waiting > 0)

    @property
    def spoken_for(self) -> bool:
        """Whether another job claimed to read here would find no place, counting the jobs claimed
        already, and one ahead where the reads are short."""
        if not self.capped:
            return False
        ahead = 1 if self.held_for < SHORT_READ_SECONDS else 0
        return self.active + self.waiting + len(self._expected) >= self.places + ahead

    def note_held(self, seconds: float) -> None:
        """A read gave its place back after `seconds`."""
        self.held_for += (seconds - self.held_for) / 4

    def expect(self, job_id: str) -> None:
        """A job was claimed to read here. The claim counts its place taken, and nobody else does."""
        loop = asyncio.get_running_loop()
        self._expected[job_id] = loop.call_later(EXPECTED_SECONDS, self.arrived, job_id)

    def arrived(self, job_id: str) -> None:
        """The job has read here, ended, or run out of time: its place counts for itself."""
        self._expected.pop(job_id).cancel()
        if self.rows_wait and not self.spoken_for:
            _say_room(self.storage.key)

    def give_back(self) -> None:
        was_full = self.full
        self._vacate()
        self.hand_on()
        if (was_full or self.rows_wait) and not self.full:
            _say_room(self.storage.key)

    def say_places(self) -> None:
        """Say room once for each place free now, after several came free together."""
        if not self.full:
            free = self.places - self.active if self.capped else MAX_READS_AT_ONCE
            for _ in range(free):
                _say_room(self.storage.key)

    def _occupy(self) -> None:
        if self.active == 0:
            self._busy_since = time.monotonic()
        self.active += 1

    def _vacate(self) -> None:
        self.active -= 1
        if self.active == 0 and self._busy_since is not None:
            self._count(busy=self._busy_since)
            self._busy_since = None

    def _minute(self, minute: float) -> list[float]:
        """That minute's [bytes, busy seconds]."""
        return self._minutes.setdefault(minute, [0.0, 0.0])

    @staticmethod
    def _window_start(now: float) -> float:
        return (now // 60 - ACHIEVED_MINUTES + 1) * 60

    def _count(self, *, busy: float | None = None, nbytes: int = 0) -> None:
        """Add bytes read, or the reading time since `busy`, to the minutes they fell in; minutes
        older than the window are let go."""
        now = time.monotonic()
        start = self._window_start(now)
        for old in [minute for minute in self._minutes if minute * 60 < start]:
            del self._minutes[old]
        if busy is not None:
            # Split at each minute's end, so a long read lands in the minutes it took.
            at = max(busy, start)
            while at < now:
                upto = min(now, (at // 60 + 1) * 60)
                self._minute(at // 60)[1] += upto - at
                at = upto
        if nbytes:
            self.bytes_read += nbytes
            self._minute(now // 60)[0] += nbytes

    def note_read(self, nbytes: int) -> None:
        self._count(nbytes=nbytes)

    @property
    def achieved_megabytes_per_second(self) -> float | None:
        """Bytes over the seconds a reader was in the lane, over the last minutes; None before a
        second of reading, which is too little to say anything by."""
        now = time.monotonic()
        start = self._window_start(now)
        kept = [one for minute, one in self._minutes.items() if minute * 60 >= start]
        busy = sum(one[1] for one in kept)
        if self._busy_since is not None:
            busy += now - max(self._busy_since, start)
        if busy < 1.0:
            return None
        return sum(one[0] for one in kept) / busy / 1_000_000

    def _say_state(self) -> None:
        """Once a minute while anybody waits or waited: the places, who waits by kind, the minute's
        waits, what was given."""
        self._report = None
        if not self.waiting and not self.said_waits:
            return
        achieved = self.achieved_megabytes_per_second
        log.info(
            "lanes.state",
            storage=self.storage.key,
            limit=self.limit,
            places=self.places,
            active=self.active,
            waiting=self.waiting,
            asked=len(self._waiters[ASKED]),
            first=len(self._waiters[FIRST]),
            ordinary=len(self._waiters[ORDINARY]),
            waits=self.said_waits,
            waited_seconds=round(self.said_waited, 1),
            worst_wait_seconds=round(self.said_worst, 3),
            achieved_mb_per_second=None if achieved is None else round(achieved, 2),
        )
        self.said_waits, self.said_waited, self.said_worst = 0, 0.0, 0.0
        if self.waiting:
            self._report = asyncio.get_running_loop().call_later(REPORT_SECONDS, self._say_state)

    @property
    def whole_limit(self) -> int:
        """How many reads may hold a place for a whole file together: all of a capped storage's
        places but one, and never none. Zero means no cap."""
        return max(1, self.limit - 1) if self.capped else 0

    def hand_on_whole(self) -> None:
        while self._whole_waiters and (not self.whole_limit or self.whole < self.whole_limit):
            waiter = self._whole_waiters.popleft()
            if waiter.done():
                continue
            self.whole += 1
            waiter.set_result(None)

    async def take_whole(self) -> None:
        if not self._whole_waiters and (not self.whole_limit or self.whole < self.whole_limit):
            self.whole += 1
            return
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._whole_waiters.append(waiter)
        try:
            await waiter
        except BaseException:
            if waiter.done() and not waiter.cancelled():
                self.whole -= 1
                self.hand_on_whole()
            else:
                with contextlib.suppress(ValueError):
                    self._whole_waiters.remove(waiter)
            raise

    def give_back_whole(self) -> None:
        self.whole -= 1
        self.hand_on_whole()

    def as_dict(self) -> dict[str, object]:
        achieved = self.achieved_megabytes_per_second
        return {
            "remote": self.storage.remote,
            "limit": self.limit or None,
            "active": self.active,
            "waiting": self.waiting,
            "waits": self.waits,
            "worst_wait_seconds": round(self.worst_wait, 3),
            "urgent_wait_seconds": round(self.urgent_wait, 3),
            "ordinary_wait_seconds": round(self.ordinary_wait, 3),
            "bytes_read": self.bytes_read,
            "achieved_mb_per_second": None if achieved is None else round(achieved, 2),
        }


class StorageLanes:
    """Every storage Sift has read from since it started, and its places."""

    def __init__(
        self,
        *,
        network_reads_at_once: int = 0,
        seek_penalty: Callable[[Storage], bool | None] = seek_penalty_of,
    ) -> None:
        #: The setting's number for every share, or 0 for each share as measured.
        self._network = network_reads_at_once
        self._measured: dict[str, int] = {}
        #: The local drives measured worse with more readers, and the number they read best at.
        self._limited: dict[str, int] = {}
        self._seek_penalty = seek_penalty
        self._lanes: dict[str, Lane] = {}

    async def configure(
        self,
        *,
        network_reads_at_once: int,
        measured: Mapping[str, int] | None = None,
        limited: Mapping[str, int] | None = None,
    ) -> bool:
        """Set the number for every share (0: each as measured) and, when given, each storage's
        measured number and the local drives that read worse with more readers. True when any
        changed. A lane that grew hands its new places on."""
        wanted = max(0, min(MAX_READS_AT_ONCE, network_reads_at_once))
        known = self._measured
        if measured is not None:
            known = {key: max(1, min(MAX_READS_AT_ONCE, n)) for key, n in measured.items()}
        capped = self._limited
        if limited is not None:
            capped = {key: max(1, min(MAX_READS_AT_ONCE, n)) for key, n in limited.items()}
        if wanted == self._network and known == self._measured and capped == self._limited:
            return False
        self._network, self._measured, self._limited = wanted, known, capped
        for lane in self._lanes.values():
            lane.limit = self._limit(lane.storage)
            lane.hand_on()
            lane.hand_on_whole()
            lane.say_places()
        return True

    def _limit(self, storage: Storage) -> int:
        """A share: the setting's number, its measured one, or two. A local drive: none, unless it
        measured worse with more readers, or it was never measured and the system says it has a
        seek penalty (a spinning disk): then its measured number, or two."""
        if storage.remote:
            return self._network or self._measured.get(storage.key, NETWORK_READS_AT_A_TIME)
        if storage.key in self._limited:
            return self._limited[storage.key]
        if storage.key in self._measured:
            return 0
        return SPINNING_READS_AT_A_TIME if self._seek_penalty(storage) else 0

    @property
    def network_reads_at_once(self) -> int:
        return self._network

    def lane_for(self, path: Path) -> Lane:
        storage = storage_for(path)
        lane = self._lanes.get(storage.key)
        if lane is None:
            lane = Lane(storage=storage, limit=self._limit(storage))
            self._lanes[storage.key] = lane
            log.info("lanes.storage_seen", storage=storage.key, remote=storage.remote)
        return lane

    def reads_at_once(self, path: Path) -> int:
        """How many files a reader of `path`'s storage keeps open: the cap on a share, the
        measured number or `LOCAL_READS_AT_A_TIME` on a disk."""
        lane = self.lane_for(path)
        if lane.capped:
            return lane.limit
        return self._measured.get(lane.storage.key, LOCAL_READS_AT_A_TIME)

    def set_for_share(self, path: Path) -> int | None:
        """The number of files at once a person set for every share, where `path` is on a share
        and one is set; None otherwise."""
        storage = self.lane_for(path).storage
        return self._network if storage.remote and self._network else None

    @asynccontextmanager
    async def reading(self, path: Path) -> AsyncIterator[None]:
        """Hold a place in the storage's lane while the file is read. Uncapped storages cost a
        dictionary lookup and nothing else."""
        lane = self.lane_for(path)
        turn = _MAY_GIVE_WAY.get()
        if not lane.capped:
            if turn is not None:
                turn[0] = False
                self.arrived(str(turn[2]))
            yield
            return
        rank = _RANK.get()
        asked = time.perf_counter()
        if (
            turn is not None
            and turn[0]
            and turn[1] is asyncio.current_task()
            and not lane._free_for(rank)
        ):
            waited = await lane.take_ahead(rank, str(turn[2]))
        else:
            waited = await lane.take(rank)
        taken = time.perf_counter()
        if turn is not None:
            turn[0] = False
            self.arrived(str(turn[2]))
        urgent = rank > ORDINARY
        if waited is not None:
            note_storage_wait(asked, taken)
            if urgent:
                lane.urgent_wait += waited
            else:
                lane.ordinary_wait += waited
            if waited > lane.worst_wait:
                lane.worst_wait = waited
            lane.said_waits += 1
            lane.said_waited += waited
            lane.said_worst = max(lane.said_worst, waited)
            # Each one only at Detailed: `lanes.state` counts them once a minute.
            if waited >= WAIT_WARN_SECONDS:
                log.debug(
                    "lanes.waited", storage=lane.storage.key, seconds=round(waited, 3), first=urgent
                )
        held = _HOLDING.set(_HOLDING.get() | {lane.storage.key})
        try:
            yield
        finally:
            _HOLDING.reset(held)
            lane.note_held(time.perf_counter() - taken)
            lane.give_back()

    def note_read(self, path: Path, nbytes: int) -> None:
        """`nbytes` were read from `path`'s storage, for what it is achieving."""
        self.lane_for(path).note_read(nbytes)

    @asynccontextmanager
    async def watching(self, path: Path) -> AsyncIterator[None]:
        """Around a stream somebody is watching from `path`: its storage's readers give way."""
        lane = self.lane_for(path)
        lane.looked_at()
        lane.viewers += 1
        try:
            yield
        finally:
            lane.looked_at()
            lane.viewers -= 1

    def full(self) -> set[str]:
        """The storages whose lane has no place for the first read of a job claimed now."""
        return {key for key, lane in self._lanes.items() if lane.spoken_for}

    def expect(self, storage: str, job_id: str) -> None:
        """A job was claimed to read from `storage` (`Lane.expect`)."""
        lane = self._lanes.get(storage)
        if lane is not None and lane.capped:
            lane.expect(job_id)

    def arrived(self, job_id: str) -> None:
        """The job is expected nowhere any more."""
        for lane in self._lanes.values():
            if job_id in lane._expected:
                lane.arrived(job_id)

    def rows_wait(self, storages: Collection[str], *, nowhere_else: bool) -> None:
        for key, lane in self._lanes.items():
            if key in storages:
                lane.rows_wait = True
            elif nowhere_else:
                lane.rows_wait = False

    def readings(self) -> dict[str, dict[str, object]]:
        """Every lane's figures, for /health and the Performance screen."""
        return {key: lane.as_dict() for key, lane in self._lanes.items()}

    @property
    def worst_wait_seconds(self) -> float:
        return max((lane.worst_wait for lane in self._lanes.values()), default=0.0)


#: The lanes this process reads through, or None where nothing has installed any: a console
#: tool, a migration, most of the test suite. None means every read goes straight through, with
#: no cap at all.
_LANES: StorageLanes | None = None

#: The kind of reader the reads under way in this task are. Set by `first()` and
#: `ahead_of_passes()`, read by `reading()`; a context variable so it follows a job through every
#: helper it calls.
_RANK: ContextVar[int] = ContextVar("lanes_rank", default=ORDINARY)

#: The priority of the job the reads under way in this task are for. Set by `may_give_way`.
_URGENCY: ContextVar[int] = ContextVar("lanes_urgency", default=NO_JOB)

#: The capped storages this task holds a place in right now, by key: what a gate asks of a read.
_HOLDING: ContextVar[frozenset[str]] = ContextVar("lanes_holding", default=frozenset())


class GaveWay(BaseException):
    """Raised at a job's first read when its storage's lane is full: the job goes back in the line,
    marked with the storage, so its worker takes work from another storage meanwhile.

    A `BaseException`, as a cancel is: a handler's `except Exception` around a read would otherwise
    take it for a file that could not be read."""

    def __init__(self, storage: str) -> None:
        super().__init__(storage)
        self.storage = storage


#: Set for a job's run by the worker pool (`may_give_way`): [whether it may still give way, the
#: job's own task]. Only the job's own task gives way, and only before its first read of any file,
#: so nothing it read is thrown away and no task it started is left running on.
_MAY_GIVE_WAY: ContextVar[list[object] | None] = ContextVar("lanes_may_give_way", default=None)

#: Who is told when a lane has a place for a queued job, by storage key (`on_room`).
_ON_ROOM: list[Callable[[str], None]] = []


@contextlib.contextmanager
def may_give_way(job_id: str = "", urgency: int = NO_JOB) -> Iterator[None]:
    """Around a job's run: its first read gives way where its storage's lane is full (`GaveWay`),
    and each later one waits there by the job's priority, `urgency`."""
    token = _MAY_GIVE_WAY.set([True, asyncio.current_task(), job_id])
    urgent = _URGENCY.set(urgency)
    try:
        yield
    finally:
        _URGENCY.reset(urgent)
        _MAY_GIVE_WAY.reset(token)
        if _LANES is not None:
            _LANES.arrived(job_id)


def on_room(listener: Callable[[str], None]) -> Callable[[], None]:
    """Tell `listener` when a full lane has a place again, and of each place freed while queued jobs
    wait for that storage (`rows_wait`). Hands back how to stop."""
    _ON_ROOM.append(listener)
    return lambda: _ON_ROOM.remove(listener) if listener in _ON_ROOM else None


def _say_room(storage: str) -> None:
    for listener in tuple(_ON_ROOM):
        try:
            listener(storage)
        except Exception:
            log.exception("lanes.room_listener_failed", storage=storage)


def _say_answers_again(storage: str, lane: Lane | None) -> None:
    """Say room for every place work held back by a storage that stopped answering can have."""
    log.info("lanes.storage_answers_again", storage=storage)
    if lane is not None:
        lane.say_places()
        return
    for _ in range(MAX_READS_AT_ONCE):
        _say_room(storage)


def full_storages() -> set[str]:
    """The storages whose lane is full now, or that stopped answering (`StoppedAnswering`): work
    that reads one waits until it has a place or answers again. One that never said what it is
    (`_asked_key`) is named by its drive or share too, as work queued before it stopped names it."""
    lanes = _LANES
    asked = {key.removeprefix(_ASKED) for key in _STUCK}
    return asked | set(_STUCK) | (set() if lanes is None else lanes.full())


def expect(storage: str, job_id: str) -> None:
    """A job was claimed to read from `storage`: its place there counts as taken (`full_storages`)
    until it reads, so one free place is claimed for once."""
    if _LANES is not None:
        _LANES.expect(storage, job_id)


def rows_wait(storages: Collection[str], *, nowhere_else: bool = False) -> None:
    """Queued jobs may wait for these storages and, with `nowhere_else`, for no other."""
    lanes = _LANES
    if lanes is not None:
        lanes.rows_wait(storages, nowhere_else=nowhere_else)


#: How many files one reader keeps open on a local disk nobody has measured: enough to keep an
#: NVMe busy without turning a spinning disk into a seek storm.
LOCAL_READS_AT_A_TIME = 4


@asynccontextmanager
async def first() -> AsyncIterator[None]:
    """Every read made under this goes to the front of its storage's lane: a scan's walk, so its
    files are taken in ahead of their probes, and a swap somebody is watching. Never below a kind
    already asked for (`ahead_of_passes`)."""
    if _RANK.get() >= FIRST:
        yield
        return
    token = _RANK.set(FIRST)
    try:
        yield
    finally:
        _RANK.reset(token)


def ahead_of_passes(asked: bool = True) -> None:
    """When `asked`, every read for the rest of the calling task goes ahead of a whole walk's
    (`first`): a scan somebody or the watcher asked for, of a moved folder or a named file, would
    otherwise wait out every read a walk of the same share has queued. A job runs in a task of its
    own, so this ends with the job."""
    if asked:
        _RANK.set(ASKED)


def reads_at_once(path: Path) -> int:
    """How many files a reader of `path`'s storage keeps open; one where no lanes are installed."""
    lanes = _LANES
    return 1 if lanes is None else lanes.reads_at_once(path)


def set_for_share(path: Path) -> int | None:
    """The number of files at once a person set for the share `path` is on; None where it is not on
    a share, none is set, or no lanes are installed."""
    lanes = _LANES
    return None if lanes is None else lanes.set_for_share(path)


def note_read(path: Path, nbytes: int) -> None:
    """`nbytes` were read from `path`'s storage: what the lane records as achieved. Nothing where no
    lanes are installed."""
    lanes = _LANES
    if lanes is not None:
        lanes.note_read(path, nbytes)


def looked_at(path: Path) -> None:
    """A stream from `path` was asked for: its storage gives way (`watching`) from now, before the
    stream opens. Nothing where no lanes are installed."""
    lanes = _LANES
    if lanes is not None:
        lanes.lane_for(path).looked_at()


@asynccontextmanager
async def watching(path: Path) -> AsyncIterator[None]:
    """Around a stream somebody is watching from `path`, its bytes read straight off the storage:
    the storage's readers have half its places until it closes and a moment after."""
    lanes = _LANES
    if lanes is None:
        yield
        return
    try:
        await _know_storage(path)
    except StoppedAnswering:
        # The stream's own reads say so; nobody gives way to a stream that is not reading.
        yield
        return
    async with lanes.watching(path):
        yield


def holding(path: Path) -> bool:
    """Whether this task holds a place in `path`'s storage lane now, or that storage has no cap."""
    lanes = _LANES
    if lanes is None:
        return True
    lane = lanes.lane_for(path)
    return not lane.capped or lane.storage.key in _HOLDING.get()


#: The copies Sift keeps in its own cache that it has handed to a reader, oldest first: a read of
#: one is not a library file opened (`reading`), whatever disk the cache is on.
_OWN_COPIES: dict[Path, None] = {}
_OWN_COPIES_KEPT = 4096


def own_copy(path: Path) -> None:
    """`path` is a copy Sift keeps of a library file, not the library file itself."""
    _OWN_COPIES[path] = None
    if len(_OWN_COPIES) > _OWN_COPIES_KEPT:
        _OWN_COPIES.pop(next(iter(_OWN_COPIES)))


def install(lanes: StorageLanes | None) -> None:
    """Set the lanes every read in this process goes through, or clear them."""
    global _LANES
    _LANES = lanes


def installed() -> StorageLanes | None:
    return _LANES


@asynccontextmanager
async def reading(path: Path) -> AsyncIterator[None]:
    """Hold a place in `path`'s storage lane while it is read. The one call every reader makes.

    A module-level door rather than something passed down, for the reason the change bus has one:
    the reads are spread across the kernel's hashing, the media helpers and three slices' frame
    readers, and threading a lanes object through all of them would put a storage parameter on
    every function in Sift that opens a library file.

    A storage that stopped answering is refused at once (`StoppedAnswering`), and so is whatever
    a tool killed in here and still not gone was reading (`outlasting`).
    """
    await _refuse_if_stuck(path)
    if path not in _OWN_COPIES:
        note_opened(path)
    here = _Reading(path)
    token = _OUT.set(here)
    try:
        lanes = _LANES
        if lanes is None:
            yield
        else:
            await _know_storage(path)
            async with lanes.reading(path):
                yield
    except Exception as error:
        if here.left and not isinstance(error, StoppedAnswering):
            raise StoppedAnswering(path, storage_for(path).key) from error
        raise
    finally:
        _OUT.reset(token)


@dataclass
class _Reading:
    """The read a task is inside (`reading`), and whether something of it was left out."""

    path: Path
    left: bool = False


#: The innermost `reading` of this task, or None outside every one.
_OUT: ContextVar[_Reading | None] = ContextVar("lanes_out", default=None)


#: What `_asked_key` puts before a name read from a path's text.
_ASKED = "asked:"


def _asked_key(folder: Path) -> str:
    """A name for a folder's storage before the system has said which: its drive or share, read
    from the path's text."""
    return f"{_ASKED}{folder.anchor or folder}"


async def _know_storage(path: Path) -> None:
    """Have which storage `path` is on in hand. The system is asked on a thread, and a drive or
    share that does not say within `FIRST_ANSWER_SECONDS` is held like any read left out."""
    folder = path.parent
    if storage_memory.known(str(folder)):
        return
    key = _asked_key(folder)
    if key in _STUCK:
        raise StoppedAnswering(path, key)
    asking = asyncio.ensure_future(storage_memory.learn(str(folder)))
    asking.add_done_callback(_retrieved)
    done, _ = await asyncio.wait({asking}, timeout=FIRST_ANSWER_SECONDS)
    if done:
        asking.result()
        return
    # One question out for a drive or share, whoever asks: the check above refuses the rest.
    _STUCK[key] = 1
    log.warning("lanes.read_stopped_answering", storage=key)

    def returned(_done: asyncio.Future[None]) -> None:
        del _STUCK[key]
        _say_answers_again(key, None)

    asking.add_done_callback(returned)
    raise StoppedAnswering(path, key)


def stopped_answering(folder: Path) -> bool:
    """Whether the storage holding `folder` has a read out that it never answered."""
    held = stuck()
    if not held:
        return False
    return _asked_key(folder) in held or storage_for(folder / "any").key in held


async def _refuse_if_stuck(path: Path) -> None:
    if _STUCK:
        if _asked_key(path.parent) in _STUCK:
            raise StoppedAnswering(path, _asked_key(path.parent))
        # On a thread: `storage_for` would ask a storage never seen on the loop.
        await _know_storage(path)
        key = storage_for(path).key
        if key in _STUCK:
            raise StoppedAnswering(path, key)


async def read[T](path: Path, work: Callable[[], T]) -> T:
    """`work`, a read of `path` that is one call to its storage (a `stat`, a listing, a file's
    ends), as `read_moving` runs it: given up when it has not answered in `FIRST_ANSWER_SECONDS`."""
    return await read_moving(path, lambda _moved: work())


async def read_moving[T](path: Path, work: Callable[[Moved], T], *, gap: float = 0.0) -> T:
    """`work`, a blocking read of `path`, on a thread and in its storage's lane, handed a `Moved`
    it calls as bytes move. Given up with `StoppedAnswering` when nothing answers in
    `FIRST_ANSWER_SECONDS`, or after that nothing moves for `gap` (`NO_PROGRESS_SECONDS`).

    A thread blocked on a share cannot be stopped, so one given up keeps its place until it
    returns, and its storage refuses new reads at once meanwhile: a hung share costs one wait, and
    reads of every other storage go on. A read already holding a place there takes no second."""
    await _refuse_if_stuck(path)
    moved = Moved(gap or NO_PROGRESS_SECONDS)
    out = _OUT.get()
    within = out is not None and storage_for(out.path) == storage_for(path)
    async with contextlib.nullcontext() if within else reading(path):
        return await answer(path, lambda: asyncio.to_thread(work, moved), moved)


async def answer[T](path: Path, start: Callable[[], Awaitable[T]], moved: Moved | None = None) -> T:
    """What `start` answers, a blocking read of `path` it starts on a thread, waited for as
    `read_moving` waits but outside the lane: a stream's reads, which never take a place."""
    await _refuse_if_stuck(path)
    await _know_storage(path)
    if moved is None:
        moved = Moved(NO_PROGRESS_SECONDS)
    running = asyncio.ensure_future(start())
    try:
        while not running.done():
            left = moved.deadline() - time.monotonic()
            if left <= 0:
                moved.abandoned = True
                _left_out(path, running, stuck=True)
                # What it was reading when it stopped: a walk names its folder.
                at = moved.where if isinstance(moved.where, Path) else path
                raise StoppedAnswering(at, storage_for(path).key)
            await asyncio.wait((running,), timeout=left)
    except asyncio.CancelledError:
        # One that finished as it was cancelled is let go at once by the same callback.
        _left_out(path, running, stuck=False)
        raise
    return running.result()


async def ask[T](path: Path, question: Callable[[], T]) -> T:
    """`answer`, for one short question of `path`'s storage (a `stat`, whether it is there) that
    waits behind nobody's read."""
    return await answer(path, lambda: asyncio.to_thread(question))


async def outlasting(gone: asyncio.Future[Any]) -> None:
    """After a tool reading in this task is killed: `gone` is its end. One not gone in
    `KILLED_GONE_SECONDS` is left out as a read given up on is, against what this task reads."""
    gone.add_done_callback(_retrieved)
    out = _OUT.get()
    try:
        done, _ = await asyncio.wait((gone,), timeout=KILLED_GONE_SECONDS)
    except asyncio.CancelledError:
        if out is not None:
            _left_out(out.path, gone, stuck=False)
        raise
    if done:
        return
    log.warning("lanes.killed_tool_still_there", reading=out is not None)
    if out is not None:
        _left_out(out.path, gone, stuck=True)


def _retrieved(done: asyncio.Future[Any]) -> None:
    """Take a finished thread's or tool's outcome, which nobody waits for any more."""
    if not done.cancelled():
        done.exception()


def _left_out(path: Path, running: asyncio.Future[Any], *, stuck: bool) -> None:
    """Hold a place in `path`'s storage until the thread or tool still out returns; while `stuck`,
    the storage refuses every new read too."""
    key = storage_for(path).key
    lanes = _LANES
    lane = lanes.lane_for(path) if lanes is not None else None
    if lane is not None and lane.capped:
        lane._occupy()
    else:
        lane = None
    out = _OUT.get()
    if stuck:
        if out is not None:
            out.left = True
        _STUCK[key] = _STUCK.get(key, 0) + 1
        log.warning("lanes.read_stopped_answering", storage=key)

    def returned(done: asyncio.Future[Any]) -> None:
        _retrieved(done)
        if lane is not None:
            lane.give_back()
        if stuck:
            _STUCK[key] -= 1
            if not _STUCK[key]:
                del _STUCK[key]
                _say_answers_again(key, lane)

    running.add_done_callback(returned)


def stuck() -> dict[str, int]:
    """The storages that stopped answering, and how many reads of each are still out."""
    return dict(_STUCK)


@asynccontextmanager
async def whole_file(path: Path) -> AsyncIterator[None]:
    """Around a read that keeps its place for a whole file, start to end: a stream copy a tool
    makes of it. On a capped storage at most all its places but one are held that way together, so
    the reads that let go block by block (a swap's streams, a scan) always have one, rather than
    every one of them waiting out two copies of two whole files. Not a place itself: the read
    inside still takes its place as every read does."""
    lanes = _LANES
    if lanes is None:
        yield
        return
    lane = lanes.lane_for(path)
    asked = time.perf_counter()
    await lane.take_whole()
    note_storage_wait(asked, time.perf_counter())
    try:
        yield
    finally:
        lane.give_back_whole()


@asynccontextmanager
async def reading_if(path: Path | None) -> AsyncIterator[None]:
    """`reading`, for a caller that may or may not be opening a library file at all."""
    if path is None:
        yield
        return
    async with reading(path):
        yield
