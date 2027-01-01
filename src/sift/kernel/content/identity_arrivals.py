# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from functools import partial

from sift.kernel import lanes
from sift.kernel.changes import announce_arrival
from sift.kernel.content.hashing import hash_file, identity_file
from sift.kernel.content.identity_models import (
    Asset,
    Ingested,
    Location,
    VerdictProduct,
    asset_from_row,
)
from sift.kernel.content.identity_paths import check_rel_path
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.db import Connection, IntegrityError
from sift.kernel.db_judged import in_one_trip
from sift.kernel.ingress import IngressResult, MediaType
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.text import clean_stored_text

log = get_logger(__name__)


_LEGACY_IDENTITIES_REMAIN = """
SELECT 1 FROM assets a
 WHERE a.identity_version = 0
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
 LIMIT 1
"""

_LEGACY_OF_SIZE = """
SELECT 1 FROM assets a
 WHERE a.identity_version = 0
   AND (a.size_bytes = ? OR a.size_bytes IS NULL)
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
 LIMIT 1
"""

_LEGACY_BY_WHOLE_DIGEST = "SELECT * FROM assets WHERE identity = ? AND identity_version = 0"

_ADOPT_IDENTITY = """
UPDATE assets
   SET whole_digest = identity, identity = ?, identity_version = 1
 WHERE id = ? AND identity_version = 0
RETURNING *
"""

_LEGACY_IDENTITY_PAGE = """
SELECT a.id FROM assets a
 WHERE a.identity_version = 0
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = :product AND v.transient = 0)
   AND (:after IS NULL
        OR (a.added_at, a.id) > (SELECT p.added_at, p.id FROM assets p WHERE p.id = :after))
 ORDER BY a.added_at, a.id
 LIMIT :limit
"""

_COUNT_LEGACY_IDENTITIES = """
SELECT COUNT(*) AS total FROM assets a
 WHERE a.identity_version = 0
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
"""

_ASSET_BY_ID = "SELECT * FROM assets WHERE id = ?"

_EXISTING_IDS = "SELECT id FROM assets WHERE id IN (SELECT value FROM json_each(?))"

_UNREAD_AMONG = (
    "SELECT id FROM assets WHERE id IN (SELECT value FROM json_each(?)) AND probed_at IS NULL"
)

_ASSET_BY_IDENTITY = "SELECT * FROM assets WHERE identity = ?"


