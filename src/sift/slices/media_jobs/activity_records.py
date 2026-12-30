# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each pass's record (`task_state`), from its row and what the row was made from."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from sift.kernel.content.identity_counts import UNREAD_KINDS
from sift.kernel.jobs import JobState, registered_families
from sift.kernel.jobs.families import LONG_PASSES, PRODUCT_FAMILIES, PRODUCT_TYPES, Family
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.registry import made_by
from sift.kernel.jobs.task_state import Ends, Facts, Left, NoEnd, record_of
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.elsewhere import Elsewhere
from sift.slices.media_jobs.pass_row import FamilyOfWork

if TYPE_CHECKING:
    from sift.slices.media_jobs.activity_families import _Reads


#: The types products are counted under: what the read's files are handed on to.
_MADE = frozenset(PRODUCT_TYPES.values())


def recorded(
    answer: Mapping[str, FamilyOfWork],
    reads: _Reads,
    own: Mapping[str, int],
    coming: Mapping[str, int],
    unread: FilesToRead | None,
    recount: float | None,
) -> dict[str, FamilyOfWork]:
    """Each row with its record: `own`, by row, its own tasks queued
    or running, before the read's are counted as work of the passes after it."""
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


async def made_elsewhere(
    reads: _Reads, work: Mapping[str, KindOfWork], unread: FilesToRead | None
) -> dict[Family, Elsewhere]:
    """The files each pass has left that another pass's task will do for it, by type: Smart
    Search's of a file being imported, described by the one Identify task that reads the file.
    Those with such a task, and those not read yet where that is what an import queues."""
    families = registered_families()
    found: dict[Family, Elsewhere] = {}
    coming = {} if unread is None else _unread_by(unread)
    for carrier in sorted(reads.carriers):
        maker = families.get(carrier)
        files: dict[str, int] = {}
        for line in reads.lines:
            for key in line.products if line.type == carrier else ():
                files[key] = files.get(key, 0) + line.count
        for key in await made_by(carrier, ()):
            files[key] = files.get(key, 0) + coming.get(PRODUCT_TYPES.get(key, ""), 0)
        for key, n in files.items():
            family, job_type = PRODUCT_FAMILIES.get(key), PRODUCT_TYPES.get(key, "")
            left = 0 if (kind := work.get(job_type)) is None else (kind.waiting or 0)
            if family is None or family is maker or maker not in LONG_PASSES or not min(n, left):
                continue
            mine = found.setdefault(family, Elsewhere(maker, {}))
            mine.files[job_type] = min(left, mine.files.get(job_type, 0) + n)
    return found


def _on_the_way(
    row: FamilyOfWork, family: Family, coming: Mapping[str, int], unread_by: Mapping[str, int]
) -> tuple[int, int]:
    """The files of the pass still to be handed out: by the read, and by a run going over the
    library or the walk of the switch to new Smart Search models."""
    on = [part.type for part in row.parts if part.on]
    read = [coming.get(one, 0) + unread_by.get(one, 0) for one in on if one in _MADE]
    walked = row.handed_out_later + sum(coming.get(one, 0) for one in on if one not in _MADE)
    return max(read, default=0), walked


def queued_share(
    rows: Mapping[str, FamilyOfWork], coming: Mapping[str, int], unread: FilesToRead | None
) -> dict[Family, float]:
    """Of each pass's files left, the share with a task now, where the read has more to bring."""
    unread_by = {} if unread is None else _unread_by(unread)
    found: dict[Family, float] = {}
    for key, row in rows.items():
        on_the_way = sum(
            coming.get(part.type, 0) + unread_by.get(part.type, 0)
            for part in row.parts
            if part.on and part.type in _MADE
        )
        left = row.waiting - row.waiting_for_task
        if Family(key) is not Family.SCAN and on_the_way > 0 and left > 0:
            found[Family(key)] = max(0.0, 1 - on_the_way / left)
    return found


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
    later = sum(kind.later for one in row.types if (kind := reads.work.get(one)) is not None)
    total = row.waiting_files
    on_request = min(total, row.waiting_for_task)
    # A press alone is the row: what the read still brings is no part of it.
    pressed = reads.presses is not None and family in reads.presses and reads.presses[family].alone
    unread, walked = (0, 0) if pressed else _on_the_way(row, family, coming, unread_by)
    files = min(total - on_request, unread + walked)
    run = None if reads.ledger is None else reads.ledger.open_run(family)
    # Between two of its tasks, or two files the read hands it, the run is still going.
    going_on = run is not None and not run.stopped and (total > on_request or recount is not None)
    ends = _ends(row)
    if unread and row.queued_ends is not None:
        now = row.queued_ends
    elif unread and row.no_end is NoEnd.COUNTING:
        # Files not counted yet are coming, and say nothing of the ones with a task.
        now = Ends(unknown=NoEnd.MEASURING)
    else:
        now = ends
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
        ends=now,
        with_the_read=ends if unread else None,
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
