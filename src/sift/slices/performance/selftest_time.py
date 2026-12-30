# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many rounds a run here can publish, how long each of its stages took, and its time left."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from sift.slices.performance.budget import WHOLE_SHARES, Budget
from sift.slices.performance.selftest import LEVELS, planned_levels


def planned_rounds(cores: int, levels: Sequence[int] = LEVELS) -> int:
    """How many encode widths a run here reads in turns."""
    return len(planned_levels(cores, levels))


def stage_lengths(budget: Budget, *, kind: str) -> dict[str, float]:
    """How long each stage begun took, under `kind`'s keys: to the next one's start, the last to now."""
    if not budget.stages:
        return {}
    ends = [*(one.began for one in budget.stages[1:]), budget.clock()]
    return {
        f"{kind}.{one.name}": round(end - one.began, 1)
        for one, end in zip(budget.stages, ends, strict=True)
    }


def seconds_left(budget: Budget) -> float | None:
    """The run's time left: to its fixed end, so it only ever counts down. None with no end."""
    return None if math.isinf(budget.seconds) else budget.left()


def estimated_left(budget: Budget, lengths: Mapping[str, float], *, kind: str) -> float | None:
    """The run going's time left from how long each stage took in this device's last full run
    (`stage_lengths`): the rest of the stage under way, never below none, and each stage still to
    come. None before a stage begins, and where the stage under way has no length kept here, so
    a device never fully run says nothing rather than a figure that stands still. A stage the last
    run did not have counts nothing: a device with no card skips it again."""
    if not budget.stages:
        return None
    kept = {name: lengths.get(f"{kind}.{name}") for name in WHOLE_SHARES}
    current = budget.stages[-1]
    took = kept.get(current.name)
    if took is None:
        return None
    begun = {one.name for one in budget.stages}
    rest = max(0.0, took - (budget.clock() - current.began))
    return rest + sum(value or 0.0 for name, value in kept.items() if name not in begun)


def left_or_limit(budget: Budget, lengths: Mapping[str, float], *, kind: str) -> float | None:
    """`estimated_left`, or the time to the run's fixed end on a device never fully run."""
    if kind not in lengths:
        return seconds_left(budget)
    return estimated_left(budget, lengths, kind=kind)
