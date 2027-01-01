# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: A network share gives a dozen seeking readers about half of what it gives two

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

NETWORK_READS_AT_A_TIME = 2

SPINNING_READS_AT_A_TIME = 2

MAX_READS_AT_ONCE = 64

WAIT_WARN_SECONDS = 0.25

ORDINARY_TURN = 4

EXPECTED_SECONDS = 2.0

SHORT_READ_SECONDS = 0.25
AHEAD_SECONDS = 1.0

NO_JOB = 0

ORDINARY, FIRST, ASKED = 0, 1, 2

REPORT_SECONDS = 60.0

ACHIEVED_MINUTES = 10

VIEWING_LINGERS_SECONDS = 10.0

# quirk: A sleeping disk in a NAS takes up to half a minute to spin up before it answers
FIRST_ANSWER_SECONDS = 60.0

NO_PROGRESS_SECONDS = 45.0

KILLED_GONE_SECONDS = 10.0

_STUCK: dict[str, int] = {}

STOPPED_ANSWERING = (
    "Waiting to reconnect to the library folder. The task continues automatically when it's back."
)


class StoppedAnswering(Exception):
    def __init__(self, path: Path, storage: str) -> None:
        super().__init__(STOPPED_ANSWERING)
        self.path = path
        self.storage = storage


class Moved:
    __slots__ = ("abandoned", "at", "gap", "moved", "where")

    def __init__(self, gap: float) -> None:
        self.at = time.monotonic()
        self.gap = gap
        self.moved = False
        self.where: object = None
        self.abandoned = False

    def __call__(self, where: object = None) -> None:
        self.at = time.monotonic()
        self.moved = True
        if where is not None:
            self.where = where

    def deadline(self) -> float:
        return self.at + (self.gap if self.moved else FIRST_ANSWER_SECONDS)


def _storage_of_directory(directory: str) -> Storage:
    return storage_memory.storage_of_folder(directory)


def storage_for(path: Path) -> Storage:
    return _storage_of_directory(str(path.parent))


def storage_key_of_folder(folder: Path) -> str:
    return _storage_of_directory(str(folder)).key


@dataclass(slots=True)
class _Waiter:
    urgency: int
    place: asyncio.Future[None]


