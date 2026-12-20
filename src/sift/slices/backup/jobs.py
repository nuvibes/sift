# SPDX-License-Identifier: AGPL-3.0-or-later
"""The backup as a queued job: the schedule's, so a machine that was off catches up, and a press's,
so the press answers immediately and the backup is a task the screen follows."""

from __future__ import annotations

import time
from collections.abc import Callable

from sift.kernel.access import Viewer
from sift.kernel.jobs import (
    WAITED_ON_PRIORITY,
    JobCanceled,
    JobContext,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.jobs.families import OwnEstimate, estimate_itself
from sift.kernel.jobs.quiet_hours import AT_NOW
from sift.kernel.log import get_logger
from sift.slices.backup.packing import REPORT_EVERY, PackingStopped
from sift.slices.backup.service import BACKING_UP, BUSY, BackupService, Busy

log = get_logger(__name__)

BACKUP_RUN = "backup_run"

#: What a run says while it runs: which kind of backup it is.
BY_HAND = "Saved by hand."
ON_SCHEDULE = "On its schedule."

#: How long a backup that comes due during a restore, duplicate or switch waits.
BUSY_RETRY_SECONDS = 10 * 60

#: The stretch a run is watched over before its pace says a time: two of its reports at least.
MEASURED_FOR = 2 * REPORT_EVERY

__all__ = [
    "BACKUP_RUN",
    "BUSY_RETRY_SECONDS",
    "Pace",
    "ask_to_save",
    "register_handlers",
    "run_backup",
]


async def ask_to_save(service: BackupService, queue: JobQueue, by: Viewer) -> str:
    """Queue a backup saved by hand and answer its job id; refused while one is waiting or running,
    or while other work holds the library. The job does the work and its own checks."""
    async with service.pressing:
        refusal = service.refusal_while_busy()
        if refusal is not None:
            raise Busy(refusal)
        running = await queue.list(job_type=BACKUP_RUN, state=JobState.RUNNING, limit=1)
        waiting = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
        # A schedule's next run waits for its moment and is no press; a pressed one is.
        if running.total or any(job.timing is not None for job in waiting.jobs):
            raise Busy(BUSY[BACKING_UP])
        return await queue.enqueue(
            BACKUP_RUN, {}, priority=WAITED_ON_PRIORITY, requested_by=by.id, at=AT_NOW
        )


class Pace:
    """How fast the running backup packs, by this run's own measure: what Activity's row says as
    Time left. Nothing is said until the run has packed for `MEASURED_FOR`, so a time is never
    a guess from the runs before."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._running = False
        self._first: tuple[float, float] | None = None
        self._last: tuple[float, float] | None = None

    def started(self) -> None:
        self._running, self._first, self._last = True, None, None

    def ended(self) -> None:
        self._running, self._first, self._last = False, None, None

    async def heard(self, fraction: float) -> None:
        """One report of the share packed. Measured from the first share above nothing."""
        now = self._clock()
        if self._first is None and fraction > 0:
            self._first = (now, fraction)
        self._last = (now, fraction)

    def time_left(self) -> OwnEstimate:
        if not self._running or self._first is None or self._last is None:
            return OwnEstimate()
        (began, packed_then), (at, packed) = self._first, self._last
        if at - began < MEASURED_FOR or packed <= packed_then:
            return OwnEstimate()
        per_second = (packed - packed_then) / (at - began)
        return OwnEstimate(seconds=round(max(0.0, 1.0 - packed) / per_second))


async def run_backup(
    context: JobContext, *, service: BackupService, queue: JobQueue, pace: Pace | None = None
) -> None:
    """Take one backup and rotate the folder; a press runs whatever the schedule says."""
    if context.job.timing is None and not await service.starts_on_its_own():
        log.info("backup.schedule.off")
        return

    pressed = context.job.timing is not None
    # Said from the start, so a run on Activity is told apart from one saved by hand.
    await context.set_note(BY_HAND if pressed else ON_SCHEDULE)
    pace = pace or Pace()

    async def report(fraction: float) -> None:
        await context.report_progress(fraction)
        await pace.heard(fraction)

    pace.started()
    try:
        # A press is a backup made by hand, kept as one: named so and never rotated away.
        saved = await service.run_scheduled(
            pressed=pressed,
            report=report,
            stopped=context.called_off,
        )
    except Busy:
        # Put back with the same timing, so a press stays a press and no second run is placed.
        log.info("backup.deferred_while_busy", seconds=BUSY_RETRY_SECONDS)
        await queue.enqueue(
            BACKUP_RUN,
            run_after=int(service.now()) + BUSY_RETRY_SECONDS,
            at=context.job.timing,
        )
        return
    except PackingStopped as stopped:
        # Stopped or Sift closing: the half-made archive is already gone.
        raise JobCanceled from stopped
    finally:
        pace.ended()
    if context.job.timing is not None and context.pressed_by is not None:
        await service.record_saved(saved, context.pressed_by)
    # The run's own sentence: the file it saved, by name (never its path), which the Tasks row and
    # the Backup pane say as the last run.
    await context.set_note(f"Saved {saved.name} {'by hand' if pressed else 'on its schedule'}.")
    await context.set_progress(1.0)


def register_handlers(*, service: BackupService, queue: JobQueue, pace: Pace | None = None) -> None:
    """Claim the backup job type. Called once, at boot, before anything can enqueue one.

    Activity's Time left for it is this run's own pace (`Pace`): how fast a backup packs depends
    on what is in it, so the runs before say nothing about this one."""
    pace = pace or Pace()
    estimate_itself(BACKUP_RUN, pace.time_left)

    async def handle(context: JobContext) -> None:
        await run_backup(context, service=service, queue=queue, pace=pace)

    register_handler(BACKUP_RUN, handle, name="Backing up")
