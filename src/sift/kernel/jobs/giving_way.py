# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job that gave way on a full lane (`lanes.GaveWay`): the next stretch of its waiting siblings
on the same storage is marked with it, so the claim passes them over too while that lane is full."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence

from sift.kernel.jobs.queue import JobQueue
from sift.kernel.jobs.queue_rows import Job
from sift.kernel.log import get_logger

log = get_logger("sift.kernel.jobs.worker_pool")

#: The storage each asset's file is read from, by the lane's key (`lanes.storage_key_of_folder`);
#: an asset left out is one whose storage is not known. From the composition root: the jobs do not
#: read assets.
StoragesOf = Callable[[Sequence[str]], Awaitable[Mapping[str, str]]]


async def mark_siblings(
    queue: JobQueue, storages_of: StoragesOf | None, job: Job, storage: str
) -> None:
    """Mark the next stretch of the job's waiting siblings whose own file is on `storage`, so
    the claim passes them over too. A sibling whose storage is not known stays unmarked and
    gives way for itself at its first read. Never the reason a settle fails."""
    if job.parent_id is None or storages_of is None:
        return
    try:
        waiting = await queue.waiting_siblings(job.parent_id, job.type)
        assets = sorted({asset for _, asset in waiting if asset})
        if not assets:
            return
        where = await storages_of(assets)
        same = [job_id for job_id, asset in waiting if asset and where.get(asset) == storage]
        marked = await queue.mark_storage(same, storage)
        log.info(
            "job.siblings_marked",
            job_id=job.id,
            storage=storage,
            looked=len(waiting),
            marked=marked,
        )
    except Exception:
        log.exception("job.siblings_unmarked", job_id=job.id, storage=storage)
