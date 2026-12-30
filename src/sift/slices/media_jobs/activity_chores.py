# SPDX-License-Identifier: AGPL-3.0-or-later
"""The housekeeping rows on Activity: the work that is not a pass over the library, each with its
last run."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.jobs import JobQueue, JobState, WorkerPool, WorkKind, WorkSummary
from sift.kernel.jobs.failure_words import in_plain_words
from sift.kernel.jobs.families import HOUSEKEEPING, Family, own_estimate
from sift.kernel.jobs.families import Chore as HousekeepingChore
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.schedules import get_schedule
from sift.slices.media_jobs.activity_families import NO_ROOM, Away, _running_together, later_of
from sift.slices.media_jobs.activity_families import (
    WAITING_FOR_QUIET_HOURS as WAITING_FOR_QUIET_HOURS,
)
from sift.slices.media_jobs.activity_wire import Chore
from sift.slices.media_jobs.router_controls import PAUSED

#: A chore with work outstanding, none of it running, and some of it parked until somebody gives
#: the password (`WaitingForPassword`): the row's own rows say which key, and the unlock bar asks.
WAITING_FOR_UNLOCK = "Blocked: enter your password to continue."


def _run_type(chore: HousekeepingChore) -> str:
    """The job type a chore's runs are: its task's own, where it is a task, else its own."""
    task = get_schedule(chore.task) if chore.task is not None else None
    return task.job_type if task is not None and task.job_type is not None else chore.job_type


def _paused(pool: WorkerPool | None, chore: HousekeepingChore, summary: WorkSummary) -> bool:
    """Whether a pause holds this chore, as its task's row on Tasks says it: a run already going
    goes on."""
    types = sorted({chore.job_type, _run_type(chore)})
    if any(summary.states.get(one, {}).get(JobState.RUNNING.value, 0) for one in types):
        return False
    live: list[tuple[str, tuple[str, ...]]] = [
        (one, ())
        for one in types
        if (kind := summary.run.get(one, WorkKind())).outstanding + kind.later > 0
    ]
    return (Pause() if pool is None else pool.holding.pause).covers(types, live)


async def _housekeeping(
    queue: JobQueue,
    summary: WorkSummary,
    ledger: Ledger | None,
    pool: WorkerPool | None,
    held: Mapping[str, int] | None = None,
    sealed: Mapping[str, int] | None = None,
    room: bool = True,
    away: Mapping[str, Sequence[Away]] | None = None,
) -> list[Chore]:
    """The work that is not a pass over the library, priced as a pass is, with its last run in place
    of a bar. Without `room` on the disk, what waits says so; with nothing due, what is put off to
    a later moment (`away`) says when it starts and what it waits for."""
    # The last run shown is the one Tasks shows: the task's own type where the chore is a task.
    ran_as = {chore.job_type: _run_type(chore) for chore in HOUSEKEEPING}
    # One statement for every chore, through the function the Tasks row reads, so the two agree.
    last = await queue.last_finished_runs(sorted(set(ran_as.values())))
    rows: list[Chore] = []
    for chore in HOUSEKEEPING:
        one = summary.run.get(chore.job_type, WorkKind())
        states = summary.states.get(chore.job_type, {})
        paused = _paused(pool, chore, summary)
        estimate = None
        # Paused, nothing counts down to a time until its Resume.
        if chore.priced and ledger is not None and one.outstanding > 0 and not paused:
            estimate = await ledger.estimate(
                Family.OTHER,
                [chore.job_type],
                left=one.outstanding,
                at_once=_running_together(pool, [chore.job_type]),
            )
        # Work whose length is a person's says where it stands itself, never from the runs before.
        own = None if chore.priced or one.outstanding == 0 else own_estimate(chore.job_type)
        said = None if own is None else own.seconds
        quick = said if estimate is None else estimate.quick_seconds
        slow = said if estimate is None else estimate.slow_seconds
        run = last.get(ran_as[chore.job_type])
        # Held for quiet hours by the pass's rule (`_families`): outstanding, none running, all held.
        quiet = (
            one.outstanding + one.later > 0
            and not states.get(JobState.RUNNING.value, 0)
            and int((held or {}).get(chore.job_type, 0)) >= one.outstanding + one.later
        )
        put_off = (away or {}).get(chore.job_type, ()) if one.outstanding == 0 else ()
        later = later_of(put_off)[0] if put_off else None
        waits = one.outstanding > 0 and not states.get(JobState.RUNNING.value, 0)
        rows.append(
            Chore(
                job_type=chore.job_type,
                label=chore.label,
                running=states.get(JobState.RUNNING.value, 0),
                outstanding=one.outstanding,
                later=later,
                failed=one.failed,
                quick_seconds=quick,
                slow_seconds=slow,
                last_started_at=None if run is None else run.started_at,
                last_seconds=None if run is None else run.seconds,
                last_state=None if run is None else run.state.value,
                last_error=None if run is None or run.error is None else in_plain_words(run.error),
                last_job=None if run is None else run.id,
                task=chore.task,
                reason=PAUSED
                if paused
                else NO_ROOM
                if waits and not room
                else WAITING_FOR_QUIET_HOURS
                if quiet
                else WAITING_FOR_UNLOCK
                if one.outstanding > 0
                and not states.get(JobState.RUNNING.value, 0)
                and (sealed or {}).get(chore.job_type, 0) > 0
                else chore.waiting
                if own is not None and own.waiting
                else None
                if later is None
                else later.said,
            )
        )
    return rows
