# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Callable

from sift.kernel.access import Viewer
from sift.kernel.jobs import (
    JobCanceled,
    JobContext,
    JobHeld,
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

BY_HAND = "Saved by hand."
ON_SCHEDULE = "On schedule."

AFTER_THAT = "Waiting for another task on this library to finish."

BUSY_RETRY_SECONDS = 10 * 60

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
    async with service.pressing:
        refusal = service.refusal_while_busy()
        if refusal is not None:
            raise Busy(refusal)
        running = await queue.list(job_type=BACKUP_RUN, state=JobState.RUNNING, limit=1)
        waiting = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
        if running.total or any(job.timing is not None for job in waiting.jobs):
            raise Busy(BUSY[BACKING_UP])
        return await queue.enqueue(BACKUP_RUN, {}, requested_by=by.id, at=AT_NOW)


class Pace:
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
    context: JobContext, *, service: BackupService, pace: Pace | None = None
) -> None:
    if context.job.timing is None and not await service.starts_on_its_own():
        log.info("backup.schedule.off")
        return

    pressed = context.job.timing is not None
    await context.set_note(BY_HAND if pressed else ON_SCHEDULE)
    pace = pace or Pace()

    async def report(fraction: float) -> None:
        await context.report_progress(fraction)
        await pace.heard(fraction)

    pace.started()
    try:
        saved = await service.run_scheduled(
            pressed=pressed,
            report=report,
            stopped=context.called_off,
        )
    except Busy as busy:
        log.info("backup.deferred_while_busy", seconds=BUSY_RETRY_SECONDS)
        raise JobHeld(AFTER_THAT, retry_in=BUSY_RETRY_SECONDS) from busy
    except PackingStopped as stopped:
        raise JobCanceled from stopped
    finally:
        pace.ended()
    if context.job.timing is not None and context.pressed_by is not None:
        await service.record_saved(saved, context.pressed_by)
    await context.set_note(f"Saved {saved.name} {'by hand' if pressed else 'on schedule'}.")
    await context.set_progress(1.0)


def register_handlers(*, service: BackupService, queue: JobQueue, pace: Pace | None = None) -> None:
    pace = pace or Pace()
    estimate_itself(BACKUP_RUN, pace.time_left)

    async def handle(context: JobContext) -> None:
        await run_backup(context, service=service, pace=pace)

    register_handler(BACKUP_RUN, handle, name="Automatic backup")
