# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many rounds a run here can publish, and how long the run going has left by its stages."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from sift.slices.performance.budget import GRACE_SECONDS, Budget
from sift.slices.performance.selftest import FIRST_LEVELS, LEVELS, planned_levels


def planned_rounds(
    cores: int, levels: Sequence[int] = LEVELS, *, with_midpoint: bool = True
) -> int:
    """How many encode widths a run here reads in turns; without the steps between the doublings,
    a first part's."""
    return len(planned_levels(cores, levels if with_midpoint else FIRST_LEVELS))


def stage_lengths(budget: Budget, *, kind: str) -> dict[str, float]:
    """How long each stage begun took, under `kind`'s keys: to the next one's start, the last to now."""
    if not budget.stages:
        return {}
    ends = [*(one.began for one in budget.stages[1:]), budget.clock()]
    return {
        f"{kind}.{one.name}": round(end - one.began, 1)
        for one, end in zip(budget.stages, ends, strict=True)
    }


def seconds_left(budget: Budget, typical: Mapping[str, float], *, kind: str) -> float | None:
    """The run's time left: the stage going and every stage to come at its `typical` length here,
    never past the run's end, which a stage off the clock moves by its own. Without a kept length,
    the end itself; None for a run with no end."""
    now = budget.clock()
    bound = max(0.0, budget.end() - GRACE_SECONDS - now)
    prefix = f"{kind}."
    known = {name[len(prefix) :]: at for name, at in typical.items() if name.startswith(prefix)}
    if not any(name in known for name in budget.shares):
        return None if math.isinf(bound) else bound
    begun = {one.name for one in budget.stages}
    going = budget.stages[-1] if budget.stages else None
    to_come = [name for name in budget.shares if name not in begun]
    left = sum(known.get(name, 0.0) for name in to_come)
    bound += sum(known.get(name, 0.0) for name in to_come if name in budget.off_clock)
    if going is not None:
        expected = going.began + known.get(going.name, going.at - going.began)
        rest = max(0.0, min(going.at, expected) - now)
        left += rest
        bound += rest if going.name in budget.off_clock and math.isfinite(rest) else 0.0
    return min(bound, left)
