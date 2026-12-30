# SPDX-License-Identifier: AGPL-3.0-or-later
"""Long work on storage, given up when one question to it goes unanswered, never for its length.

The work says when it asks its storage something (`with waited:` round each call), so time it spends
hashing, or in line for a lock, counts against nobody. Work that reads one storage and writes
another says which it is asking, so only the one that stopped is held stuck."""

from __future__ import annotations

import asyncio
import io
import mmap
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any, BinaryIO, Protocol, Self, cast

from blake3 import blake3

from sift.kernel import lanes, uncached
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path

log = get_logger(__name__)

#: What a request that asked a storage and was not answered is refused with.
NOT_ANSWERING = (
    "The library folder isn't answering right now, so nothing was changed. Check that the "
    "folder's drive is connected, then try again."
)

#: How much is read past the cache at a time: each read opens the file again.
PAST_CACHE_STRETCH = 16 * 1024 * 1024


class Abandoned(Exception):
    """The work was given up on: its thread stops before the next question it would ask."""


class Waited(lanes.Moved):
    """What a thread is asking one storage: `with waited:` round each call that can hang."""

    __slots__ = ("asking",)

    def __init__(self) -> None:
        super().__init__(lanes.NO_PROGRESS_SECONDS)
        self.asking = False

    def __enter__(self) -> Self:
        if self.abandoned:
            raise Abandoned
        self.at = time.monotonic()
        self.asking = True
        return self

    def __exit__(self, *raised: object) -> None:
        self.asking = False
        self.moved = True

    def deadline(self) -> float:
        """Between two questions, as far off as if one were asked now."""
        allowed = self.gap if self.moved else lanes.FIRST_ANSWER_SECONDS
        return (self.at if self.asking else time.monotonic()) + allowed


class Heard(io.RawIOBase):
    """An open file whose every read, write and seek is asked through a `Waited`."""

    def __init__(self, opened: io.FileIO, waited: Waited) -> None:
        super().__init__()
        self._opened = opened
        self._waited = waited

    def readable(self) -> bool:
        return self._opened.readable()

    def writable(self) -> bool:
        return self._opened.writable()

    def seekable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int | None:
        with self._waited:
            return self._opened.readinto(buffer)

    def write(self, data: Any) -> int | None:
        with self._waited:
            return self._opened.write(data)

    def seek(self, offset: int, whence: int = 0) -> int:
        with self._waited:
            return self._opened.seek(offset, whence)

    def close(self) -> None:
        self._opened.close()
        super().close()