@dataclass
class Lane:
    storage: Storage
    limit: int
    active: int = 0
    waiting: int = 0
    waits: int = 0
    worst_wait: float = 0.0
    said_waits: int = 0
    said_waited: float = 0.0
    said_worst: float = 0.0
    urgent_wait: float = 0.0
    ordinary_wait: float = 0.0
    _waiters: tuple[list[_Waiter], ...] = field(default_factory=lambda: ([], [], []))
    _passed: list[int] = field(default_factory=lambda: [0, 0, 0])
    _expected: dict[str, asyncio.TimerHandle] = field(default_factory=dict)
    held_for: float = AHEAD_SECONDS
    rows_wait: bool = False
    whole: int = 0
    _whole_waiters: deque[asyncio.Future[None]] = field(default_factory=deque)
    _contested: list[int] = field(default_factory=lambda: [0, 0, 0])
    bytes_read: int = 0
    _minutes: dict[float, list[float]] = field(default_factory=dict)
    _busy_since: float | None = None
    _report: asyncio.TimerHandle | None = None
    viewers: int = 0
    viewed_until: float = float("-inf")
    _unview: asyncio.TimerHandle | None = None

    @property
    def viewed(self) -> bool:
        return self.viewers > 0 or time.monotonic() < self.viewed_until

    @property
    def places(self) -> int:
        if self.capped and self.viewed:
            return max(1, self.limit // 2)
        return self.limit

    def looked_at(self) -> None:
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
        if not self.capped:
            return True
        return self.active < self.places and not any(self._waiters[rank:])

    def hand_on(self) -> None:
        while not self.capped or self.active < self.places:
            waiter = self._next()
            if waiter is None:
                return
            if waiter.done():
                continue
            self._occupy()
            waiter.set_result(None)

    def _next(self) -> asyncio.Future[None] | None:
        ranks = [rank for rank in (ASKED, FIRST, ORDINARY) if self._waiters[rank]]
        for at, rank in enumerate(ranks):
            if at + 1 < len(ranks):
                self._contested[rank] += 1
                if self._contested[rank] % ORDINARY_TURN == 0:
                    continue
            return self._first_of(rank)
        return None

    def _first_of(self, rank: int) -> asyncio.Future[None]:
        waiters = self._waiters[rank]
        first = min(range(len(waiters)), key=lambda at: waiters[at].urgency)
        if first:
            self._passed[rank] += 1
            if self._passed[rank] % ORDINARY_TURN == 0:
                first = 0
        return waiters.pop(first).place

    async def take(self, rank: int) -> float | None:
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
        if job_id in self._expected and self.held_for < SHORT_READ_SECONDS and not self.waiting:
            try:
                async with asyncio.timeout(AHEAD_SECONDS):
                    return await self.take(rank)
            except TimeoutError:
                self.held_for = AHEAD_SECONDS
        log.info("lanes.job_gave_way", storage=self.storage.key, active=self.active)
        raise GaveWay(self.storage.key)

    @property
    def full(self) -> bool:
        return self.capped and (self.active >= self.places or self.waiting > 0)

    @property
    def spoken_for(self) -> bool:
        if not self.capped:
            return False
        ahead = 1 if self.held_for < SHORT_READ_SECONDS else 0
        return self.active + self.waiting + len(self._expected) >= self.places + ahead

    def note_held(self, seconds: float) -> None:
        self.held_for += (seconds - self.held_for) / 4

    def expect(self, job_id: str) -> None:
        loop = asyncio.get_running_loop()
        self._expected[job_id] = loop.call_later(EXPECTED_SECONDS, self.arrived, job_id)

    def arrived(self, job_id: str) -> None:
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
        return self._minutes.setdefault(minute, [0.0, 0.0])

    @staticmethod
    def _window_start(now: float) -> float:
        return (now // 60 - ACHIEVED_MINUTES + 1) * 60

    def _count(self, *, busy: float | None = None, nbytes: int = 0) -> None:
        now = time.monotonic()
        start = self._window_start(now)
        for old in [minute for minute in self._minutes if minute * 60 < start]:
            del self._minutes[old]
        if busy is not None:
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
    def __init__(
        self,
        *,
        network_reads_at_once: int = 0,
        seek_penalty: Callable[[Storage], bool | None] = seek_penalty_of,
    ) -> None:
        self._network = network_reads_at_once
        self._measured: dict[str, int] = {}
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
        lane = self.lane_for(path)
        if lane.capped:
            return lane.limit
        return self._measured.get(lane.storage.key, LOCAL_READS_AT_A_TIME)

    def set_for_share(self, path: Path) -> int | None:
        storage = self.lane_for(path).storage
        return self._network if storage.remote and self._network else None

    @asynccontextmanager
    async def reading(self, path: Path) -> AsyncIterator[None]:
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
        self.lane_for(path).note_read(nbytes)

    @asynccontextmanager
    async def watching(self, path: Path) -> AsyncIterator[None]:
        lane = self.lane_for(path)
        lane.looked_at()
        lane.viewers += 1
        try:
            yield
        finally:
            lane.looked_at()
            lane.viewers -= 1

    def full(self) -> set[str]:
        return {key for key, lane in self._lanes.items() if lane.spoken_for}

    def expect(self, storage: str, job_id: str) -> None:
        lane = self._lanes.get(storage)
        if lane is not None and lane.capped:
            lane.expect(job_id)

    def arrived(self, job_id: str) -> None:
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
        return {key: lane.as_dict() for key, lane in self._lanes.items()}

    @property
    def worst_wait_seconds(self) -> float:
        return max((lane.worst_wait for lane in self._lanes.values()), default=0.0)


_LANES: StorageLanes | None = None

_RANK: ContextVar[int] = ContextVar("lanes_rank", default=ORDINARY)

_URGENCY: ContextVar[int] = ContextVar("lanes_urgency", default=NO_JOB)

_HOLDING: ContextVar[frozenset[str]] = ContextVar("lanes_holding", default=frozenset())


class GaveWay(BaseException):
    def __init__(self, storage: str) -> None:
        super().__init__(storage)
        self.storage = storage


_MAY_GIVE_WAY: ContextVar[list[object] | None] = ContextVar("lanes_may_give_way", default=None)

_ON_ROOM: list[Callable[[str], None]] = []


@contextlib.contextmanager
def may_give_way(job_id: str = "", urgency: int = NO_JOB) -> Iterator[None]:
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
    _ON_ROOM.append(listener)
    return lambda: _ON_ROOM.remove(listener) if listener in _ON_ROOM else None


def _say_room(storage: str) -> None:
    for listener in tuple(_ON_ROOM):
        try:
            listener(storage)
        except Exception:
            log.exception("lanes.room_listener_failed", storage=storage)


def _say_answers_again(storage: str, lane: Lane | None) -> None:
    log.info("lanes.storage_answers_again", storage=storage)
    if lane is not None:
        lane.say_places()
        return
    for _ in range(MAX_READS_AT_ONCE):
        _say_room(storage)


def full_storages() -> set[str]:
    lanes = _LANES
    asked = {key.removeprefix(_ASKED) for key in _STUCK}
    return asked | set(_STUCK) | (set() if lanes is None else lanes.full())


def expect(storage: str, job_id: str) -> None:
    if _LANES is not None:
        _LANES.expect(storage, job_id)


def rows_wait(storages: Collection[str], *, nowhere_else: bool = False) -> None:
    lanes = _LANES
    if lanes is not None:
        lanes.rows_wait(storages, nowhere_else=nowhere_else)


LOCAL_READS_AT_A_TIME = 4


@asynccontextmanager
async def first() -> AsyncIterator[None]:
    if _RANK.get() >= FIRST:
        yield
        return
    token = _RANK.set(FIRST)
    try:
        yield
    finally:
        _RANK.reset(token)


def ahead_of_passes(asked: bool = True) -> None:
    if asked:
        _RANK.set(ASKED)


def reads_at_once(path: Path) -> int:
    lanes = _LANES
    return 1 if lanes is None else lanes.reads_at_once(path)


def set_for_share(path: Path) -> int | None:
    lanes = _LANES
    return None if lanes is None else lanes.set_for_share(path)


def note_read(path: Path, nbytes: int) -> None:
    lanes = _LANES
    if lanes is not None:
        lanes.note_read(path, nbytes)


def looked_at(path: Path) -> None:
    lanes = _LANES
    if lanes is not None:
        lanes.lane_for(path).looked_at()


@asynccontextmanager
async def watching(path: Path) -> AsyncIterator[None]:
    lanes = _LANES
    if lanes is None:
        yield
        return
    try:
        await _know_storage(path)
    except StoppedAnswering:
        yield
        return
    async with lanes.watching(path):
        yield


def holding(path: Path) -> bool:
    lanes = _LANES
    if lanes is None:
        return True
    lane = lanes.lane_for(path)
    return not lane.capped or lane.storage.key in _HOLDING.get()


_OWN_COPIES: dict[Path, None] = {}
_OWN_COPIES_KEPT = 4096


def own_copy(path: Path) -> None:
    _OWN_COPIES[path] = None
    if len(_OWN_COPIES) > _OWN_COPIES_KEPT:
        _OWN_COPIES.pop(next(iter(_OWN_COPIES)))


def install(lanes: StorageLanes | None) -> None:
    global _LANES
    _LANES = lanes


def installed() -> StorageLanes | None:
    return _LANES


@asynccontextmanager
async def reading(path: Path) -> AsyncIterator[None]:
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
    path: Path
    left: bool = False


_OUT: ContextVar[_Reading | None] = ContextVar("lanes_out", default=None)


_ASKED = "asked:"


def _asked_key(folder: Path) -> str:
    return f"{_ASKED}{folder.anchor or folder}"


async def _know_storage(path: Path) -> None:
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
    _STUCK[key] = 1
    log.warning("lanes.read_stopped_answering", storage=key)

    def returned(_done: asyncio.Future[None]) -> None:
        del _STUCK[key]
        _say_answers_again(key, None)

    asking.add_done_callback(returned)
    raise StoppedAnswering(path, key)


def stopped_answering(folder: Path) -> bool:
    held = stuck()
    if not held:
        return False
    return _asked_key(folder) in held or storage_for(folder / "any").key in held


async def _refuse_if_stuck(path: Path) -> None:
    if _STUCK:
        if _asked_key(path.parent) in _STUCK:
            raise StoppedAnswering(path, _asked_key(path.parent))
        await _know_storage(path)
        key = storage_for(path).key
        if key in _STUCK:
            raise StoppedAnswering(path, key)


async def read[T](path: Path, work: Callable[[], T]) -> T:
    return await read_moving(path, lambda _moved: work())


async def read_moving[T](path: Path, work: Callable[[Moved], T], *, gap: float = 0.0) -> T:
    await _refuse_if_stuck(path)
    moved = Moved(gap or NO_PROGRESS_SECONDS)
    out = _OUT.get()
    within = out is not None and storage_for(out.path) == storage_for(path)
    async with contextlib.nullcontext() if within else reading(path):
        return await answer(path, lambda: asyncio.to_thread(work, moved), moved)


async def answer[T](path: Path, start: Callable[[], Awaitable[T]], moved: Moved | None = None) -> T:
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
                at = moved.where if isinstance(moved.where, Path) else path
                raise StoppedAnswering(at, storage_for(path).key)
            await asyncio.wait((running,), timeout=left)
    except asyncio.CancelledError:
        _left_out(path, running, stuck=False)
        raise
    return running.result()


async def ask[T](path: Path, question: Callable[[], T]) -> T:
    return await answer(path, lambda: asyncio.to_thread(question))


async def outlasting(gone: asyncio.Future[Any]) -> None:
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
    if not done.cancelled():
        done.exception()


def _left_out(path: Path, running: asyncio.Future[Any], *, stuck: bool) -> None:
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
    return dict(_STUCK)


@asynccontextmanager
async def whole_file(path: Path) -> AsyncIterator[None]:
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
    if path is None:
        yield
        return
    async with reading(path):
        yield
