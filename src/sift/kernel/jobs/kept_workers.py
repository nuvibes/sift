# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the workers beyond the count are kept for, and how each takes it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from sift.kernel.jobs.holding import Holding
from sift.kernel.jobs.queue import Job, JobQueue
from sift.kernel.jobs.registry import watched_job_types

#: Work a person started and is watching.
WATCHED_WORK: Final = "watched work"
#: A scan of named files, and the count of a folder (`registry.keep_a_worker_for`).
SMALL_WALKS: Final = "small walks"

#: How long, in seconds, the worker kept for small walks waits where one waits for a place.
HELD_WALK_AGAIN_SECONDS = 1.0


async def take_kept(
    queue: JobQueue, holding: Holding, limits: Mapping[str, int], worker_id: str, kept_for: str
) -> tuple[bool, Job | None]:
    """Whether work of this kind waits, and the job taken. A read goes first, so a kept worker never
    takes the writer to find nothing."""
    small = kept_for == SMALL_WALKS
    if small:
        waits = not holding.held_all and await queue.small_walk_waits()
    else:
        waits = await queue.any_waiting(watched_job_types())
    if not waits:
        return False, None
    job = await queue.claim(
        worker_id,
        limits=holding.caps(limits),
        pause=holding.pause,
        only=None if small else watched_job_types(),
        small_walks=small,
    )
    return True, job
