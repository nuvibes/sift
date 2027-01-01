# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from weakref import WeakKeyDictionary

from sift.kernel.log import JobCost, job_cost

YIELD_LONGEST_SECONDS = 0.1

YIELD_SHARE = 0.1

YIELD_SHORTEST_SECONDS = 0.016

_YIELDED: WeakKeyDictionary[JobCost, float] = WeakKeyDictionary()

_SERVING: ContextVar[bool] = ContextVar("sift_serving", default=False)
_answering = 0
_statements = 0
_statements_done: asyncio.Event | None = None


def request_began() -> None:
    global _answering
    _answering += 1
    _SERVING.set(True)


def request_ended() -> None:
    global _answering
    _answering = max(0, _answering - 1)
    _SERVING.set(False)


def in_the_background() -> None:
    _SERVING.set(False)


@contextmanager
def for_a_person() -> Iterator[None]:
    token = _SERVING.set(True)
    try:
        yield
    finally:
        _SERVING.reset(token)


def answering() -> int:
    return _answering


def serving() -> bool:
    return _SERVING.get()


def statements_answering() -> int:
    return _statements


@contextmanager
def a_requests_statement() -> Iterator[None]:
    global _statements, _statements_done
    if not _SERVING.get():
        yield
        return
    if _statements == 0:
        _statements_done = asyncio.Event()
    _statements += 1
    try:
        yield
    finally:
        _statements -= 1
        if _statements == 0 and _statements_done is not None:
            _statements_done.set()


async def screens_first(writing: bool) -> None:
    done = _statements_done
    cost = job_cost()
    if _statements == 0 or writing or done is None or cost is None:
        return
    started = time.perf_counter()
    yielded = _YIELDED.get(cost, 0.0)
    allowed = min(
        YIELD_LONGEST_SECONDS,
        YIELD_LONGEST_SECONDS + YIELD_SHARE * (started - cost.began) - yielded,
    )
    if allowed < YIELD_SHORTEST_SECONDS:
        return
    _YIELDED[cost] = yielded + allowed
    try:
        await asyncio.wait_for(done.wait(), allowed)
    except TimeoutError:
        pass
    finally:
        ended = time.perf_counter()
        _YIELDED[cost] += (ended - started) - allowed
        cost.yielded(started, ended)