class HeardPath(Path):
    """A path that asks its storage through a `Waited`, for work that takes a path and says nothing
    as it goes. A path made from it (a name beside it) is heard too."""

    def __init__(self, path: Path, waited: Waited) -> None:
        super().__init__(path)
        self._plain = path
        self._waited = waited

    def with_segments(self, *parts: Any) -> HeardPath:
        return HeardPath(Path(*parts), self._waited)

    def __fspath__(self) -> str:
        """Handed to the system: a question that ends at the next one, or with the work."""
        self._waited.__enter__()
        return system_path(super().__fspath__())

    def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
        with self._waited:
            return os.stat(system_path(self._plain), follow_symlinks=follow_symlinks)

    def resolve(self, strict: bool = False) -> Path:  # type: ignore[override]
        with self._waited:
            return real_path(self._plain, strict=strict)

    def open(self, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if mode not in ("rb", "xb"):
            raise ValueError("a heard path is read or created as bytes")
        with self._waited:
            opened = Heard(io.FileIO(system_path(self._plain), mode), self._waited)
        return io.BufferedReader(opened) if mode == "rb" else io.BufferedWriter(opened)


class Threads(Protocol):
    """Where the work runs: `asyncio.to_thread`, or a pool of its own."""

    def __call__[T](self, work: Callable[[Waited], T], waited: Waited, /) -> Awaitable[T]: ...


async def heard[T](
    path: Path, work: Callable[[Waited], T], *, on: Threads = asyncio.to_thread
) -> T:
    """`work` on a thread, outside the lane, given up as `lanes.answer` gives up."""
    waited = Waited()
    return await lanes.answer(path, lambda: on(work, waited), waited)


async def or_undone(path: Path, do: Callable[[], object], undo: Callable[[], object]) -> None:
    """`do`, one change on the storage of `path`. One that finishes after it was given up on is
    undone, since whoever asked was told nothing changed."""

    def in_time(waited: Waited) -> None:
        with waited:
            do()
        if waited.abandoned:
            undo()
            log.info("storage.late_change_undone")

    await heard(path, in_time)


async def between[T](source: Path, target: Path, work: Callable[[Waited, Waited], T]) -> T:
    """`work`, which reads `source` and writes `target`, on one thread. The side that leaves a
    question unanswered is the one `StoppedAnswering` names and the one held stuck."""
    for path in (source, target):
        await lanes.answer(path, _nothing)  # refused here while its storage is stuck
    sides = (Waited(), Waited())
    running = asyncio.ensure_future(asyncio.to_thread(work, *sides))
    loop = asyncio.get_running_loop()
    ends: tuple[asyncio.Future[None], ...] = (loop.create_future(), loop.create_future())

    def ended(done: asyncio.Future[T]) -> None:
        lanes._retrieved(done)
        _let_go(*ends)

    running.add_done_callback(ended)
    watches = [
        asyncio.ensure_future(lanes.answer(path, lambda end=end: end, waited))  # type: ignore[misc]
        for path, end, waited in zip((source, target), ends, sides, strict=True)
    ]
    try:
        await asyncio.wait(watches, return_when=asyncio.FIRST_COMPLETED)
        _raise_the_stopped(watches, ends)
        return await running
    finally:
        for waited in sides:
            waited.abandoned = not running.done()
        for watch in watches:
            if not watch.done():
                watch.cancel()
        await asyncio.gather(*watches, return_exceptions=True)


def _let_go(*ends: asyncio.Future[None]) -> None:
    for end in ends:
        if not end.done():
            end.set_result(None)


def _raise_the_stopped(
    watches: Sequence[asyncio.Future[Any]], ends: tuple[asyncio.Future[None], ...]
) -> None:
    """The first side that stopped, raised; the other answered, so it is held for nothing."""
    for watch, others in zip(watches, reversed(ends), strict=True):
        if watch.done() and (stopped := watch.exception()) is not None:
            _let_go(others)
            raise stopped


#: How much of a file is copied at a time.
COPY_CHUNK = 4 * 1024 * 1024

#: How much of a copy the system holds before it is told to write it out, so doing that never takes
#: long enough to be read as a disk that stopped. Doubled while a disk takes it in `QUICK` seconds.
FLUSH_FIRST = 32 * COPY_CHUNK
QUICK = 1.0


def copy_bytes(
    reading: BinaryIO,
    writing: BinaryIO,
    source: Waited,
    target: Waited,
    seen: Callable[[bytes], object] = len,
) -> int:
    """Every byte of `reading` into `writing`, each chunk told to `seen`; how many. Blocking."""
    size = held = 0
    most = FLUSH_FIRST
    while True:
        with source:
            chunk = reading.read(COPY_CHUNK)
        if not chunk:
            return size
        seen(chunk)
        with target:
            writing.write(chunk)
        size += len(chunk)
        held += len(chunk)
        if held >= most:
            began = time.monotonic()
            written_out(writing, target)
            most *= 2 if time.monotonic() - began < QUICK else 1
            held = 0


def written_out(writing: BinaryIO, target: Waited) -> None:
    """What was written, on the disk and not in this machine's memory. Blocking."""
    with target:
        writing.flush()
        os.fsync(writing.fileno())


async def _nothing() -> None:
    return None


def digest_past_cache(path: Path, waited: Waited) -> tuple[int, str, bool]:
    """`uncached.digest`, each stretch a question of its own, so a long file is never given up
    while its disk answers. Blocking."""
    buffer = mmap.mmap(-1, PAST_CACHE_STRETCH)  # page aligned, as an unbuffered read needs
    hasher = blake3()
    size = 0
    try:
        while True:
            with waited:
                came = uncached._range(path, buffer, size)
            if came is None:
                break
            hasher.update(came)
            size += len(came)
            if len(came) < PAST_CACHE_STRETCH:
                return size, hasher.hexdigest(), True
    finally:
        buffer.close()
    size, digested = digest(path, waited)
    return size, digested, False


def digest(path: Path, waited: Waited, *, chunk: int = uncached.STRETCH) -> tuple[int, str]:
    """The size and digest of a whole file, each read a question of its own. Blocking."""
    hasher = blake3()
    size = 0
    with cast(BinaryIO, HeardPath(path, waited).open("rb")) as reading:
        while part := reading.read(chunk):
            hasher.update(part)
            size += len(part)
    return size, hasher.hexdigest()
