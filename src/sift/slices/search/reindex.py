# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import index_assets
from sift.kernel.db import Database
from sift.kernel.jobs import PRESSED_FILE_PRIORITY, JobQueue
from sift.kernel.jobs.quiet_hours import AT_NOW
from sift.kernel.log import get_logger
from sift.slices.search.jobs import (
    ASSET_IDS,
    FTS_REINDEX,
    FTS_REINDEX_FILES,
    IDS_PER_JOB,
    rebuild_pending,
)

logger = get_logger(__name__)

WAITED_FOR_MOST = 200


class Reindexer:
    def __init__(self, *, database: Database, queue: JobQueue) -> None:
        self._database = database
        self._queue = queue

    async def touched(self, asset_id: str) -> None:
        try:
            await index_assets(self._database, asset_id=asset_id)
        except Exception:
            logger.exception("could not refresh the search index for an asset")

    async def touched_many(self, asset_ids: Sequence[str]) -> None:
        if len(asset_ids) > WAITED_FOR_MOST:
            await self.queue_many(asset_ids)
            return
        await self.index_now(asset_ids)

    async def index_now(self, asset_ids: Sequence[str]) -> None:
        if not asset_ids:
            return
        try:
            await index_assets(self._database, asset_ids=list(asset_ids))
        except Exception:
            logger.exception("could not refresh the search index for a group of assets")

    async def queue_many(self, asset_ids: Sequence[str]) -> None:
        ids = list(asset_ids)
        jobs = [
            (FTS_REINDEX_FILES, {ASSET_IDS: ids[at : at + IDS_PER_JOB]})
            for at in range(0, len(ids), IDS_PER_JOB)
        ]
        if not jobs:
            return
        try:
            (job_type, payload), *others = jobs
            first = await self._queue.enqueue(
                job_type, payload, priority=PRESSED_FILE_PRIORITY, at=AT_NOW
            )
            if others:
                await self._queue.enqueue_children(
                    first, others, priority=PRESSED_FILE_PRIORITY, at=AT_NOW
                )
        except Exception:
            logger.exception("could not queue a search index refresh for a group of assets")

    async def renamed(self) -> None:
        try:
            if await rebuild_pending(self._queue):
                return
            await self._queue.enqueue(FTS_REINDEX, requested_by=None)
        except Exception:
            logger.exception("could not queue a search index rebuild")
