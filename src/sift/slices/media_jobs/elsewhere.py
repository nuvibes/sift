# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a pass that another pass's tasks do for it, and the time of a pass with some."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Estimate
from sift.kernel.jobs.time_left import Task
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pass_row import FamilyOfWork


@dataclass(slots=True)
class Elsewhere:
    """The files of a pass that another pass's tasks do for it, by type, and those tasks."""

    maker: Family
    files: dict[str, int] = field(default_factory=dict)
    tasks: dict[Task, int] = field(default_factory=dict)
    #: The mean frames one of those tasks reads of its file, where known.
    frames: dict[Task, float] = field(default_factory=dict)

    @property
    def left(self) -> int:
        return max(self.files.values(), default=0)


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


def with_time(row: FamilyOfWork, estimate: Estimate) -> FamilyOfWork:
    """`row` with this range."""
    return row.model_copy(
        update={
            "quick_seconds": estimate.quick_seconds,
            "slow_seconds": estimate.slow_seconds,
            "time_unknown": None,
            "no_end": None,
        }
    )


def last_of(row: FamilyOfWork, ends: list[FamilyOfWork]) -> FamilyOfWork:
    """`row` with the time of the last of `ends` to end, or with the reason of one that has none."""
    missing = next(
        (one for one in ends if one.quick_seconds is None or one.slow_seconds is None), None
    )
    return row.model_copy(
        update={
            "quick_seconds": None
            if missing is not None
            else max(one.quick_seconds or 0 for one in ends),
            "slow_seconds": None
            if missing is not None
            else max(one.slow_seconds or 0 for one in ends),
            "time_unknown": None if missing is None else missing.time_unknown,
            "no_end": None if missing is None else missing.no_end,
        }
    )
