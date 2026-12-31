# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pictures from many files read by a model in one run, gathered in front of its process.

A card reads eight pictures in little more than the time of two, but one file is mostly one
picture. So every file's pictures are queued here, and whatever is queued when the model is free
goes in together, up to the group's size. Nothing waits for more to come: a lone picture is read
at once, and a group only forms from what queued while the previous run was under way.

A file's pictures are queued a group's size at a time, so a long video holds at most one group of
pictures here while it waits. A group that fails is read again file by file, so one bad picture
fails its own file only; a file whose job stops (cancelled or paused) takes its pictures out.

The size is the model's own (`ml.tuned`), and the one step taken while running is for memory: a
card that refuses a group halves the size for the rest of the process, and the group is read
again at the smaller size, so no file fails for it. A card refusing one picture is lost, as ever.
"""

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

#: How many pictures a card reads in one run until the model's own size is measured
#: (`ml.tuned`): on both cards tried, where the time a picture stopped falling (7800 XT 2.3 ms a
#: picture at 8 against 5.0 alone; RTX 5060 Ti 1.5 against 3.4).
GROUP = 8


def _made() -> set[str] | None:
    from sift.kernel.jobs.time_left import MADE_WITH

    return MADE_WITH.get()


@dataclass(eq=False)
class _Asked:
    """One file's pictures waiting, and where their answers go."""

    pictures: list[Any]
    answer: asyncio.Future[list[Any]] = field(default_factory=lambda: _future())
    #: The asking file's job, which the task that reads the queue is not.
    cost: JobCost | None = field(default_factory=job_cost)
    #: What that job was made with (`time_left.made_with`).
    made: set[str] | None = field(default_factory=_made)
    #: When it began to wait for the model, None while it does not.
    since: float | None = None

    def waited(self) -> None:
        if self.since is not None and self.cost is not None:
            self.cost.waited_for_model(self.since, time.perf_counter())
        self.since = None


def _future() -> asyncio.Future[list[Any]]:
    return asyncio.get_running_loop().create_future()


@contextmanager
def _made_for(files: list[_Asked]) -> Iterator[None]:
    """What the block runs is noted for each of these files' jobs, not for the job it runs in."""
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
    """One model's queue: `run` reads a list of pictures, one answer each, off the event loop;
    `size` says how many it takes together now (1 on the processor)."""

    def __init__(self, run: Callable[[list[Any]], list[Any]], size: Callable[[], int]) -> None:
        self._run = run
        self._size = size
        #: Halved for the rest of the process each time the card refuses a group for memory.
        self._room: int | None = None
        self._queue: deque[_Asked] = deque()
        self._draining: asyncio.Task[None] | None = None

    def most(self) -> int:
        """How many pictures go in one run now: the model's size, under what memory allowed."""
        size = max(1, self._size())
        return size if self._room is None else max(1, min(size, self._room))

    async def ask(self, pictures: Sequence[Any]) -> list[Any]:
        """Every picture's answer, in order; raises what reading this file's pictures raised."""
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
            # A stopped job's pictures leave the queue; a run already under way finishes unread.
            if not asked.answer.done():
                asked.waited()
                asked.answer.cancel()
            if asked in self._queue:
                self._queue.remove(asked)

    def _take(self) -> list[_Asked]:
        """What is queued now, whole files only, up to the group's size; at least one file."""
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
            # Stopped from outside (the server closing): nobody is left waiting on an answer.
            stopped = DeviceUnavailable("The model's queue stopped before this file was read.")
            for one in [*group, *self._queue]:
                _fail(one, stopped)
            self._queue.clear()
            raise

    async def _run_for(self, files: list[_Asked], pictures: list[Any]) -> list[Any]:
        """One run of the model, for these files: their wait for it is over."""
        for one in files:
            one.waited()
        with reading_for(one.cost for one in files), _made_for(files):
            return await asyncio.to_thread(self._run, pictures)

    async def _read(self, group: list[_Asked]) -> None:
        """One group: in one run, else file by file."""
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
            else:  # one file's picture, most likely: each file on its own
                log.info("ml.group.read_apart", files=len(group), error=type(failure).__name__)
            await self._apart(group)
            return
        at = 0
        for one in group:
            if not one.answer.done():
                one.answer.set_result(answers[at : at + len(one.pictures)])
            at += len(one.pictures)

    async def _apart(self, group: list[_Asked]) -> None:
        """Each file on its own, the later ones waiting while the ones before them are read."""
        for one in group[1:]:
            one.waited()
            one.since = time.perf_counter()
        for one in group:
            await self._each(one)

    async def _each(self, one: _Asked) -> None:
        """One file's pictures on their own, in runs of `most`; a refusal for memory halves it
        and the same pictures are read again."""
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
