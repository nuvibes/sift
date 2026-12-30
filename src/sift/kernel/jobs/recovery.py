# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happens to unfinished work when Sift stops and starts.

One Sift, one database: at a start, a `running` row belongs to a process that is gone."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.jobs.job_line import stored
from sift.kernel.jobs.queue import JobQueue
from sift.kernel.jobs.retrying import is_database_busy, is_disk_full
from sift.kernel.log import get_logger

log = get_logger(__name__)

_INTERRUPTED = "Sift was restarted while this task was running"


async def recover(queue: JobQueue) -> tuple[list[str], list[str]]:
    """Requeue what was running when Sift stopped, and resume what a benchmark cut short paused.
    Returns (requeued, failed). Called once, before the workers start, so nothing runs twice. A job out of attempts is failed: one that brings the process down every time must stop.
    """
    # First: neither a walk that got on nor a job an orderly stop had marked failed at its work.
    refunded = await queue.refund_progressed()
    refunded += [job for job in await queue.refund_stopped() if job not in refunded]
    requeued, failed = await queue.reclaim(stale_after=None, error=_INTERRUPTED)
    # After the reclaim, which lands a benchmark's pause still asked as a paused row.
    resumed = await queue.resume_after_benchmark()

    if requeued or failed or resumed:
        log.info(
            "jobs.recovered",
            requeued=len(requeued),
            failed=len(failed),
            resumed_after_benchmark=len(resumed),
            not_charged=len(refunded),
        )

    return requeued, failed


async def unless_refused(write: Callable[[], Awaitable[object]]) -> None:
    """A stop's own write, let go where the database takes none now (damaged, held or full): the
    workers are stopped either way."""
    try:
        await write()
    except LibraryDamaged:
        return
    except Exception as error:
        if not (is_database_busy(error) or is_disk_full(error)):
            raise
        log.warning("jobs.pool.stop_unwritten", error=stored(error))
