# SPDX-License-Identifier: AGPL-3.0-or-later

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

IN_HAND_FILENAME = "tasks-in-hand.json"

_INTERRUPTED = "Sift was restarted while this task was running"


def _read_in_hand(at: Path | None) -> list[str]:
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
    if at is None:
        return
    ids = [job_id for job_id, _worker in queue.in_hand]
    try:
        await asyncio.to_thread(write_json_whole, at, ids)
    except OSError:
        log.exception("jobs.in_hand_unwritten", job_count=len(ids))


async def forget_in_hand(at: Path | None) -> None:
    if at is not None:
        await asyncio.to_thread(at.unlink, missing_ok=True)


async def recover(queue: JobQueue, in_hand_at: Path | None = None) -> tuple[list[str], list[str]]:
    refunded = await queue.refund_progressed()
    refunded += [job for job in await queue.refund_stopped() if job not in refunded]
    in_hand = [
        job for job in await asyncio.to_thread(_read_in_hand, in_hand_at) if job not in refunded
    ]
    refunded += await queue.refund_in_hand(in_hand)
    requeued, failed = await queue.reclaim(stale_after=None, error=_INTERRUPTED)
    await forget_in_hand(in_hand_at)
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
    try:
        await write()
    except LibraryDamaged:
        return True
    except Exception as error:
        if not (is_database_busy(error) or is_disk_full(error)):
            raise
        log.warning("jobs.pool.stop_unwritten", error=stored(error))
        return False
    return True
