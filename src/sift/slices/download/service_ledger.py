# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import asdict, replace

from sift.kernel.access import (
    attribute_to_person,
    by_sift,
    link_asset_to_site,
    link_username_to_asset,
    seed_site_username,
)
from sift.kernel.access.sites import keep_site_key_on
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Connection, Row
from sift.kernel.ledger import Object
from sift.kernel.vocabulary import VIA_DOWNLOAD
from sift.slices.download import naming
from sift.slices.download.service_base import (
    _GET_DOWNLOAD,
    _SET_STATE,
    _SET_STATE_FINISHED,
    _SET_WAITING,
)
from sift.slices.download.service_controls import DownloadControls
from sift.slices.download.service_sites import (
    _choice,
    _record_outcome,
    _site_filed_on,
    site_home_of,
    site_name_of,
)
from sift.slices.download.service_views import (
    _INTERRUPTED,
    JobInput,
    PasteChoices,
    UsernameFrom,
)
from sift.slices.download.sources.registry import Attribution, site_key
from sift.slices.download.sources.resolved import LeftOut

_ORPHANED = """
SELECT d.id FROM downloads d
 WHERE d.state IN ('running','queued')
   AND (SELECT j.state FROM jobs j WHERE j.id = d.job_id) = 'failed'
"""

_NEVER_QUEUED = """
SELECT d.id FROM downloads d
 WHERE d.state = 'queued' AND d.created_at < ?
   AND (d.job_id IS NULL OR NOT EXISTS (SELECT 1 FROM jobs j WHERE j.id = d.job_id))
"""

_STARTED = int(time.time())

_DONE_BY_HASH = (
    "SELECT 1 FROM downloads WHERE url_hash = ? AND state IN ('done','duplicate')"
    " AND asset_id IS NOT NULL LIMIT 1"
)

_ITEM_DONE = (
    "SELECT 1 FROM download_items WHERE url_hash = ? AND media_key = ?"
    " AND asset_id IS NOT NULL LIMIT 1"
)

_FILES_OF = (
    "SELECT di.asset_id FROM download_items di"
    " JOIN downloads d ON d.url_hash = di.url_hash"
    " WHERE d.id = ? AND di.asset_id IS NOT NULL"
    "\n -- ordered by the clock: an item has no id of its own; its key is the address and the"
    "\n -- name the Site gives the item (`media_key`)"
    "\n ORDER BY di.created_at, di.media_key"
)

_RECORD_ITEM = (
    "INSERT INTO download_items (url_hash, media_key, asset_id, created_at) VALUES (?, ?, ?, ?)"
    " ON CONFLICT(url_hash, media_key) DO UPDATE SET asset_id = excluded.asset_id"
)

_SET_DONE = (
    "UPDATE downloads SET state = ?, asset_id = ?, site = ?, username = ?, username_from = ?,"
    " filename = ?, finished_at = ?, seen_at = NULL, post_id = ?, title = ?, posted = ?,"
    " original = ?, files_offered = ?, files_left_out = ?, site_id = ?, person_id = ?,"
    " reads_refused = ?, left_out_files = ? WHERE id = ?"
)

MOST_LEFT_OUT_KEPT = 100

_LEFT_OUT_OF = "SELECT left_out_files FROM downloads WHERE id = ?"

_FOLLOW_THE_LINK = (
    "UPDATE downloads SET asset_id = ?"
    " WHERE url_hash = (SELECT url_hash FROM downloads WHERE id = ?) AND id <> ?"
    " AND state IN ('done', 'duplicate') AND asset_id IS NULL AND filename = ?"
)

_PERSON_OF_USERNAME = (
    "SELECT person_id FROM usernames WHERE site_id = ? AND name = ? COLLATE NOCASE"
    " AND person_id IS NOT NULL ORDER BY id LIMIT 1"
)

_SET_FAILED = (
    "UPDATE downloads SET state = 'failed', error = ?, error_code = ?, error_tier = ?,"
    " finished_at = ?, seen_at = NULL WHERE id = ?"
)

