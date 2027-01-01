# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.content import stored_twice
from sift.kernel.content.identity import LocationStatus, VerdictProduct
from sift.kernel.content.perceptual import FINGERPRINT_VERSION
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.sql_splice import splice
from sift.kernel.threads import in_turn


@dataclass(frozen=True, slots=True)
class Fingerprint:
    asset_id: str
    identity: str
    media_type: str
    phash: str | None
    videohash: str | None
    video_phash: str | None = None
    duration_ms: int | None = None
    fingerprint_version: int | None = None
    oshash: str | None = None
    size_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class Copy:
    location_id: str
    root_id: str
    rel_path: str
    filename: str
    size_bytes: int | None
    status: LocationStatus
    archive_rel_path: str | None = None


@dataclass(frozen=True, slots=True)
class Measure:
    asset_id: str
    size_bytes: int | None
    width: int | None
    height: int | None
    added_at: int


@dataclass(frozen=True, slots=True)
class Place:
    asset_id: str
    root_id: str
    rel_path: str
    archive_rel_path: str | None = None
    copies: int = 1


@dataclass(frozen=True, slots=True)
class Redundancy:
    asset_id: str
    identity: str
    media_type: str
    copies: tuple[Copy, ...]

    @property
    def reclaimable_bytes(self) -> int:
        sizes = sorted((copy.size_bytes or 0) for copy in self.copies)
        return sum(sizes[:-1])


_FINGERPRINTS = """
SELECT id, identity, media_type, phash, videohash, video_phash, duration_ms,
       fingerprint_version, oshash, size_bytes
  FROM assets
 WHERE phash IS NOT NULL OR video_phash IS NOT NULL
 ORDER BY id
"""

FINGERPRINTS_WITHIN = _FINGERPRINTS.replace(
    " WHERE phash IS NOT NULL OR video_phash IS NOT NULL\n",
    " WHERE (phash IS NOT NULL OR video_phash IS NOT NULL)\n   AND id IN ({{FILES}})\n",
)

_AWAITING = """ FROM assets a
 WHERE a.id IN (SELECT id FROM assets INDEXED BY ix_assets_video_unhashed
                 WHERE media_type = 'video' AND oshash IS NULL
                UNION
                SELECT id FROM assets INDEXED BY ix_assets_print_version
                 WHERE fingerprint_version < ? AND media_type = 'video')
   AND NOT EXISTS (SELECT 1 FROM file_verdicts v
                    WHERE v.asset_id = a.id AND v.product = ? AND v.transient = 0)
"""
_AWAITING_FINGERPRINT = "\nSELECT COUNT(*) AS total" + _AWAITING
_AWAITING_ONE = "SELECT a.id AS id" + _AWAITING + " LIMIT 1"

_CANNOT_FINGERPRINT = """
SELECT COUNT(*) AS total FROM file_verdicts
 WHERE product = ? AND transient = 0
"""

_REDUNDANCIES_PAGE = splice(
    """
SELECT a.id           AS asset_id,
       a.identity     AS identity,
       a.media_type   AS media_type,
       l.id           AS location_id,
       l.root_id      AS root_id,
       l.rel_path     AS rel_path,
       l.filename     AS filename,
       l.size_bytes   AS size_bytes,
       l.status       AS status,
       l.archive_rel_path AS archive_rel_path
  FROM assets a
  JOIN asset_locations l ON l.asset_id = a.id AND l.status = 'present'
 WHERE a.id IN ({{PAGE}})
 ORDER BY a.id, l.rel_path
""",
    PAGE=stored_twice.PAGE,
)

_REDUNDANCY_FOR = """
SELECT a.id           AS asset_id,
       a.identity     AS identity,
       a.media_type   AS media_type,
       l.id           AS location_id,
       l.root_id      AS root_id,
       l.rel_path     AS rel_path,
       l.filename     AS filename,
       l.size_bytes   AS size_bytes,
       l.status       AS status,
       l.archive_rel_path AS archive_rel_path
  FROM assets a
  JOIN asset_locations l ON l.asset_id = a.id AND l.status = 'present'
 WHERE a.id = :asset_id
 ORDER BY l.rel_path
"""

_REDUNDANCY_POSITION = stored_twice.POSITION

_REDUNDANT_TOTALS = stored_twice.TOTALS


_PLACES_OF = """
SELECT asset_id, root_id, rel_path, archive_rel_path
  FROM asset_locations
 WHERE status = 'present'
   AND asset_id IN (?*)
 ORDER BY asset_id, first_seen_at, id
"""


_HELD_BY_IDENTITY = """
SELECT id, identity
  FROM assets
 WHERE identity IN (?*)
"""


_MEASURES_OF = """
SELECT id, size_bytes, width, height, added_at
  FROM assets
 WHERE id IN (SELECT value FROM json_each(?))
"""


