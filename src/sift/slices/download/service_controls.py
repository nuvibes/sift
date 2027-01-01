# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.jobs.tuning import PRIORITY_MIN
from sift.kernel.ledger import Actor, record_event
from sift.slices.download.service_base import (
    _GET_DOWNLOAD,
    _JOB_STATE,
    _SET_STATE,
    _SET_STATE_FINISHED,
)
from sift.slices.download.service_listing import DownloadListing
from sift.slices.download.service_sites import (
    _subject_of,
)
from sift.slices.download.service_views import (
    _PAUSABLE_LEDGER_STATES,
    _TERMINAL_LEDGER_STATES,
)

_PROMOTE = (
    "UPDATE jobs SET priority = ? WHERE type = 'download' AND state = 'queued'"
    " AND id = (SELECT job_id FROM downloads WHERE id = ?)"
)

_JOB_FOR_DOWNLOAD = "SELECT job_id AS id FROM downloads WHERE id = ? AND job_id IS NOT NULL"

_HIDE = "UPDATE downloads SET hidden_at = ? WHERE id = ?"

_RESTORE = "UPDATE downloads SET hidden_at = NULL WHERE id = ? AND hidden_at IS NOT NULL"

_STATE_OF_DOWNLOAD = "SELECT state FROM downloads WHERE id = ?"


class DownloadControls(DownloadListing):
    async def cancel(self, download_id: str, *, by: str) -> bool:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        if row is None or row["state"] in _TERMINAL_LEDGER_STATES:
            return False
        job = await self._db.fetch_one(_JOB_FOR_DOWNLOAD, (download_id,))
        if job is not None:
            await self._queue.cancel(str(job["id"]))
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            await connection.execute(
                _SET_STATE_FINISHED, ("canceled", int(time.time()), download_id)
            )
            await record_event(
                connection,
                actor=Actor.user(by),
                verb="canceled",
                subject=_subject_of(row),
            )
        return True

    async def hide(self, download_id: str) -> str | None:
        row = await self._db.fetch_one(_STATE_OF_DOWNLOAD, (download_id,))
        if row is None:
            return None
        state = str(row["state"])
        if state not in _TERMINAL_LEDGER_STATES:
            return state
        await self._say(_HIDE, (int(time.time()), download_id), About.DOWNLOADS)
        return None

    async def pause(self, download_id: str, *, by: str) -> bool:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        if row is None or str(row["state"]) not in _PAUSABLE_LEDGER_STATES:
            return False
        job = await self._db.fetch_one(_JOB_FOR_DOWNLOAD, (download_id,))
        if job is not None:
            await self._queue.pause(str(job["id"]))
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            await connection.execute(_SET_STATE, ("paused", download_id))
            await record_event(
                connection,
                actor=Actor.user(by),
                verb="paused",
                subject=_subject_of(row),
            )
        return True

    async def resume(self, download_id: str, *, by: str) -> bool:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        if row is None:
            return False
        job = await self._db.fetch_one(_JOB_FOR_DOWNLOAD, (download_id,))
        job_state = None
        if job is not None:
            found = await self._db.fetch_one(_JOB_STATE, (str(job["id"]),))
            job_state = str(found["state"]) if found is not None else None
        if str(row["state"]) != "paused" and job_state != "paused":
            return False
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            await connection.execute(_SET_STATE, ("queued", download_id))
            await record_event(
                connection,
                actor=Actor.user(by),
                verb="resumed",
                subject=_subject_of(row),
            )
        if job is not None:
            await self._queue.resume(str(job["id"]))
        else:
            await self._queue_for(download_id, {"download_id": download_id})
        return True

    async def restore(self, download_id: str) -> bool:
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            before = connection.total_changes
            await connection.execute(_RESTORE, (download_id,))
            return connection.total_changes != before

    async def promote(self, download_id: str) -> bool:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        if row is None or row["state"] != "queued":
            return False
        await self._say(_PROMOTE, (PRIORITY_MIN, download_id), About.DOWNLOADS)
        return True

    async def retry(self, download_id: str) -> bool:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        if row is None or row["state"] not in {"failed", "canceled", "quarantined"}:
            return False
        await self._say(_SET_STATE, ("queued", download_id), About.DOWNLOADS)
        await self._queue_for(download_id, {"download_id": download_id})
        return True
