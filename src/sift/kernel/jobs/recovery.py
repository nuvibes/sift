# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happens to unfinished work when Sift stops and starts.

A library is open in one process: at a start, a `running` row belongs to a process that is gone."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

from sift.kernel.db_damage import LibraryDamaged
from sift.kernel.jobs.job_line import stored
from sift.kernel.jobs.queue import JobQueue
from sift.kernel.jobs.retrying import is_database_busy, is_disk_full
from sift.kernel.log import get_logger
from sift.kernel.whole_file import write_json_whole

log = get_logger(__name__)

#: The tasks a stop cut off while another program held the database, in the data folder: the stop
#: could write nothing on their rows, and the next start gives each its try back.
IN_HAND_FILENAME = "tasks-in-hand.json"

_INTERRUPTED = "Sift was restarted while this task was running"


def _read_in_hand(at: Path | None) -> list[str]:
    """The ids a stop left written down; none where it left none, or none that can be read."""
    if at is None:
        return []
    try:
        found = json.loads(at.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        log.exception("jobs.in_hand_unread")
        return []
    return [str(one) for one in found] if isinstance(found, list) else []


async def write_down_in_hand(at: Path | None, queue: JobQueue) -> None:
    """Leave the running tasks' ids at `at`, for a stop the database takes nothing from."""
    if at is None:
        return
    ids = [job_id for job_id, _worker in queue.in_hand]
    try:
        await asyncio.to_thread(write_json_whole, at, ids)
    except OSError:
        log.exception("jobs.in_hand_unwritten", job_count=len(ids))


async def forget_in_hand(at: Path | None) -> None:
    """Nothing is owed for a stop any more: no later start gives a try back for it."""
    if at is not None:
        await asyncio.to_thread(at.unlink, missing_ok=True)


async def recover(queue: JobQueue, in_hand_at: Path | None = None) -> tuple[list[str], list[str]]:
    """Requeue what was running when Sift stopped, and resume what a benchmark cut short paused.
    Returns (requeued, failed). Called once, before the workers start, so nothing runs twice. A job out of attempts is failed: one that brings the process down every time must stop.
    `in_hand_at` is where a stop that could not write leaves what it cut off (`IN_HAND_FILENAME`).
    """
    # First: neither a walk that got on nor a job an orderly stop had marked failed at its work.
    refunded = await queue.refund_progressed()
    refunded += [job for job in await queue.refund_stopped() if job not in refunded]
    in_hand = [
        job for job in await asyncio.to_thread(_read_in_hand, in_hand_at) if job not in refunded
    ]
    refunded += await queue.refund_in_hand(in_hand)
    requeued, failed = await queue.reclaim(stale_after=None, error=_INTERRUPTED)
    await forget_in_hand(in_hand_at)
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


async def unless_refused(write: Callable[[], Awaitable[object]]) -> bool:
    """A stop's own write, let go where the database takes none now (damaged, held or full): the
    workers are stopped either way. False where the write is still owed."""
    try:
        await write()
    except LibraryDamaged:
        # A damaged library takes no work back, so nothing is owed to it.
        return True
    except Exception as error:
        if not (is_database_busy(error) or is_disk_full(error)):
            raise
        log.warning("jobs.pool.stop_unwritten", error=stored(error))
        return False
    return True
