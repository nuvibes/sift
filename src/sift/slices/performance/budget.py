# SPDX-License-Identifier: AGPL-3.0-or-later
"""One wall clock for a benchmark run, shared among its stages. A stage's deadline is its weight's
part of the time left, so what one leaves unused passes to the ones after it. A first part keeps
every stage on the clock; a whole run takes the stages that choose a number off it (`OFF_CLOCK`),
so a slow or busy device measures them until they are proven rather than until time runs out."""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field

#: The whole run, the drain before it included: each part's widths read in turns, three readings
#: each at the least, as long as each part needs on a 24-thread device with a card and one share.
WHOLE_SECONDS = 900.0

#: A first folder's quick part, said on screen as about a minute.
FIRST_PART_SECONDS = 75.0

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

#: Each stage's part of a whole run, in seconds of the 900: what its readings took when measured.
WHOLE_SHARES: Mapping[str, float] = {
    ENCODING: 220,
    DECODER: 30,
    STORAGE: 140,
    PREVIEWS: 120,
    TUNING: 100,
    MODELS: 140,
    TOGETHER: 150,
}
FIRST_PART_SHARES: Mapping[str, float] = {ENCODING: 50, DECODER: 5, STORAGE: 20}

#: The stages a whole run takes off the clock: each ends on its answer or when more readings can't
#: change it, waits while other programs are busy, and is kept as it finishes; what it takes
#: lengthens the run and takes nothing from the stages after it.
OFF_CLOCK = frozenset({ENCODING, DECODER, STORAGE, PREVIEWS, MODELS})

#: The most one choice off the clock measures for, other programs' busy time included: a guard
#: against a hang, not a length (`choosing.choose` ends on its answer).
STEP_SECONDS = 600.0


def seconds_for(deadline: Deadline, clock: Callable[[], float]) -> float:
    """The time a choice has under `deadline`: what is left of it, or `STEP_SECONDS` off the clock."""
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
    off_clock: frozenset[str] = frozenset()
    """Stages given no deadline (`OFF_CLOCK`); the run's end moves by what each takes."""

    def __post_init__(self) -> None:
        self._left = dict(self.shares)
        total = sum(self.shares.values())
        self._per_share = self.seconds / total if total and math.isfinite(self.seconds) else 0.0
        if self.started is None:
            self.started = self.clock()

    def end(self) -> float:
        """The run's end now: its seconds after its start, moved by the stages off the clock."""
        now = self.clock()
        start = now if self.started is None else self.started
        ends = [*(one.began for one in self.stages[1:]), now]
        off = sum(
            end - one.began
            for one, end in zip(self.stages, ends[: len(self.stages)], strict=True)
            if one.name in self.off_clock
        )
        return start + self.seconds + off

    def stage(self, name: str) -> Deadline:
        now = self.clock()
        weight = self._left.pop(name, 0.0)
        if name in self.off_clock:
            # The shares weigh the run's seconds: a stage off the clock takes its part of them away.
            self.seconds -= weight * self._per_share
            deadline = Deadline(name, math.inf, self.clock, began=now)
            self.stages.append(deadline)
            return deadline
        end = self.end() - GRACE_SECONDS
        if math.isinf(end):
            deadline = Deadline(name, math.inf, self.clock, began=now)
        else:
            weights = weight + sum(self._left.values())
            share = max(0.0, end - now) * (weight / weights if weights else 1.0)
            deadline = Deadline(name, now + share, self.clock, began=now)
        self.stages.append(deadline)
        return deadline

    def outside(self, name: str, seconds: float) -> None:
        """A stage run off the clock (the tuning, in steps kept as they are done): its share is
        handed to the rest, and its `seconds` take nothing from them."""
        self._left.pop(name, None)
        self.seconds += max(0.0, seconds)

    def cut(self) -> list[str]:
        """The stages that reached their deadline, in the order they ran, each once."""
        return list(dict.fromkeys(one.name for one in self.stages if one.cut))
