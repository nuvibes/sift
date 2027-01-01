# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass
from time import monotonic

from sift.kernel.jobs.work_ahead import COUNTING_SHARE, FRESH_FOR_SECONDS

DEFAULT_KEPT = 256


@dataclass(slots=True)
class _UnderWay[T]:
    task: asyncio.Task[T]
    askers: int


class MarkedMemo[T]:
    def __init__(self, *, kept: int = DEFAULT_KEPT) -> None:
        self._kept = kept
        self._answers: OrderedDict[tuple[Hashable, str], T] = OrderedDict()
        self._asking: dict[tuple[Hashable, str], _UnderWay[T]] = {}
        self._forgotten = 0

    async def get(self, key: Hashable, mark: str | None, compute: Callable[[], Awaitable[T]]) -> T:
        if mark is None:
            return await compute()
        at = (key, mark)
        held = self._answers.get(at)
        if held is not None:
            self._answers.move_to_end(at)
            return held
        asking = self._asking.get(at)
        if asking is None:
            asking = _UnderWay(
                asyncio.ensure_future(self._answer(at, compute, self._forgotten)), askers=0
            )
            self._asking[at] = asking
            asking.task.add_done_callback(lambda done: done.cancelled() or done.exception())
        asking.askers += 1
        try:
            return await asyncio.shield(asking.task)
        finally:
            asking.askers -= 1
            if asking.askers == 0 and not asking.task.done():
                if self._asking.get(at) is asking:
                    del self._asking[at]
                asking.task.cancel()

    async def _answer(
        self, at: tuple[Hashable, str], compute: Callable[[], Awaitable[T]], forgotten: int
    ) -> T:
        try:
            answer = await compute()
        finally:
            asking = self._asking.get(at)
            if asking is not None and asking.task is asyncio.current_task():
                del self._asking[at]
        if forgotten != self._forgotten:
            return answer
        self._answers[at] = answer
        while len(self._answers) > self._kept:
            self._answers.popitem(last=False)
        return answer

    def forget(self) -> None:
        self._answers.clear()
        self._asking.clear()
        self._forgotten += 1


class PacedAnswer[T]:
    def __init__(
        self,
        compute: Callable[[], Awaitable[T]],
        *,
        fresh_for: float = FRESH_FOR_SECONDS,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._compute = compute
        self._fresh_for = fresh_for
        self._clock = clock
        self._held: tuple[float, float, T] | None = None
        self._asking = asyncio.Lock()

    async def get(self) -> T:
        async with self._asking:
            if self._held is not None:
                at, cost, answer = self._held
                if self._clock() - at < max(self._fresh_for, cost / COUNTING_SHARE):
                    return answer
            started = self._clock()
            answer = await self._compute()
            ended = self._clock()
            self._held = (ended, ended - started, answer)
            return answer
