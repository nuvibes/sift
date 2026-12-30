# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a pass that another pass's tasks do for it, and the time of a pass with some."""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

from sift.kernel.jobs.families import Family
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork


class Elsewhere(NamedTuple):
    """The files of a pass that another pass's tasks do for it, by type."""

    maker: Family
    files: dict[str, int]


def less(
    work: Mapping[str, KindOfWork], elsewhere: Mapping[Family, Elsewhere]
) -> dict[str, KindOfWork]:
    """`work` with each type's files left that its own tasks will do."""
    found = dict(work)
    for other in elsewhere.values():
        for job_type, n in other.files.items():
            kind = found[job_type]
            found[job_type] = kind.model_copy(update={"waiting": max(0, (kind.waiting or 0) - n)})
    return found


def ends_with(
    answer: dict[str, FamilyOfWork], family: Family, other: Elsewhere, *, own: bool
) -> None:
    """A pass some of whose files another pass's tasks do ends no sooner than those tasks: priced
    under its own type they would have no price for as long as the import went on."""
    row, maker = answer[family.value], answer.get(other.maker.value)
    if maker is None or row.reason is not None:
        return
    ends = [
        (one.quick_seconds, one.slow_seconds, one.time_unknown, one.no_end)
        for one in ([row, maker] if own else [maker])
    ]
    missing = next((one for one in ends if one[0] is None or one[1] is None), None)
    update: dict[str, object]
    if missing is not None:
        update = {"quick_seconds": None, "slow_seconds": None}
        update |= {"time_unknown": missing[2], "no_end": missing[3]}
    else:
        update = {
            "quick_seconds": max(one[0] or 0 for one in ends),
            "slow_seconds": max(one[1] or 0 for one in ends),
            "time_unknown": None,
            "no_end": None,
        }
    answer[family.value] = row.model_copy(update=update)
