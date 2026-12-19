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

**A place let go goes to whoever has waited longest**, never back to the reader that let it go. A
reader taking its place again for every block (a swap's whole-file digest) would otherwise take it
back each time before anybody it woke has run, and two of them would hold both places of a
two-place share for the whole of their files.

**Four kinds of reader, and every fourth place to the kinds below.** A scan somebody or the
watcher asked for (`ahead_of_passes()`: a move, a rename, a pressed folder) is handed a place before
a reader that asked to go first (`first()`: a whole walk's reads, a swap somebody is watching), that
before a file's read (`the_read()`: a probe), and that before everything else (a picture, a
fingerprint). Strictly so, the rest would wait out a whole import; so of the places handed on while
a lower kind also waits, every `ORDINARY_TURN`th goes to the lower kinds, by the same rule.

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
import functools
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from sift.kernel.content.mounts import Storage, seek_penalty_of, storage_of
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

#: Off, a file's read (`the_read()`) waits in line with the work made from files already read.
READS_FIRST = False

#: The kinds of reader, lowest first.
ORDINARY, READ, FIRST, ASKED = 0, 1, 2, 3

#: How often a lane with somebody waiting says so, in seconds.
REPORT_SECONDS = 60.0

#: How many whole minutes of reading the achieved rate is taken over.
ACHIEVED_MINUTES = 10

#: How long a share stays given way after a stream from it was asked for or closed, in seconds: a
#: player asks for its next range a moment after the last, and a place handed back between the two
#: would put that range's first bytes behind a whole file again.
VIEWING_LINGERS_SECONDS = 10.0


@functools.lru_cache(maxsize=4096)
def _storage_of_directory(directory: str) -> Storage:
    """Which storage a directory is on, remembered. Asked per read, so it is not asked of the
    operating system per read: a library of a million files has hundreds of folders, not a
    million, and a folder does not move storages while Sift runs."""
    return storage_of(Path(directory))


def storage_for(path: Path) -> Storage:
    """Which storage a file is on, by its folder."""
    return _storage_of_directory(str(path.parent))


def storage_key_of_folder(folder: Path) -> str:
    """The key of the lane a folder's files are read in, as `storage_for` names it."""
    return _storage_of_directory(str(folder)).key


@dataclass
class Lane:
    """One storage's places, and who is waiting for one."""

    storage: Storage
    limit: int
    """How many may read together; zero means no cap."""
    active: int = 0
    waiting: int = 0
    #: How many of those waiting are of a kind above the ordinary.
    urgent_waiting: int = 0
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
    #: When a file's read last took a place here (`time.monotonic`), or None.
    read_at: float | None = None
    #: Who is waiting, oldest first, by kind (`ORDINARY`, `READ`, `FIRST`, `ASKED`).
    _waiters: tuple[deque[asyncio.Future[None]], ...] = field(
        default_factory=lambda: (deque(), deque(), deque(), deque())
    )
    #: The reads holding a place for a whole file start to end (`whole_file`), and who waits to.
    whole: int = 0
    _whole_waiters: deque[asyncio.Future[None]] = field(default_factory=deque)
    #: How many places were handed on while a lower kind also waited, by kind. See `_next`.
    _contested: list[int] = field(default_factory=lambda: [0, 0, 0, 0])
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
        if not self.full:
            _say_room(self.storage.key)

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
        """The oldest waiter of the highest kind waiting, except every `ORDINARY_TURN`th place
        handed on while a lower kind also waits, which goes to the lower kinds by the same rule."""
        ranks = [rank for rank in (ASKED, FIRST, READ, ORDINARY) if self._waiters[rank]]
        for at, rank in enumerate(ranks):
            if at + 1 < len(ranks):
                self._contested[rank] += 1
                if self._contested[rank] % ORDINARY_TURN == 0:
                    continue
            return self._waiters[rank].popleft()
        return None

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
        queue.append(waiter)
        if self._report is None:
            self._report = loop.call_later(REPORT_SECONDS, self._say_state)
        self.waiting += 1
        self.waits += 1
        urgent = rank > ORDINARY
        self.urgent_waiting += urgent
        try:
            await waiter
        except BaseException:
            if waiter.done() and not waiter.cancelled():
                # Handed a place in the same moment it was given up: the place goes on.
                self._vacate()
                self.hand_on()
            else:
                with contextlib.suppress(ValueError):
                    queue.remove(waiter)
            raise
        finally:
            self.waiting -= 1
            self.urgent_waiting -= urgent
        return time.monotonic() - began

    @property
    def full(self) -> bool:
        """Whether an ordinary reader arriving now would wait: every place taken, or somebody
        already waiting for one."""
        return self.capped and (self.active >= self.places or self.waiting > 0)

    def give_back(self) -> None:
        was_full = self.full
        self._vacate()
        self.hand_on()
        if was_full and not self.full:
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
            read=len(self._waiters[READ]),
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
            if not lane.full:
                _say_room(lane.storage.key)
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

    def reading_first(self, within: float) -> set[str]:
        """The storages where a file's read took a place in the last `within` seconds."""
        now = time.monotonic()
        return {
            key
            for key, lane in self._lanes.items()
            if lane.read_at is not None and now - lane.read_at < within
        }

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
            yield
            return
        rank = _RANK.get()
        if (
            turn is not None
            and turn[0]
            and turn[1] is asyncio.current_task()
            and not lane._free_for(rank)
        ):
            log.info("lanes.job_gave_way", storage=lane.storage.key, active=lane.active)
            raise GaveWay(lane.storage.key)
        if turn is not None:
            turn[0] = False
        asked = time.perf_counter()
        waited = await lane.take(rank)
        if rank == READ:
            lane.read_at = time.monotonic()
        urgent = rank > ORDINARY
        if waited is not None:
            note_storage_wait(asked, time.perf_counter())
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
        """The storages whose lane has no place for an ordinary reader arriving now."""
        return {key for key, lane in self._lanes.items() if lane.full}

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

#: The kind of reader the reads under way in this task are. Set by `first()` and `the_read()`, read
#: by `reading()`; a context variable so it follows a job through every helper it calls.
_RANK: ContextVar[int] = ContextVar("lanes_rank", default=ORDINARY)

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

#: Who is told when a full lane has a place again, by storage key (`on_room`).
_ON_ROOM: list[Callable[[str], None]] = []


@contextlib.contextmanager
def may_give_way() -> Iterator[None]:
    """Around a job's run: its first read gives way where its storage's lane is full (`GaveWay`)."""
    token = _MAY_GIVE_WAY.set([True, asyncio.current_task()])
    try:
        yield
    finally:
        _MAY_GIVE_WAY.reset(token)


def on_room(listener: Callable[[str], None]) -> Callable[[], None]:
    """Tell `listener` each time a full lane has a place again; hands back how to stop."""
    _ON_ROOM.append(listener)
    return lambda: _ON_ROOM.remove(listener) if listener in _ON_ROOM else None


def _say_room(storage: str) -> None:
    for listener in tuple(_ON_ROOM):
        try:
            listener(storage)
        except Exception:
            log.exception("lanes.room_listener_failed", storage=storage)


def full_storages() -> set[str]:
    """The storages whose lane is full now; none where no lanes are installed."""
    lanes = _LANES
    return set() if lanes is None else lanes.full()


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


@asynccontextmanager
async def the_read() -> AsyncIterator[None]:
    """Every read made under this, a file's read, goes ahead of the work made from files already
    read, behind `first()`: on a share an import's files are all read first, to the last."""
    if not READS_FIRST or _RANK.get() >= READ:
        yield
        return
    token = _RANK.set(READ)
    try:
        yield
    finally:
        _RANK.reset(token)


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
    """
    if path not in _OWN_COPIES:
        note_opened(path)
    lanes = _LANES
    if lanes is None:
        yield
        return
    async with lanes.reading(path):
        yield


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
