# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import io
import mmap
import os
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Protocol, Self, cast

from blake3 import blake3

from sift.kernel import lanes, uncached
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path
from sift.kernel.refused import Answered

log = get_logger(__name__)

NOT_ANSWERING = (
    "Sift can't connect to the library folder. Check that the drive is connected, then try again."
)


class DriveSilent(Answered):
    status = 409
    says = NOT_ANSWERING


@contextmanager
def said_when_silent() -> Iterator[None]:
    try:
        yield
    except lanes.StoppedAnswering as silent:
        raise DriveSilent from silent


PAST_CACHE_STRETCH = 16 * 1024 * 1024


class Abandoned(Exception):
    pass


class Waited(lanes.Moved):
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
        allowed = self.gap if self.moved else lanes.FIRST_ANSWER_SECONDS
        return (self.at if self.asking else time.monotonic()) + allowed


class Heard(io.RawIOBase):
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
    def __init__(self, path: Path, waited: Waited) -> None:
        super().__init__(path)
        self._plain = path
        self._waited = waited

    def with_segments(self, *parts: Any) -> HeardPath:
        return HeardPath(Path(*parts), self._waited)

    def __fspath__(self) -> str:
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
    def __call__[T](self, work: Callable[[Waited], T], waited: Waited, /) -> Awaitable[T]: ...


async def heard[T](
    path: Path, work: Callable[[Waited], T], *, on: Threads = asyncio.to_thread
) -> T:
    waited = Waited()
    return await lanes.answer(path, lambda: on(work, waited), waited)


async def or_undone(path: Path, do: Callable[[], object], undo: Callable[[], object]) -> None:

    def in_time(waited: Waited) -> None:
        with waited:
            do()
        if waited.abandoned:
            undo()
            log.info("storage.late_change_undone")

    await heard(path, in_time)


async def between[T](source: Path, target: Path, work: Callable[[Waited, Waited], T]) -> T:
    for path in (source, target):
        await lanes.answer(path, _nothing)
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
    for watch, others in zip(watches, reversed(ends), strict=True):
        if watch.done() and (stopped := watch.exception()) is not None:
            _let_go(others)
            raise stopped


COPY_CHUNK = 4 * 1024 * 1024

FLUSH_FIRST = 32 * COPY_CHUNK
QUICK = 1.0


def copy_bytes(
    reading: BinaryIO,
    writing: BinaryIO,
    source: Waited,
    target: Waited,
    seen: Callable[[bytes], object] = len,
) -> int:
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
    with target:
        writing.flush()
        os.fsync(writing.fileno())


async def _nothing() -> None:
    return None


def digest_past_cache(path: Path, waited: Waited) -> tuple[int, str, bool]:
    buffer = mmap.mmap(-1, PAST_CACHE_STRETCH)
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
    hasher = blake3()
    size = 0
    with cast(BinaryIO, HeardPath(path, waited).open("rb")) as reading:
        while part := reading.read(chunk):
            hasher.update(part)
            size += len(part)
    return size, hasher.hexdigest()
