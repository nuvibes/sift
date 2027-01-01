# SPDX-License-Identifier: AGPL-3.0-or-later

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