_SET_QUARANTINED = (
    "UPDATE downloads SET state = 'quarantined', error = ?, finished_at = ?, seen_at = NULL"
    " WHERE id = ?"
)

_SET_VIA = "UPDATE downloads SET via = ?, via_address = ? WHERE id = ?"

_SET_FOLDER = "UPDATE downloads SET folder_id = ? WHERE id = ?"


class DownloadLedger(DownloadControls):
    async def is_already_done(self, hash_value: str) -> bool:
        return await self._db.fetch_one(_DONE_BY_HASH, (hash_value,)) is not None

    async def files_of(self, download_id: str) -> list[str]:
        rows = await self._db.fetch_all(_FILES_OF, (download_id,))
        return [str(row["asset_id"]) for row in rows]

    async def left_out_of(self, download_id: str) -> list[LeftOut]:
        row = await self._db.fetch_one(_LEFT_OUT_OF, (download_id,))
        if row is None or row["left_out_files"] is None:
            return []
        return [LeftOut(**one) for one in json.loads(row["left_out_files"])]

    async def item_already_done(self, hash_value: str, media_key: str) -> bool:
        return await self._db.fetch_one(_ITEM_DONE, (hash_value, media_key)) is not None

    async def record_item(self, hash_value: str, media_key: str, *, asset_id: str) -> None:
        await self._db.execute(_RECORD_ITEM, (hash_value, media_key, asset_id, int(time.time())))

    async def job_input(self, download_id: str) -> JobInput | None:
        row = await self._db.fetch_one(
            "SELECT url, dest_folder_id, remember FROM downloads WHERE id = ?",
            (download_id,),
        )
        if row is None:
            return None
        return JobInput(
            url=str(row["url"]),
            dest_folder_id=row["dest_folder_id"],
            choices=PasteChoices(remember=_choice(row["remember"])),
        )

    async def attribute(
        self,
        *,
        asset_id: str,
        site: str,
        username: str | None,
        username_is_a_person: bool = False,
        may_create_people: bool = True,
        address: str | None = None,
    ) -> None:
        site_address = site_home_of(address)
        if username is None:
            site_id = await link_asset_to_site(
                self._db,
                asset_id=asset_id,
                site=site,
                made=by_sift(VIA_DOWNLOAD),
                site_address=site_address,
            )
            await self._keep_site_key(address, site_id)
            await self._reindexer.touched(asset_id)
            return

        site_id, username_id = await seed_site_username(
            self._db,
            site=site,
            name=username,
            made=by_sift(VIA_DOWNLOAD),
            site_address=site_address,
        )
        await self._keep_site_key(address, site_id)
        await link_username_to_asset(
            self._db, asset_id=asset_id, username_id=username_id, source=VIA_DOWNLOAD
        )
        if username_is_a_person:
            await attribute_to_person(
                self._db,
                asset_id=asset_id,
                name=username,
                username_id=username_id,
                create_if_unknown=may_create_people,
                made=by_sift(VIA_DOWNLOAD),
            )
        await self._reindexer.touched(asset_id)

    async def _keep_site_key(self, address: str | None, site_id: str) -> None:
        key = site_key(address) if address else None
        if key is None:
            return
        async with self._db.write() as connection:
            await keep_site_key_on(connection, key, site_id)

    async def filed_as(self, url: str, attribution: Attribution) -> Attribution:
        key = site_key(url)
        if key is None or attribution.site is None:
            return attribution
        filed = await self._filed_under(key)
        if filed is None:
            return attribution
        return replace(attribution, site=filed[1])

    async def seed_music(self, asset_id: str, music: str, *, url: str) -> bool:
        page: Object | None = None
        async with self._db.read() as connection:
            filed = await _site_filed_on(connection, url, site_name_of(url))
        if filed is not None:
            page = Object(kind="site", id=filed[0], name=filed[1])
        return await self._content.seed_music(asset_id, music, page=page)

    async def mark_running(self, download_id: str) -> None:
        await self._say(_SET_STATE, ("running", download_id), About.DOWNLOADS)

    async def mark_waiting(self, download_id: str, said: str) -> None:
        await self._say(_SET_WAITING, (said, download_id), About.DOWNLOADS)

    async def mark_skipped(self, download_id: str) -> None:
        await self._say(
            _SET_STATE_FINISHED, ("skipped", int(time.time()), download_id), About.DOWNLOADS
        )

    async def mark_done(
        self,
        download_id: str,
        *,
        asset_id: str | None,
        site: str | None,
        username: str | None,
        filename: str | None = None,
        was_duplicate: bool = False,
        username_from: UsernameFrom | None = None,
        named_from: naming.Facts | None = None,
        offered: int = 0,
        left_out: Sequence[LeftOut] = (),
        reads_refused: str | None = None,
    ) -> None:
        state = "duplicate" if was_duplicate else "done"
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            site_id, person_id = await _filed_ids(connection, row, site, username)
            await connection.execute(
                _SET_DONE,
                (
                    state,
                    asset_id,
                    site,
                    username,
                    None if username is None else username_from,
                    filename,
                    int(time.time()),
                    None if named_from is None else named_from.id,
                    None if named_from is None else named_from.title,
                    None
                    if named_from is None or named_from.posted is None
                    else named_from.posted.isoformat(),
                    None if named_from is None else named_from.original,
                    offered if left_out else None,
                    len(left_out) or None,
                    site_id,
                    person_id,
                    reads_refused,
                    json.dumps([asdict(one) for one in left_out[:MOST_LEFT_OUT_KEPT]])
                    if left_out
                    else None,
                    download_id,
                ),
            )
            if asset_id is not None and filename is not None:
                await connection.execute(
                    _FOLLOW_THE_LINK, (asset_id, download_id, download_id, filename)
                )
            if row is not None and asset_id is not None and not was_duplicate:
                await _record_outcome(connection, row=row, landed=asset_id, name=filename)

        if asset_id is not None and row is not None and row["url"]:
            await self._content.seed_download_url(asset_id, str(row["url"]))

    async def settle_orphans(self) -> int:
        stuck = [str(row["id"]) for row in await self._db.fetch_all(_ORPHANED)]
        for download_id in stuck:
            await self.mark_failed(download_id, error=_INTERRUPTED)
        unqueued = await self._db.fetch_all(_NEVER_QUEUED, (_STARTED,))
        for row in unqueued:
            await self._queue_for(str(row["id"]), {"download_id": str(row["id"])})
        stuck.extend(str(row["id"]) for row in unqueued)
        return len(stuck)

    async def mark_failed(
        self,
        download_id: str,
        *,
        error: str,
        code: str | None = None,
        tier: int | None = None,
    ) -> None:
        row = await self._db.fetch_one(_GET_DOWNLOAD, (download_id,))
        async with telling(self._db, EVERY_ADMIN, About.DOWNLOADS) as connection:
            await connection.execute(
                _SET_FAILED, (error, code, tier, int(time.time()), download_id)
            )
            if row is not None:
                await _record_outcome(connection, row=row, code=code)

    async def record_route(self, download_id: str, via: str, *, address: str | None = None) -> None:
        await self._say(_SET_VIA, (via, address, download_id), About.DOWNLOADS)

    async def record_folder(self, download_id: str, folder_id: str | None) -> None:
        await self._say(_SET_FOLDER, (folder_id, download_id), About.DOWNLOADS)

    async def mark_quarantined(self, download_id: str, *, error: str) -> None:
        await self._say(_SET_QUARANTINED, (error, int(time.time()), download_id), About.DOWNLOADS)


async def _filed_ids(
    connection: Connection, row: Row | None, site: str | None, username: str | None
) -> tuple[str | None, str | None]:
    filed = await _site_filed_on(connection, row["url"] if row else None, site)
    site_id = filed[0] if filed is not None else None
    person_id: str | None = None
    if site_id is not None and username is not None:
        owner = list(await connection.execute_fetchall(_PERSON_OF_USERNAME, (site_id, username)))
        person_id = str(owner[0]["person_id"]) if owner else None
    return site_id, person_id
