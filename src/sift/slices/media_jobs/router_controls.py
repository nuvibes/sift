# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pause, resume and cancel for a pass, a sub-task or the whole queue, and what a pass's row says
of its sub-tasks: which are off, which are paused, and what its Run now presses."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import ConfigDict, Field

from sift.kernel import wiring
from sift.kernel.access import Viewer
from sift.kernel.jobs import (
    FamilyFailure,
    Job,
    JobQueue,
    JobState,
    StepCounts,
    WorkerPool,
    counted_as,
    family_of,
    registered_families,
    registered_product_carriers,
)
from sift.kernel.jobs.families import CHECKS, PRODUCT_TYPES, Family, products_of
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.registry import (
    made_by,
    products_of_job,
    registered_handlers,
    watched_job_types,
)
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.wire import Wire
from sift.kernel.wiring import part_or_none
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.media_jobs.activity_wire import (
    JobView,
    KindOfWork,
    PartOfWork,
    RunPress,
    StepSummary,
)
from sift.slices.media_jobs.job_types import STEPS_IN

controls = APIRouter()

#: What a pass that somebody paused, or every pass while the whole queue is, says.
PAUSED = "Paused."

#: What a task still running says once it is paused: some stop after the file in hand, some at
#: their end.
FINISHING = "Finishing what it has in hand before the pause."

#: What Run now on each pass presses, by the sub-task it runs: a task, and its part that is this
#: pass's (None for all of it). A test holds every id to the task registry and every part to its task.
FAMILY_RUNS: dict[Family, tuple[tuple[str | None, str, str | None], ...]] = {
    Family.SCAN: ((None, "scan", None),),
    Family.GENERATE: ((None, "generate", None),),
    Family.FINGERPRINT: (
        ("fingerprint_file", "generate", "fingerprints"),
        ("audio_fingerprint", "music", None),
    ),
    Family.IDENTIFY: ((None, "identify", None),),
    Family.SEMANTIC: ((None, "smart-search", None),),
}


def runs(family: Family, off: Collection[str]) -> list[RunPress]:
    """Run now's presses for a pass, less a sub-task switched off."""
    return [
        RunPress(task=task, parts=None if part is None else [part])
        for job_type, task, part in FAMILY_RUNS.get(family, ())
        if job_type is None or job_type not in off
    ]


async def switched_off(
    board: Switchboard, types: Sequence[str], work: Mapping[str, KindOfWork]
) -> list[str]:
    """The family's sub-tasks switched off with none of their work queued or running."""
    off: list[str] = []
    for job_type in sorted(types):
        kind = work.get(job_type)
        if kind is not None and kind.outstanding > 0:
            continue
        if await board.shown_off(job_type):
            off.append(job_type)
    return off


def part_line(job_type: str, done: int, total: int, *, on: bool = True) -> PartOfWork:
    """One sub-task's line: its count, what a file of it is called and what it makes."""
    product = next(iter(products_of(job_type=job_type)), None)
    caption = counted_as(job_type)
    return PartOfWork(
        type=job_type, product=product, caption=caption, done=done, total=total, on=on
    )


def parts_off(off: Sequence[str], work: Mapping[str, KindOfWork]) -> list[PartOfWork]:
    """The lines of the sub-tasks switched off: drawn as off, counted in nothing."""
    lines: list[PartOfWork] = []
    for job_type in off:
        kind = work.get(job_type)
        if kind is not None and kind.total is not None:
            done = min(kind.done, kind.total)
            lines.append(part_line(job_type, done, kind.total, on=False))
    return lines


def paused_parts(pause: Pause, parts: list[PartOfWork]) -> list[PartOfWork]:
    """The pass's lines with each paused sub-task said so."""
    return [
        one.model_copy(update={"paused": True}) if one.type in pause.types else one for one in parts
    ]


def _waits_paused(steps: StepSummary, pause: Pause) -> bool:
    """Whether a run's steps wait for a Resume: all that are left, or beside ones parked on what
    this device lacks, where every task is paused."""
    if steps.state is JobState.BLOCKED:
        return pause.everything and steps.by_state.get(JobState.QUEUED.value, 0) > 0
    return steps.state is JobState.QUEUED


async def held_views(
    views: list[JobView], jobs: Sequence[Job], pool: WorkerPool | None
) -> list[JobView]:
    """A waiting row of paused work says Paused: it is not in the line while the pause holds. One
    still running says it is finishing."""
    if pool is None or not (pool.holding.held_all or pool.holding.held or pool.holding.products):
        return views
    pause = pool.holding.pause
    named = {job.id: (job.payload or {}).get("products") for job in jobs}
    # What a task naming no product would make, asked once a kind.
    unnamed: dict[str, tuple[str, ...]] = {}
    shown: list[JobView] = []
    for one in views:
        products = named.get(one.id)
        if isinstance(products, list) and products:
            made = tuple(str(it) for it in products)
        elif one.type in unnamed:
            made = unnamed[one.type]
        else:
            made = unnamed[one.type] = await made_by(one.type, ())
        held = pause.holds(one.type, made)
        if held and one.steps is not None and _waits_paused(one.steps, pause):
            steps = one.steps.model_copy(update={"state": JobState.PAUSED})
            one = one.model_copy(update={"steps": steps, "later": None})
        elif held and one.steps is None and one.state is JobState.QUEUED:
            one = one.model_copy(update={"state": JobState.PAUSED, "position": None, "later": None})
        elif held and one.steps is None and one.state is JobState.RUNNING:
            one = one.model_copy(update={"note": FINISHING, "pausing": True})
        elif held and one.steps is not None and one.steps.state is JobState.RUNNING:
            # A pause of one kind says nothing of the steps of others: they may go on.
            steps_go_on = one.steps.by_state.get(JobState.RUNNING.value, 0) > 0
            one = one.model_copy(update={"pausing": pause.everything or not steps_go_on})
        shown.append(one)
    return shown


