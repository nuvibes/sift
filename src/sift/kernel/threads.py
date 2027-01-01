# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextvars
import os
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from functools import partial
from weakref import WeakKeyDictionary

from sift.kernel import foreground
from sift.kernel.log import get_logger
from sift.kernel.thread_marks import waits_on_storage as waits_on_storage

log = get_logger(__name__)

MIN_SERVING_THREADS = 8

MAX_SERVING_THREADS = 32

MIN_SHARED_THREADS = 16

SHARED_THREAD_HEADROOM = 8

THREADS_PER_WORKER = 3

_serving: ThreadPoolExecutor | None = None
_shared: ThreadPoolExecutor | None = None
_shared_size = 0


def serving_threads(cores: int) -> int:
    return max(MIN_SERVING_THREADS, min(MAX_SERVING_THREADS, cores))


def open_serving_pool() -> None:
    global _serving
    if _serving is not None:
        return
    _serving = ThreadPoolExecutor(
        max_workers=serving_threads(os.cpu_count() or 1),
        thread_name_prefix="sift-serving",
    )


def close_serving_pool() -> None:
    global _serving
    if _serving is None:
        return
    _serving.shutdown(wait=False, cancel_futures=True)
    _serving = None


def shared_threads(workers: int) -> int:
    return max(MIN_SHARED_THREADS, workers * THREADS_PER_WORKER + SHARED_THREAD_HEADROOM)


def size_shared_pool(workers: int) -> bool:
    global _shared, _shared_size
    wanted = shared_threads(workers)
    if _shared is not None and wanted == _shared_size:
        return False
    replacing = _shared
    _shared = ThreadPoolExecutor(max_workers=wanted, thread_name_prefix="sift-shared")
    _shared_size = wanted
    asyncio.get_running_loop().set_default_executor(_shared)
    if replacing is not None:
        replacing.shutdown(wait=False)
    return True


def close_shared_pool() -> None:
    global _shared, _shared_size
    if _shared is None:
        return
    _shared.shutdown(wait=False)
    _shared = None
    _shared_size = 0


LONG_TURN_SECONDS = 1.0

_turns: int | None = None

_PRESSED: contextvars.ContextVar[bool] = contextvars.ContextVar("sift_pressed", default=False)


@dataclass
class _Line:
    held: int = 0
    waiting: deque[asyncio.Future[None]] = field(default_factory=deque)

    def let_in(self) -> None:
        while self.waiting and (_turns is None or self.held < _turns):
            waiter = self.waiting.popleft()
            if not waiter.done():
                self.held += 1
                waiter.set_result(None)

    def give_back(self) -> None:
        self.held -= 1
        self.let_in()

    async def take(self) -> None:
        if not self.waiting and (_turns is None or self.held < _turns):
            self.held += 1
            return
        waiter = asyncio.get_running_loop().create_future()
        self.waiting.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            if waiter.done() and not waiter.cancelled():
                self.give_back()
            raise


_LINES: WeakKeyDictionary[asyncio.AbstractEventLoop, _Line] = WeakKeyDictionary()


def set_turns(count: int | None) -> bool:
    global _turns
    wanted = None if count is None else max(1, count)
    if wanted == _turns:
        return False
    _turns = wanted
    for loop, line in list(_LINES.items()):
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(line.let_in)
    return True


@contextmanager
def for_a_press(pressed: bool) -> Iterator[None]:
    token = _PRESSED.set(pressed)
    try:
        yield
    finally:
        _PRESSED.reset(token)


async def in_turn[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    if foreground.serving() or _PRESSED.get():
        return await asyncio.to_thread(work, *args, **kwargs)
    loop = asyncio.get_running_loop()
    line = _LINES.setdefault(loop, _Line())
    await line.take()
    guard = threading.Lock()
    begun = over = False

    def compute() -> T:
        nonlocal begun
        with guard:
            if over:
                raise RuntimeError("the job was cancelled before its turn began")
            begun = True
        started = time.perf_counter()
        try:
            return work(*args, **kwargs)
        finally:
            took = time.perf_counter() - started
            if took > LONG_TURN_SECONDS:
                name = getattr(work, "__qualname__", type(work).__name__)
                log.info("threads.long_turn", work=name, took_ms=round(took * 1000))
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(line.give_back)

    try:
        context = contextvars.copy_context()
        return await loop.run_in_executor(None, partial(context.run, compute))
    except BaseException:
        with guard:
            over = True
            never = not begun
        if never:
            line.give_back()
        raise


async def on_serving_thread[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    if _serving is None:
        return await asyncio.to_thread(work, *args, **kwargs)
    loop = asyncio.get_running_loop()
    if kwargs:
        return await loop.run_in_executor(_serving, lambda: work(*args, **kwargs))
    return await loop.run_in_executor(_serving, work, *args)