class Arrivals(StoreCore):
    async def ingest(
        self,
        checked: IngressResult,
        *,
        root_id: str,
        rel_path: str,
        folder_id: str | None = None,
        archive_rel_path: str | None = None,
        member_path: str | None = None,
        mtime: int | None = None,
        turn_apart: bool | None = None,
    ) -> Ingested:
        rel_path = check_rel_path(rel_path)
        digest = await identity_file(checked)
        whole = await hash_file(checked) if await self._legacy_could_be(checked.size) else None
        stat = await lanes.ask(checked.path, partial(os.stat, system_path(checked.path)))
        now = self._now()
        stamped = int(stat.st_mtime) if mtime is None else mtime

        async with self._db.write() as connection:
            adopted = None
            if whole is not None:
                adopted = await self._adopt_legacy(connection, whole=whole, digest=digest)
            if adopted is not None:
                asset, is_new = adopted, False
            else:
                asset, is_new = await self._upsert_asset(
                    connection,
                    digest=digest,
                    media=checked.media,
                    size_bytes=checked.size,
                    original_filename=clean_stored_text(checked.path.name),
                    now=now,
                    turn_apart=turn_apart,
                )
            location = await in_one_trip(
                connection,
                partial(
                    self._add_location,
                    asset_id=asset.id,
                    root_id=root_id,
                    folder_id=folder_id,
                    rel_path=rel_path,
                    size_bytes=checked.size,
                    mtime=stamped,
                    now=now,
                    archive_rel_path=archive_rel_path,
                    member_path=member_path,
                ),
            )
            announce_arrival()

        log.info(
            "content.ingested",
            asset_id=asset.id,
            location_id=location.id,
            new_asset=is_new,
            origin=str(checked.origin),
            file_type=checked.media.name,
            file_size=checked.size,
        )
        return Ingested(asset=asset, location=location, asset_is_new=is_new)

    async def upsert_asset(
        self,
        *,
        digest: str,
        media: MediaType,
        size_bytes: int,
        original_filename: str | None = None,
    ) -> tuple[Asset, bool]:
        async with self._db.write() as connection:
            return await self._upsert_asset(
                connection,
                digest=digest,
                media=media,
                size_bytes=size_bytes,
                original_filename=original_filename,
                now=self._now(),
            )

    async def add_location(
        self,
        *,
        asset_id: str,
        root_id: str,
        rel_path: str,
        folder_id: str | None = None,
        size_bytes: int | None = None,
        mtime: int | None = None,
    ) -> Location:
        async with self._db.write() as connection:
            return await in_one_trip(
                connection,
                partial(
                    self._add_location,
                    asset_id=asset_id,
                    root_id=root_id,
                    folder_id=folder_id,
                    rel_path=check_rel_path(rel_path),
                    size_bytes=size_bytes,
                    mtime=mtime,
                    now=self._now(),
                ),
            )

    async def get(self, asset_id: str) -> Asset | None:
        row = await self._db.fetch_one(_ASSET_BY_ID, (asset_id,))
        return None if row is None else asset_from_row(row)

    async def legacy_identities_remain(self) -> bool:
        if self._legacy_remaining is None:
            row = await self._db.fetch_one(
                _LEGACY_IDENTITIES_REMAIN, (VerdictProduct.IDENTITY.value,)
            )
            self._legacy_remaining = row is not None
        return self._legacy_remaining

    async def _legacy_could_be(self, size_bytes: int) -> bool:
        if not await self.legacy_identities_remain():
            return False
        row = await self._db.fetch_one(_LEGACY_OF_SIZE, (size_bytes, VerdictProduct.IDENTITY.value))
        return row is not None

    async def legacy_identity_count(self) -> int:
        (row,) = await self._db.fetch_all(
            _COUNT_LEGACY_IDENTITIES, (VerdictProduct.IDENTITY.value,)
        )
        return int(row["total"])

    async def legacy_identity_page(self, limit: int, *, after: str | None = None) -> list[str]:
        rows = await self._db.fetch_all(
            _LEGACY_IDENTITY_PAGE,
            {"product": VerdictProduct.IDENTITY.value, "after": after, "limit": limit},
        )
        return [row["id"] for row in rows]

    async def adopt_identity(self, asset_id: str, digest: str) -> bool:
        try:
            async with self._db.write() as connection:
                rows = list(await connection.execute_fetchall(_ADOPT_IDENTITY, (digest, asset_id)))
        except IntegrityError:
            log.warning("content.identity_collision", asset_id=asset_id)
            return False
        self._legacy_remaining = None
        return bool(rows)

    async def _adopt_legacy(
        self, connection: Connection, *, whole: str, digest: str
    ) -> Asset | None:
        found = list(await connection.execute_fetchall(_LEGACY_BY_WHOLE_DIGEST, (whole,)))
        if not found:
            return None
        try:
            rows = list(
                await connection.execute_fetchall(_ADOPT_IDENTITY, (digest, found[0]["id"]))
            )
        except IntegrityError:
            log.warning("content.identity_collision", asset_id=found[0]["id"])
            return None
        self._legacy_remaining = None
        return asset_from_row(rows[0]) if rows else None

    async def resolve_by_identity(self, digest: str) -> Asset | None:
        row = await self._db.fetch_one(_ASSET_BY_IDENTITY, (digest,))
        return None if row is None else asset_from_row(row)

    async def existing_ids(self, asset_ids: Sequence[str]) -> set[str]:
        if not asset_ids:
            return set()
        rows = await self._db.fetch_all(_EXISTING_IDS, (json.dumps(list(asset_ids)),))
        return {str(row["id"]) for row in rows}

    async def unread_among(self, asset_ids: Sequence[str]) -> set[str]:
        rows = await self._db.fetch_all(_UNREAD_AMONG, (json.dumps(list(asset_ids)),))
        return {str(row["id"]) for row in rows}