@dataclass(frozen=True, slots=True)
class RedundantTotals:
    assets: int
    reclaimable_bytes: int


def _fingerprints_of(rows: Sequence[Row]) -> list[Fingerprint]:
    return [
        Fingerprint(
            asset_id=row["id"],
            identity=row["identity"],
            media_type=row["media_type"],
            phash=row["phash"],
            videohash=row["videohash"],
            video_phash=row["video_phash"],
            duration_ms=row["duration_ms"],
            fingerprint_version=row["fingerprint_version"],
            oshash=row["oshash"],
            size_bytes=row["size_bytes"],
        )
        for row in rows
    ]


class DuplicateReads:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def fingerprints(
        self, *, within: tuple[str, Mapping[str, object]] | None = None
    ) -> list[Fingerprint]:
        if within is None:
            rows = await self._db.sweep_all(_FINGERPRINTS, what="duplicate fingerprints")
        else:
            statement, binds = within
            rows = await self._db.fetch_all(statement, binds)
        return await in_turn(_fingerprints_of, rows)

    async def awaiting_fingerprint(self) -> int:
        (row,) = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql
            _AWAITING_FINGERPRINT,
            (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value),
        )
        return int(row["total"])

    async def awaiting_one(self) -> str | None:
        rows = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql
            _AWAITING_ONE,
            (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value),
        )
        return str(rows[0]["id"]) if rows else None

    async def cannot_fingerprint(self) -> int:
        (row,) = await self._db.fetch_all(_CANNOT_FINGERPRINT, (VerdictProduct.FINGERPRINTS.value,))
        return int(row["total"])

    async def redundancies_page(self, *, limit: int, offset: int) -> list[Redundancy]:
        return _fold(
            await self._db.fetch_all(_REDUNDANCIES_PAGE, {"limit": limit, "offset": offset})
        )

    async def redundancy_position(self, asset_id: str) -> int | None:
        row = await self._db.fetch_one(_REDUNDANCY_POSITION, {"asset_id": asset_id})
        return None if row is None else int(row["at"])

    async def redundancy_for(self, asset_id: str) -> Redundancy | None:
        found = _fold(await self._db.fetch_all(_REDUNDANCY_FOR, {"asset_id": asset_id}))
        if not found or len(found[0].copies) < 2:
            return None
        return found[0]

    async def redundant_totals(self) -> RedundantTotals:
        (row,) = await self._db.fetch_all(_REDUNDANT_TOTALS)
        return RedundantTotals(assets=int(row["assets"]), reclaimable_bytes=int(row["reclaimable"]))

    async def places_of(self, asset_ids: Sequence[str]) -> dict[str, Place]:
        found: dict[str, Place] = {}
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_PLACES_OF, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                asset_id = str(row["asset_id"])
                first = found.get(asset_id)
                found[asset_id] = (
                    replace(first, copies=first.copies + 1)
                    if first is not None
                    else Place(
                        asset_id=asset_id,
                        root_id=str(row["root_id"]),
                        rel_path=str(row["rel_path"]),
                        archive_rel_path=row["archive_rel_path"],
                    )
                )
        return found

    async def measures_of(self, asset_ids: Sequence[str]) -> dict[str, Measure]:
        if not asset_ids:
            return {}
        rows = await self._db.sweep_all(
            _MEASURES_OF,
            (json.dumps(list(dict.fromkeys(asset_ids))),),
            what="what the keeper rules compare",
        )
        return {
            str(row["id"]): Measure(
                asset_id=str(row["id"]),
                size_bytes=row["size_bytes"],
                width=row["width"],
                height=row["height"],
                added_at=int(row["added_at"]),
            )
            for row in rows
        }

    async def held_by_identity(self, identities: Sequence[str]) -> dict[str, str]:
        found: dict[str, str] = {}
        wanted = list(dict.fromkeys(identities))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_HELD_BY_IDENTITY, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                found[str(row["identity"])] = str(row["id"])
        return found


def _fold(rows: list[Row]) -> list[Redundancy]:
    found: list[Redundancy] = []
    current: str | None = None
    copies: list[Copy] = []
    identity = ""
    media_type = ""

    def flush() -> None:
        if current is not None:
            found.append(
                Redundancy(
                    asset_id=current,
                    identity=identity,
                    media_type=media_type,
                    copies=tuple(copies),
                )
            )

    for row in rows:
        if row["asset_id"] != current:
            flush()
            current = row["asset_id"]
            identity = row["identity"]
            media_type = row["media_type"]
            copies = []
        copies.append(_copy_from_row(row))
    flush()

    return found


def _copy_from_row(row: Row) -> Copy:
    return Copy(
        location_id=row["location_id"],
        root_id=row["root_id"],
        rel_path=row["rel_path"],
        filename=row["filename"],
        size_bytes=row["size_bytes"],
        status=LocationStatus(row["status"]),
        archive_rel_path=row["archive_rel_path"],
    )
