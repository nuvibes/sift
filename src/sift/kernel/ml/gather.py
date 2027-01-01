# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sift.kernel.log import JobCost, get_logger, job_cost, reading_for
from sift.kernel.ml.runtime import DeviceUnavailable, OutOfMemory

log = get_logger(__name__)

GROUP = 8


def _made() -> set[str] | None:
    from sift.kernel.jobs.time_left import MADE_WITH

    return MADE_WITH.get()


@dataclass(eq=False)
class _Asked:
    pictures: list[Any]
    answer: asyncio.Future[list[Any]] = field(default_factory=lambda: _future())
    cost: JobCost | None = field(default_factory=job_cost)
    made: set[str] | None = field(default_factory=_made)
    since: float | None = None

    def waited(self) -> None:
        if self.since is not None and self.cost is not None:
            self.cost.waited_for_model(self.since, time.perf_counter())
        self.since = None


def _future() -> asyncio.Future[list[Any]]:
    return asyncio.get_running_loop().create_future()


@contextmanager
def _made_for(files: list[_Asked]) -> Iterator[None]:
    from sift.kernel.jobs.time_left import MADE_WITH

    ran: set[str] = set()
    token = MADE_WITH.set(ran)
    try:
        yield
    finally:
        MADE_WITH.reset(token)
        for one in files:
            if one.made is not None:
                one.made.update(ran)


class Gatherer:
    def __init__(self, run: Callable[[list[Any]], list[Any]], size: Callable[[], int]) -> None:
        self._run = run
        self._size = size
        self._room: int | None = None
        self._queue: deque[_Asked] = deque()
        self._draining: asyncio.Task[None] | None = None

    def most(self) -> int:
        size = max(1, self._size())
        return size if self._room is None else max(1, min(size, self._room))

    async def ask(self, pictures: Sequence[Any]) -> list[Any]:
        answers: list[Any] = []
        start = 0
        while start < len(pictures):
            some = list(pictures[start : start + self.most()])
            answers.extend(await self._ask_some(some))
            start += len(some)
        return answers

    def _halve(self, tried: int, failure: OutOfMemory) -> None:
        self._room = max(1, tried // 2)
        log.warning("ml.group.no_memory", tried=tried, now=self._room, detail=str(failure))

    async def _ask_some(self, pictures: list[Any]) -> list[Any]:
        asked = _Asked(pictures)
        self._queue.append(asked)
        if self._draining is None or self._draining.done():
            self._draining = asyncio.create_task(self._drain())
        else:
            asked.since = time.perf_counter()
        try:
            return await asyncio.shield(asked.answer)
        finally:
            if not asked.answer.done():
                asked.waited()
                asked.answer.cancel()
            if asked in self._queue:
                self._queue.remove(asked)

    def _take(self) -> list[_Asked]:
        most = self.most()
        group = [self._queue.popleft()]
        held = len(group[0].pictures)
        while self._queue and held + len(self._queue[0].pictures) <= most:
            held += len(self._queue[0].pictures)
            group.append(self._queue.popleft())
        return group

    async def _drain(self) -> None:
        group: list[_Asked] = []
        try:
            while self._queue:
                group = [one for one in self._take() if not one.answer.done()]
                await self._read(group)
                group = []
        except BaseException:
            stopped = DeviceUnavailable("The model's queue stopped before this file was read.")
            for one in [*group, *self._queue]:
                _fail(one, stopped)
            self._queue.clear()
            raise

    async def _run_for(self, files: list[_Asked], pictures: list[Any]) -> list[Any]:
        for one in files:
            one.waited()
        with reading_for(one.cost for one in files), _made_for(files):
            return await asyncio.to_thread(self._run, pictures)

    async def _read(self, group: list[_Asked]) -> None:
        if self.most() == 1 or len(group) <= 1:
            await self._apart(group)
            return
        pictures = [picture for one in group for picture in one.pictures]
        try:
            answers = await self._run_for(group, pictures)
        except DeviceUnavailable as failure:
            for one in group:
                _fail(one, failure)
            return
        except Exception as failure:
            if isinstance(failure, OutOfMemory):
                self._halve(len(pictures), failure)
            else:
                log.info("ml.group.read_apart", files=len(group), error=type(failure).__name__)
            await self._apart(group)
            return
        at = 0
        for one in group:
            if not one.answer.done():
                one.answer.set_result(answers[at : at + len(one.pictures)])
            at += len(one.pictures)

    async def _apart(self, group: list[_Asked]) -> None:
        for one in group[1:]:
            one.waited()
            one.since = time.perf_counter()
        for one in group:
            await self._each(one)

    async def _each(self, one: _Asked) -> None:
        if one.answer.done():
            return
        answers: list[Any] = []
        try:
            while len(answers) < len(one.pictures):
                some = one.pictures[len(answers) : len(answers) + self.most()]
                try:
                    answers.extend(await self._run_for([one], some))
                except OutOfMemory as failure:
                    if len(some) == 1:
                        raise
                    self._halve(len(some), failure)
        except Exception as failure:
            _fail(one, failure)
            return
        if not one.answer.done():
            one.answer.set_result(answers)


def _fail(one: _Asked, failure: BaseException) -> None:
    if not one.answer.done():
        one.answer.set_exception(failure)
