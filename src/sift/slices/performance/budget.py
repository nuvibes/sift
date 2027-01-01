# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

WHOLE_SECONDS = 600.0

GRACE_SECONDS = 1.0

ENCODING = "encoding"
DECODER = "decoder"
STORAGE = "storage"
PREVIEWS = "previews"
TUNING = "tuning"
MODELS = "models"
TOGETHER = "together"

WHOLE_SHARES: Mapping[str, float] = {
    ENCODING: 120,
    DECODER: 20,
    STORAGE: 90,
    PREVIEWS: 100,
    TUNING: 40,
    MODELS: 90,
    TOGETHER: 90,
}

STEP_SECONDS = 120.0


def seconds_for(deadline: Deadline, clock: Callable[[], float]) -> float:
    return max(0.0, deadline.at - clock()) if math.isfinite(deadline.at) else STEP_SECONDS


@dataclass
class Deadline:
    name: str
    at: float = math.inf
    clock: Callable[[], float] = time.monotonic
    cut: bool = False
    began: float = 0.0

    def passed(self) -> bool:
        if self.clock() >= self.at:
            self.cut = True
        return self.cut

    def part(self, of: int) -> Deadline:
        now = self.clock()
        return Deadline(self.name, now + max(0.0, self.at - now) / max(1, of), self.clock)

    async def within[T](self, step: Awaitable[T], *, grace: float = 0.0) -> T | None:
        if self.passed():
            if asyncio.iscoroutine(step):
                step.close()
            return None
        when = (
            None
            if math.isinf(self.at)
            else asyncio.get_running_loop().time() + (self.at + grace - self.clock())
        )
        timeout = asyncio.timeout_at(when)
        try:
            async with timeout:
                return await step
        except TimeoutError:
            if not timeout.expired():
                raise
            self.cut = True
            return None


@dataclass
class Budget:
    seconds: float = math.inf
    shares: Mapping[str, float] = field(default_factory=dict)
    started: float | None = None
    clock: Callable[[], float] = time.monotonic
    stages: list[Deadline] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._left = dict(self.shares)
        if self.started is None:
            self.started = self.clock()

    def end(self) -> float:
        start = self.clock() if self.started is None else self.started
        return start + self.seconds

    def left(self) -> float:
        return max(0.0, self.end() - self.clock())

    def stage(self, name: str) -> Deadline:
        now = self.clock()
        weight = self._left.pop(name, 0.0)
        end = self.end() - GRACE_SECONDS
        if math.isinf(end):
            deadline = Deadline(name, math.inf, self.clock, began=now)
        else:
            weights = weight + sum(self._left.values())
            share = max(0.0, end - now) * (weight / weights if weights else 1.0)
            deadline = Deadline(name, now + share, self.clock, began=now)
        self.stages.append(deadline)
        return deadline

    def cut(self) -> list[str]:
        return list(dict.fromkeys(one.name for one in self.stages if one.cut))
