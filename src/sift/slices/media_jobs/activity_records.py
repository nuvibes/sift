# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each pass's record (`task_state`), from its row and what the row was made from."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING

from sift.kernel.content.identity_counts import UNREAD_KINDS
from sift.kernel.jobs import JobState, registered_families
from sift.kernel.jobs.families import LONG_PASSES, PRODUCT_FAMILIES, PRODUCT_TYPES, Family
from sift.kernel.jobs.frames_read import frames_each
from sift.kernel.jobs.queue_rows import FilesToRead
from sift.kernel.jobs.registry import made_by
from sift.kernel.jobs.task_state import Ends, Facts, Left, NoEnd, record_of
from sift.kernel.jobs.time_left import Task, task_of
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.elsewhere import Elsewhere
from sift.slices.media_jobs.frames_left import Lengths, frames_left
from sift.slices.media_jobs.pass_row import FamilyOfWork
from sift.slices.media_jobs.pooled import Priced, priced_together
from sift.slices.media_jobs.work_coming import less_standing

if TYPE_CHECKING:
    from sift.slices.media_jobs.activity_families import _Reads


#: What the Scan row and every pass after it say in place of a time before the first count of
#: what each has left lands, and while a folder is uncounted.
CALCULATING_THE_COUNT = "Calculating: counting the files in your library"

#: The types products are counted under: what the read's files are handed on to.
_MADE = frozenset(PRODUCT_TYPES.values())


def recorded(
    answer: Mapping[str, FamilyOfWork],
    reads: _Reads,
    own: Mapping[str, int],
    coming: Mapping[str, int],
    unread: FilesToRead | None,
    since: Collection[str],
) -> dict[str, FamilyOfWork]:
    """Each row with its record: `own`, by row, its own tasks queued or running, before the read's
    are counted as work of the passes after it; `since`, the rows a task of which has ended since
    what they have left was counted."""
    unread_by = {} if unread is None else _unread_by(unread)
    return {
        key: one.model_copy(
            update={
                "record": record_of(
                    _facts(one, Family(key), own[key], reads, coming, unread_by, key in since)
                )
            }
        )
        for key, one in answer.items()
    }


def counted_anew(
    answer: Mapping[str, FamilyOfWork], asked_anew: Collection[str]
) -> dict[str, FamilyOfWork]:
    """The rows as before a first count where a press gave them other files to do: a switch of
    models said every file was done, which was true of the models before it."""
    counting = Ends(unknown=NoEnd.COUNTING)
    time = {"quick_seconds": None, "slow_seconds": None, "no_end": NoEnd.COUNTING}
    none = {"done": 0, "total": 0, "waiting_files": 0, "waiting_for_task": 0}
    found = dict(answer)
    for key, one in answer.items():
        if {*asked_anew} & {*one.types}:
            ends = one.record.ends and counting
            left = {"left": Left(), "done": 0, "total": 0, "ends": ends, "would_take": None}
            record = one.record.model_copy(update=left)
            words = {"time_unknown": CALCULATING_THE_COUNT, "record": record}
            found[key] = one.model_copy(update=time | none | words)
    return found


async def made_elsewhere(
    reads: _Reads,
    work: Mapping[str, KindOfWork],
    kinds: Mapping[str, Mapping[str, float]],
    lengths: Lengths,
    unread: FilesToRead | None,
) -> dict[Family, Elsewhere]:
    """The files each pass has left that another pass's tasks will do for it, by type: Smart
    Search's, described by the one Identify task that reads the file. While such tasks are what an
    import or a run queues, they are every file with no task of the pass's own: the count of the
    files and the count of the tasks are of two moments, and their difference is nobody's work."""
    families = registered_families()
    found: dict[Family, Elsewhere] = {}
    coming = {} if unread is None else _unread_by(unread)
    for carrier in sorted(reads.carriers):
        maker = families.get(carrier)
        tasks: dict[str, dict[Task, int]] = {}
        for line in reads.lines:
            for key in line.products if line.type == carrier else ():
                task = task_of(carrier, line.products if line.named else ())
                of = tasks.setdefault(key, {})
                of[task] = of.get(task, 0) + line.count
        for key in await made_by(carrier, ()):
            if coming.get(PRODUCT_TYPES.get(key, ""), 0):
                tasks.setdefault(key, {})
        for key, of in tasks.items():
            family, job_type = PRODUCT_FAMILIES.get(key), PRODUCT_TYPES.get(key, "")
            kind = work.get(job_type)
            left = 0 if kind is None else max(0, (kind.waiting or 0) - kind.outstanding)
            if family is None or family is maker or maker not in LONG_PASSES or not left:
                continue
            mine = found.setdefault(family, Elsewhere(maker))
            mine.files[job_type] = left
            videos = lengths.get(job_type, {})
            for task, n in _by_kind(of, left, kinds.get(job_type, {})).items():
                mine.tasks[task] = max(n, mine.tasks.get(task, 0))
                if task[2] == "video" and videos:
                    made = task[1] or await made_by(carrier, ())
                    mine.frames[task] = frames_each(carrier, made, videos) or 1.0
    return found


