# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib

from sift.kernel.jobs.queue import JobQueue
from sift.kernel.jobs.tuning import STALE_AFTER_SECONDS, SWEEP_INTERVAL_SECONDS
from sift.kernel.log import get_logger

log = get_logger(__name__)

_STOPPED_RESPONDING = "This task stopped responding, so Sift canceled it."


async def sweep(
    queue: JobQueue,
    *,
    stale_after: int = STALE_AFTER_SECONDS,
    quiet_before: frozenset[str] = frozenset(),
) -> frozenset[str]:
    quiet = queue.quiet_in_hand(stale_after)
    requeued, failed = await queue.reclaim(
        stale_after=stale_after, error=_STOPPED_RESPONDING, spare=quiet - quiet_before
    )
    if requeued or failed:
        log.warning(
            "jobs.watchdog.reclaimed",
            requeued=len(requeued),
            failed=len(failed),
            job_ids=[*requeued, *failed],
        )

    removed = await queue.prune_settled()
    if removed:
        log.info("jobs.watchdog.pruned", removed=removed)
    return quiet


async def run_watchdog(
    queue: JobQueue,
    stop: asyncio.Event,
    *,
    stale_after: int = STALE_AFTER_SECONDS,
    interval: float = SWEEP_INTERVAL_SECONDS,
) -> None:
    quiet: frozenset[str] = frozenset()
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval)
        if stop.is_set():
            return

        try:
            quiet = await sweep(queue, stale_after=stale_after, quiet_before=quiet)
        except Exception:
            log.exception("jobs.watchdog.failed")
            quiet = frozenset()
