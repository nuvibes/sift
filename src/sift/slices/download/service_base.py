# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from typing import Any

from sift.kernel.access.sites import site_for_key_on
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import PRESSED_FILE_PRIORITY, JobQueue
from sift.kernel.seams import ReindexSeam
from sift.slices.download import naming
from sift.slices.download.secrets import SecretStore
from sift.slices.download.service_sites import (
    _flag,
)
from sift.slices.download.service_views import (
    DOWNLOAD,
    FOLLOW_THE_SETTINGS,
    PasteChoices,
)
from sift.slices.download.sources import url_hash

_INSERT_DOWNLOAD = (
    "INSERT INTO downloads"
    " (job_id, id, url, url_hash, dest_folder_id, aimed_kind, aimed_id, aimed_by, created_at,"
    " remember, requested_by)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_AIM_OF_DOWNLOAD = "SELECT aimed_kind, aimed_id, aimed_by FROM downloads WHERE id = ?"

_GET_DOWNLOAD = "SELECT * FROM downloads WHERE id = ?"

_SET_STATE = "UPDATE downloads SET state = ?, finished_at = NULL, waiting = NULL WHERE id = ?"

_SET_STATE_FINISHED = (
    "UPDATE downloads SET state = ?, finished_at = ?, seen_at = NULL, waiting = NULL WHERE id = ?"
)

_SET_WAITING = "UPDATE downloads SET waiting = ? WHERE id = ?"

_URL_FOR_DOWNLOAD = "SELECT id FROM downloads WHERE id = ?"

_SET_JOB = "UPDATE downloads SET job_id = ? WHERE id = ?"

_JOB_STATE = "SELECT state FROM jobs WHERE id = ?"

_NEWEST_CREATOR = (
    "SELECT username FROM downloads WHERE site = ? AND state IN ('done', 'duplicate')"
    " AND username IS NOT NULL ORDER BY id DESC LIMIT 1"
)

_NEWEST_CREATOR_OF_SITE = (
    "SELECT username FROM downloads WHERE site_id = ? AND state IN ('done', 'duplicate')"
    " AND username IS NOT NULL ORDER BY id DESC LIMIT 1"
)

_NEWEST_NAMED = (
    "SELECT site, username, original, post_id, title, posted, finished_at FROM downloads"
    " WHERE site = ? AND state IN ('done', 'duplicate') AND original IS NOT NULL"
    " ORDER BY id DESC LIMIT 1"
)

_NEWEST_NAMED_OF_SITE = (
    "SELECT site, username, original, post_id, title, posted, finished_at FROM downloads"
    " WHERE site_id = ? AND state IN ('done', 'duplicate') AND original IS NOT NULL"
    " ORDER BY id DESC LIMIT 1"
)


class DownloadBase:
    def __init__(
        self,
        database: Database,
        queue: JobQueue,
        secrets: SecretStore,
        reindexer: ReindexSeam,
        content: ContentStore,
    ) -> None:
        self._db = database
        self._queue = queue
        self._secrets = secrets
        self._reindexer = reindexer
        self._content = content

    async def _filed_under(self, key: str) -> tuple[str, str] | None:
        async with self._db.read() as connection:
            return await site_for_key_on(connection, key)

    async def site_name_now(self, key: str, site: str) -> str:
        filed = await self._filed_under(key)
        return site if filed is None else filed[1]

    async def newest_named(self, key: str, site: str) -> naming.Facts | None:
        filed = await self._filed_under(key)
        if filed is None:
            row = await self._db.fetch_one(_NEWEST_NAMED, (site,))
        else:
            row = await self._db.fetch_one(_NEWEST_NAMED_OF_SITE, (filed[0],))
        if row is None:
            return None
        said = row["posted"]
        posted: date | datetime | None = None
        if isinstance(said, str) and said:
            posted = date.fromisoformat(said) if len(said) == 10 else datetime.fromisoformat(said)
        finished = row["finished_at"]
        return naming.Facts(
            site=row["site"] if filed is None else filed[1],
            username=row["username"],
            original=str(row["original"]),
            when=None if finished is None else datetime.fromtimestamp(int(finished), UTC),
            id=row["post_id"],
            title=row["title"],
            posted=posted,
        )

    async def newest_creator(self, key: str, site: str) -> str | None:
        filed = await self._filed_under(key)
        if filed is None:
            row = await self._db.fetch_one(_NEWEST_CREATOR, (site,))
        else:
            row = await self._db.fetch_one(_NEWEST_CREATOR_OF_SITE, (filed[0],))
        return None if row is None else str(row["username"])

    async def _say(self, sql: str, params: tuple[object, ...], about: About) -> None:
        await self._db.execute(sql, params)
        announce_now(EVERY_ADMIN, about)

    async def submit_url(
        self,
        *,
        url: str,
        dest_folder_id: str | None = None,
        aimed_kind: str | None = None,
        aimed_id: str | None = None,
        aimed_by: str | None = None,
        choices: PasteChoices = FOLLOW_THE_SETTINGS,
        requested_by: str | None = None,
    ) -> str:
        download_id = new_id()
        await self._queue.enqueue(
            DOWNLOAD,
            {"download_id": download_id},
            priority=PRESSED_FILE_PRIORITY,
            with_row=(
                _INSERT_DOWNLOAD,
                (
                    download_id,
                    url,
                    url_hash(url),
                    dest_folder_id,
                    aimed_kind,
                    aimed_id,
                    aimed_by,
                    int(time.time()),
                    _flag(choices.remember),
                    requested_by,
                ),
            ),
        )
        announce_now(EVERY_ADMIN, About.DOWNLOADS)
        return download_id

    async def _queue_for(self, download_id: str, payload: dict[str, Any]) -> None:
        job_id = await self._queue.enqueue(DOWNLOAD, payload, priority=PRESSED_FILE_PRIORITY)
        await self._say(_SET_JOB, (job_id, download_id), About.DOWNLOADS)

    async def aim_of(self, download_id: str) -> tuple[str, str, str] | None:
        row = await self._db.fetch_one(_AIM_OF_DOWNLOAD, (download_id,))
        if row is None:
            return None
        kind, target, user_id = row["aimed_kind"], row["aimed_id"], row["aimed_by"]
        if not kind or not target or not user_id:
            return None
        return str(kind), str(target), str(user_id)

    async def fetch_anyway(self, download_id: str) -> bool:
        if await self._db.fetch_one(_URL_FOR_DOWNLOAD, (download_id,)) is None:
            return False
        await self._say(_SET_STATE, ("queued", download_id), About.DOWNLOADS)
        await self._queue_for(download_id, {"download_id": download_id, "ignore_ledger": True})
        return True