async def failures_of(
    queue: JobQueue, tops: Sequence[Job], counts: Mapping[str, StepCounts]
) -> dict[str, FamilyFailure]:
    """The newest failure of each top that failed or holds a failed step."""
    failed = [
        job.id
        for job in tops
        if job.state is JobState.FAILED
        or (job.id in counts and counts[job.id].by_state.get("failed"))
    ]
    return await queue.family_failures(failed)


class WhichWork(Wire):
    """A family, one of its sub-tasks by job type, or with neither the whole queue."""

    model_config = ConfigDict(extra="forbid")

    family: Family | None = Field(default=None, description="A pass on Activity, by its key.")
    type: str | None = Field(
        default=None, max_length=64, description="One sub-task of a pass, by its job type."
    )
    importing: bool | None = Field(
        default=None,
        description="The files being imported: their reading and their pictures, and not a run of "
        "Generate somebody pressed.",
    )
    run: str | None = Field(
        default=None, max_length=64, description="One run, by its id: the work of what it makes."
    )


class Held(Wire):
    """What is paused after a press: the whole queue, and the job types paused one by one."""

    paused: bool
    types: list[str]


def types_of(which: WhichWork) -> tuple[list[str], list[str]] | None:
    """The job types and products a press names, or None for the whole queue; a 404 for a name
    nobody runs. A pass's products reach its work run as another pass's per-file steps; an import
    names none, so the tasks of a run of Generate, which name theirs, stay as they are."""
    if which.importing:
        reading = {t for t, f in registered_families().items() if CHECKS.get(t, f) is Family.SCAN}
        return sorted(reading.union(STEPS_IN)), []
    if which.type is not None:
        if which.type not in registered_families():
            raise HTTPException(status.HTTP_404_NOT_FOUND, "There's no task by that name.")
        return [which.type], products_of(job_type=which.type)
    if which.family is not None:
        types = sorted(
            t for t, f in registered_families().items() if CHECKS.get(t, f) is which.family
        )
        return types, products_of(which.family)
    return None


async def _named(which: WhichWork, queue: JobQueue) -> tuple[list[str], list[str]] | None:
    """`types_of`, and for a run the types that make what its products name: Fingerprint pressed
    alone runs as Generate's tasks, and is not Generate to pause."""
    if which.run is None:
        return types_of(which)
    job = await queue.get(which.run)
    if job is None or job.type not in registered_families():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There's no task by that name.")
    makes = await products_of_job(job.type, job.payload)
    if not makes:
        return types_of(WhichWork(type=job.type))
    pass_ = family_of(job.type)
    carriers = {one for one in registered_product_carriers() if family_of(one) is pass_}
    return sorted(carriers | {PRODUCT_TYPES.get(one, job.type) for one in makes}), list(makes)


def _running_pool(request: Request) -> WorkerPool:
    pool: WorkerPool | None = part_or_none(request, wiring.POOL)
    if pool is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Tasks aren't running on the computer running Sift."
        )
    return pool


@controls.post("/pause", dependencies=[Depends(csrf_protect)])
async def pause_work(
    which: WhichWork,
    pool: Annotated[WorkerPool, Depends(_running_pool)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Held:
    """Pause a pass, a sub-task or the whole queue: nothing new of it starts, and what is running
    finishes the step in its hand. Held until Resume, across a restart."""
    named = await _named(which, queue)
    pool.holding.hold(*(named or (None,)))
    return Held(paused=pool.holding.held_all, types=sorted(pool.holding.held))


@controls.post("/resume", dependencies=[Depends(csrf_protect)])
async def resume_work(
    which: WhichWork,
    pool: Annotated[WorkerPool, Depends(_running_pool)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Held:
    """Start again what a pause held, for the same pass, sub-task or whole queue. One named while
    the whole queue is paused goes on alone: every other type is held on its own from then."""
    named = await _named(which, queue)
    if named is not None and pool.holding.held_all:
        # Held before the whole is let go, so nothing else starts between the two.
        pool.holding.hold(set(registered_handlers()) - watched_job_types(), PRODUCT_TYPES)
        pool.holding.release()
    pool.holding.release(*(named or (None,)))
    return Held(paused=pool.holding.held_all, types=sorted(pool.holding.held))


@controls.post("/resume-all", dependencies=[Depends(csrf_protect)])
async def resume_everything(
    pool: Annotated[WorkerPool, Depends(_running_pool)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> Held:
    """Start again whatever a person paused: the whole queue, and each pass and sub-task paused on
    its own, which `resume` of the whole queue leaves as they were."""
    held = pool.holding.pause
    pool.holding.release(held.types, held.products)
    pool.holding.release()
    return Held(paused=pool.holding.held_all, types=sorted(pool.holding.held))
