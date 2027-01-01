# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from typing import Any

from sift.kernel.changes import About, announce, announce_arrival, who_may_see_these_files
from sift.kernel.config import Settings
from sift.kernel.content.identity_models import Asset, Location, asset_from_row, location_from_row
from sift.kernel.db import Connection, Database, Row, in_clause
from sift.kernel.db_judged import Run
from sift.kernel.ids import new_id
from sift.kernel.ingress import CLASSIFIER_VERSION, MediaType
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sorting import sort_key

# quirk: SQLite's RETURNING gives no row for a conflict settled by DO NOTHING
_UPSERT_ASSET = """
INSERT INTO assets
       (id, identity, identity_version, media_type, mime, size_bytes, original_filename,
        filename_sort, added_at, classified_version, turn_apart)
VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(identity) DO UPDATE SET identity = excluded.identity
RETURNING *
"""

_ADD_LOCATION = """
INSERT INTO asset_locations (
    id, asset_id, root_id, folder_id, rel_path, filename,
    size_bytes, mtime, status, first_seen_at, last_seen_at,
    archive_rel_path, member_path
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'present', ?, ?, ?, ?)
ON CONFLICT(root_id, rel_path) DO UPDATE SET
    asset_id         = excluded.asset_id,
    folder_id        = excluded.folder_id,
    filename         = excluded.filename,
    size_bytes       = excluded.size_bytes,
    mtime            = excluded.mtime,
    status           = 'present',
    last_seen_at     = excluded.last_seen_at,
    archive_rel_path = excluded.archive_rel_path,
    member_path      = excluded.member_path
RETURNING *
"""

_END_UNPLACED = """
DELETE FROM assets
 WHERE id IN (?*)
   AND NOT EXISTS (SELECT 1 FROM asset_locations l
                    WHERE l.asset_id = assets.id
                      AND l.id NOT IN (SELECT value FROM json_each(?)))
RETURNING id
"""

_UNSTRAND = "UPDATE assets SET stranded_at = NULL WHERE id = ? AND stranded_at IS NOT NULL"


class StoreCore:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._settings = settings
        self._legacy_remaining: bool | None = None
        self._clock = clock
        self._held_counts: dict[tuple[object, ...], tuple[str, float, object]] = {}

    def _now(self) -> int:
        return int(self._clock())

    async def _end_unplaced(
        self, connection: Connection, asset_ids: Sequence[str], going: Sequence[str] = ()
    ) -> list[str]:
        if not asset_ids:
            return []
        ended: list[str] = []
        wanted = list(dict.fromkeys(asset_ids))
        copies = json.dumps(list(going))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_END_UNPLACED, wanted[start : start + MAX_PAGE_SIZE])
            rows = await connection.execute_fetchall(sql, [*params, copies])
            ended.extend(str(row["id"]) for row in rows)
        return ended

    async def _write(self, sql: str, params: tuple[Any, ...]) -> list[Row]:
        async with self._db.write() as connection:
            return list(await connection.execute_fetchall(sql, params))

    async def _write_record(self, sql: str, params: tuple[Any, ...], *, of: str) -> list[Row]:
        async with self._db.write() as connection:
            before = connection.total_changes
            rows = list(await connection.execute_fetchall(sql, params))
            if connection.total_changes != before:
                announce(await who_may_see_these_files(connection, [of]), About.LIBRARY)
            return rows

    async def _write_moving_files(
        self,
        sql: str,
        params: tuple[Any, ...],
        *,
        then: tuple[str, tuple[Any, ...]] | None = None,
    ) -> list[Row]:
        async with self._db.write() as connection:
            rows = list(await connection.execute_fetchall(sql, params))
            if rows:
                if then is not None:
                    await connection.execute(*then)
                announce_arrival()
            return rows

    async def _upsert_asset(
        self,
        connection: Connection,
        *,
        digest: str,
        media: MediaType,
        size_bytes: int,
        original_filename: str | None,
        now: int,
        turn_apart: bool | None = None,
    ) -> tuple[Asset, bool]:
        minted = new_id()
        rows = list(
            await connection.execute_fetchall(
                _UPSERT_ASSET,
                (
                    minted,
                    digest,
                    media.kind.value,
                    media.mime,
                    size_bytes,
                    original_filename,
                    sort_key(original_filename) if original_filename else None,
                    now,
                    CLASSIFIER_VERSION,
                    None if turn_apart is None else int(turn_apart),
                ),
            )
        )
        asset = asset_from_row(rows[0])
        return asset, asset.id == minted

    def _add_location(
        self,
        run: Run,
        *,
        asset_id: str,
        root_id: str,
        folder_id: str | None,
        rel_path: str,
        size_bytes: int | None,
        mtime: int | None,
        now: int,
        archive_rel_path: str | None = None,
        member_path: str | None = None,
    ) -> Location:
        rows = run(
            _ADD_LOCATION,
            (
                new_id(),
                asset_id,
                root_id,
                folder_id,
                rel_path,
                rel_path.rsplit("/", 1)[-1],
                size_bytes,
                mtime,
                now,
                now,
                archive_rel_path,
                member_path,
            ),
        )
        run(_UNSTRAND, (asset_id,))
        return location_from_row(rows[0])
