# SPDX-License-Identifier: AGPL-3.0-or-later
"""One wall clock for a benchmark run, shared among its stages. A stage's deadline is its weight's
part of the time left, so what one leaves unused passes to the ones after it. Every stage is on
the clock: a run never lasts past `WHOLE_SECONDS`, on any device, and each stage ends with an
answer and how sure it is."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

#: The whole run, the drain before it and the waits while other programs are busy included.
WHOLE_SECONDS = 600.0

#: How long past a stage's deadline the backstop waits, so the stage's own deadline ends a take
#: first and keeps what it measured.
GRACE_SECONDS = 1.0

ENCODING = "encoding"
DECODER = "decoder"
STORAGE = "storage"
PREVIEWS = "previews"
TUNING = "tuning"
MODELS = "models"
TOGETHER = "together"

#: Each stage's weight in a run: its part of the time left when it begins, beside the stages still
#: to come. A stage a device has no use for (no card, no model) is left out, and its part goes to
#: the others. The drain's wait comes out of the same 600 s.
WHOLE_SHARES: Mapping[str, float] = {
    ENCODING: 120,
    DECODER: 20,
    STORAGE: 90,
    PREVIEWS: 100,
    TUNING: 40,
    MODELS: 90,
    TOGETHER: 90,
}

#: The most a choice with no deadline takes (a storage read by itself, outside a run).
STEP_SECONDS = 120.0


def seconds_for(deadline: Deadline, clock: Callable[[], float]) -> float:
    """The time a choice has under `deadline`: what is left of it, or `STEP_SECONDS` with none."""
    return max(0.0, deadline.at - clock()) if math.isfinite(deadline.at) else STEP_SECONDS


@dataclass
class Deadline:
    """A stage's end on the run's clock; past it the stage keeps what it has and stops."""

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
        """An equal part of what's left, for one of `of` things the stage still has to do."""
        now = self.clock()
        return Deadline(self.name, now + max(0.0, self.at - now) / max(1, of), self.clock)

    async def within[T](self, step: Awaitable[T], *, grace: float = 0.0) -> T | None:
        """`step`, ended at the deadline: a cancel ends the tools it started. None when cut."""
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
    """The run's clock and the stages' weights; `stage` hands each its deadline as it begins."""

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
        """The run's end: its seconds after its start, fixed when it begins."""
        start = self.clock() if self.started is None else self.started
        return start + self.seconds

    def left(self) -> float:
        """Seconds to the run's end, never below none; a run with no end has none to say."""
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
        """The stages that reached their deadline, in the order they ran, each once."""
        return list(dict.fromkeys(one.name for one in self.stages if one.cut))
