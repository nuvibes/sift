# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tasks parked on what this device lacks: they wait for a download, never for their turn."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.jobs import JobState, Readiness, registered_product_carriers
from sift.kernel.jobs.families import PRODUCT_FAMILIES, Family
from sift.kernel.jobs.queue import LiveProducts, LiveWork
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.presses import still_going

_States = Mapping[str, Mapping[str, int]] | None


def with_a_turn(lines: Sequence[LiveProducts | LiveWork]) -> list[LiveProducts | LiveWork]:
    """The carriers' live rows less the parked ones."""
    found: list[LiveProducts | LiveWork] = []
    for line in lines:
        if isinstance(line, LiveWork):
            found += still_going([line])
        elif not line.parked:
            found.append(line)
    return found


def _blocked(states: _States, job_type: str) -> int:
    return (states or {}).get(job_type, {}).get(JobState.BLOCKED.value, 0)


def less_the_parked(work: Mapping[str, KindOfWork], states: _States) -> dict[str, KindOfWork]:
    """The work with no parked row among the outstanding ones."""
    return {
        key: one.model_copy(update={"outstanding": max(one.later, one.outstanding - parked)})
        if (parked := _blocked(states, key))
        else one
        for key, one in work.items()
    }


def with_the_parked(
    answer: Mapping[str, FamilyOfWork],
    lines: Sequence[LiveProducts | LiveWork],
    states: _States,
    readiness: Mapping[Family, Readiness],
) -> dict[str, FamilyOfWork]:
    """Each row with how many of its tasks are parked, and whose models it lacks. One task makes
    several passes' work and is parked on what one of them lacks, so a pass that is ready itself
    is told what that is."""
    carriers = registered_product_carriers()
    lacks = {family.value: one.lacks for family, one in readiness.items() if not one.ready}
    stands = next((key for key, row in answer.items() if row.on and row.problem is not None), None)
    found: dict[str, FamilyOfWork] = {}
    for key, row in answer.items():
        parked = sum(_blocked(states, one) for one in row.types if one not in carriers) + sum(
            line.parked
            for line in lines
            if any(PRODUCT_FAMILIES.get(made) == key for made in line.products)
        )
        update: dict[str, object] = {"parked": parked, "lacks": lacks.get(key)}
        if parked and row.ready and stands is not None:
            update |= {"problem": answer[stands].problem, "lacks": lacks.get(stands)}
        found[key] = row.model_copy(update=update)
    return found
