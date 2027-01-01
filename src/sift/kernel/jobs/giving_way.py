# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import time

from sift.kernel.jobs.queue import JobQueue
from sift.kernel.jobs.queue_core import StoragesOf
from sift.kernel.log import get_logger

log = get_logger(__name__)

STRETCH = 2_000

WRITTEN_TOGETHER = 500

EVERY_SECONDS = 60.0


async def write_storages(queue: JobQueue, storages_of: StoragesOf, after: str) -> str | None:
    rows = await queue.waiting_storages(after, STRETCH)
    where = await storages_of(sorted({asset for _, asset, _ in rows if asset}))
    wrong: dict[str | None, list[str]] = {}
    for job_id, asset, written in rows:
        if asset is not None and asset in where and where[asset] != written:
            wrong.setdefault(where[asset], []).append(job_id)
    for storage, job_ids in wrong.items():
        for start in range(0, len(job_ids), WRITTEN_TOGETHER):
            await queue.write_storage(job_ids[start : start + WRITTEN_TOGETHER], storage)
    return rows[-1][0] if len(rows) == STRETCH else None


async def keep_storages(
    queue: JobQueue, storages_of: StoragesOf, stop: asyncio.Event, *, every: float = EVERY_SECONDS
) -> None:
    began, filling = time.monotonic(), True
    after: str | None = ""
    while not stop.is_set():
        try:
            after = await write_storages(queue, storages_of, after or "")
        except Exception:
            log.exception("jobs.storages_not_written")
        else:
            if filling and after is not None:
                continue
            if filling:
                filling = False
                log.info("jobs.storages_written", ms=round((time.monotonic() - began) * 1000))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=every)