def _by_kind(tasks: Mapping[Task, int], left: int, mix: Mapping[str, float]) -> dict[Task, int]:
    """The `left` files over these tasks and the media kinds of `mix`: at one price for every kind
    the videos after a run's pictures are timed as pictures. As they are with no mix known."""
    queued, files = sum(tasks.values()), sum(mix.values())
    if queued <= 0 or files <= 0:
        return dict(tasks)
    return {
        (job_type, products, kind): split
        for (job_type, products, _kind), n in tasks.items()
        for kind, of in mix.items()
        if (split := round(left * n / queued * of / files)) > 0
    }


def _on_the_way(
    row: FamilyOfWork, family: Family, coming: Mapping[str, int], unread_by: Mapping[str, int]
) -> tuple[int, int]:
    """The files of the pass still to be handed out: by the read, and by a run going over the
    library or the walk of the switch to new Smart Search models."""
    on = [part.type for part in row.parts if part.on]
    read = [coming.get(one, 0) + unread_by.get(one, 0) for one in on if one in _MADE]
    walked = row.handed_out_later + sum(coming.get(one, 0) for one in on if one not in _MADE)
    return max(read, default=0), walked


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
    recounting: bool,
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
    ledger = reads.ledger
    run = None if ledger is None else ledger.open_run(family)
    if recounting and ledger is not None:
        run = ledger.run_making(family)
    # Between two of its tasks, or two files the read hands it, the run is still going.
    going_on = run is not None and not run.stopped and (total > on_request or recounting)
    if row.on_the_way and total > 0 and (files or later):
        # An arriving file's own tasks make it, with no run of the pass begun.
        going_on = True
    return Facts(
        on=row.on,
        ready=row.ready,
        part=row.part_ready,
        problem=row.problem,
        lacks=row.lacks,
        parked=row.parked,
        held=row.held,
        later=row.later,
        running=row.running,
        waiting=max(0, own - row.running - later),
        going_on=going_on and total > 0,
        making=_making(reads, row.types),
        left=Left(queued=total - on_request - files, coming=files, on_request=on_request),
        done=row.done,
        ends=_ends(row, family),
        last=reads.lasts.get(family.value),
        failed=reads.failed.get(family.value),
    )


def _ends(row: FamilyOfWork, family: Family) -> Ends | None:
    if row.quick_seconds is not None and row.slow_seconds is not None:
        return Ends(quick=row.quick_seconds, slow=row.slow_seconds)
    if family is not Family.SCAN and row.no_end is None and row.waiting_files <= 0:
        # Only the run's own next walk is queued: no file of the pass is waited for.
        return None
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


async def priced_rows(
    answer: dict[str, FamilyOfWork],
    reads: _Reads,
    alone: Collection[str],
    standing: Mapping[str, int],
    lengths: Lengths,
    figures: dict[str, Priced],
    *,
    counting: Collection[Family],
    unread: FilesToRead | None,
    recount: float | None,
    pool_bound: bool,
) -> dict[str, FamilyOfWork]:
    """Each row's time left, with what it was priced from in `figures`; as it is with no pool."""
    if reads.ledger is None or reads.pool is None:
        return answer
    work, kinds = less_standing(reads.work, reads.kinds or {}, standing, reads.arriving)
    return await priced_together(
        answer,
        work,
        kinds,
        reads.ledger,
        reads.pool.concurrency,
        pool_bound,
        alone,
        counting=counting,
        figures=figures,
        unread=unread,
        recount=recount,
        carried=await made_elsewhere(reads, work, kinds, lengths, unread),
        frames=frames_left(reads.lines, lengths, reads.ledger),
    )
