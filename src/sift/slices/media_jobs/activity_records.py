# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each pass's record (`task_state`), from its row and what the row was made from."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from sift.kernel.content.identity_counts import UNREAD_KINDS
from sift.kernel.jobs import JobState
from sift.kernel.jobs.families import PRODUCT_TYPES, Family
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.task_state import Ends, Facts, Left, NoEnd, record_of
from sift.slices.media_jobs.activity_wire import FamilyOfWork

if TYPE_CHECKING:
    from sift.slices.media_jobs.activity_families import _Reads


def recorded(
    answer: Mapping[str, FamilyOfWork],
    reads: _Reads,
    own: Mapping[str, int],
    coming: Mapping[str, int],
    unread: FilesToRead | None,
    recount: float | None,
) -> dict[str, FamilyOfWork]:
    """Each row with its record: `own`, by row, its own tasks queued or running."""
    unread_by = {} if unread is None else _unread_by(unread)
    return {
        key: one.model_copy(
            update={
                "record": record_of(
                    _facts(one, Family(key), own[key], reads, coming, unread_by, recount)
                )
            }
        )
        for key, one in answer.items()
    }


def _unread_by(unread: FilesToRead) -> dict[str, int]:
    """The walks' files not taken in yet by the type of each product that will want them."""
    found = {}
    for key, job_type in PRODUCT_TYPES.items():
        wanted = UNREAD_KINDS.get(key)
        found[job_type] = round(
            sum(n for one, n in unread.by_kind.items() if wanted is None or one in wanted)
        )
    return found


def _facts(
    row: FamilyOfWork,
    family: Family,
    own: int,
    reads: _Reads,
    coming: Mapping[str, int],
    unread_by: Mapping[str, int],
    recount: float | None,
) -> Facts:
    """What the pass's record is made from: `own`, its tasks queued or running; `coming`, by type,
    the files the library or a walk has yet to hand over."""
    on_the_way = [
        coming.get(part.type, 0) + unread_by.get(part.type, 0) for part in row.parts if part.on
    ]
    later = sum(kind.later for one in row.types if (kind := reads.work.get(one)) is not None)
    total = row.waiting_files
    on_request = min(total, row.waiting_for_task)
    # A press alone is the row: what the read still brings is no part of it.
    whole = max(on_the_way, default=0) if family is not Family.SEMANTIC else sum(on_the_way)
    pressed = reads.presses is not None and family in reads.presses and reads.presses[family].alone
    files = 0 if pressed else min(total - on_request, whole)
    run = None if reads.ledger is None else reads.ledger.open_run(family)
    # Between two of its tasks, or two files the read hands it, the run is still going.
    going_on = run is not None and not run.stopped and (total > on_request or recount is not None)
    ends = _ends(row)
    return Facts(
        on=row.on,
        ready=row.ready,
        problem=row.problem,
        held=row.held,
        later=row.later,
        running=row.running,
        waiting=max(0, own - row.running - later),
        going_on=going_on and total > 0,
        making=_making(reads, row.types),
        left=Left(queued=total - on_request - files, coming=files, on_request=on_request),
        done=row.done,
        ends=ends,
        with_the_read=ends if files else None,
        last=reads.lasts.get(family.value),
        failed=reads.failed.get(family.value),
    )


def _ends(row: FamilyOfWork) -> Ends:
    if row.quick_seconds is not None and row.slow_seconds is not None:
        return Ends(quick=row.quick_seconds, slow=row.slow_seconds)
    return Ends(unknown=row.no_end or NoEnd.FIRST_FILES)


def _making(reads: _Reads, types: Sequence[str]) -> list[str]:
    """The products the pass's running tasks make: its own types', and those its carriers name."""
    states = reads.states or {}
    made = [
        key
        for key, job_type in PRODUCT_TYPES.items()
        if job_type in types and states.get(job_type, {}).get(JobState.RUNNING.value, 0)
    ]
    for line in reads.lines:
        if line.running:
            made += [key for key in line.products if PRODUCT_TYPES.get(key) in types]
    return made
