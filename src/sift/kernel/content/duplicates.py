# SPDX-License-Identifier: AGPL-3.0-or-later
"""The questions duplicate-finding asks of the content tables, which carry the permission rules.

Unscoped: reached only from an admin surface or a system job, the same as the deleter."""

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
    """What one asset offers a near-duplicate comparison; `identity` proves a pair is not exact."""

    asset_id: str
    identity: str
    media_type: str
    phash: str | None
    videohash: str | None
    video_phash: str | None = None
    duration_ms: int | None = None
    """Carried because length is a second opinion, and a cheap one.

    Two unrelated videos that collide on a fingerprint almost never also agree on how long they
    are, so the comparison uses this to throw out a coincidence that no threshold could tell from
    a real match. None means nobody knows, and an unknown length is not evidence either way."""
    fingerprint_version: int | None = None
    """Which generation of the hashes above this row carries. Two rows compare only when they
    agree here: a fingerprint from another generation does not mean the same thing, and a swap
    between two installs is the reader that meets two generations most."""
    oshash: str | None = None
    """The Stash-compatible exact key, carried so a reader holding another install's facts can
    confirm an exact match; it never decides a near one."""
    size_bytes: int | None = None
    """The size, the other half of the exact key."""


@dataclass(frozen=True, slots=True)
class Copy:
    """One of the places a redundant asset sits."""

    location_id: str
    root_id: str
    rel_path: str
    filename: str
    size_bytes: int | None
    status: LocationStatus
    #: The archive this copy is a member of, if it is one.
    archive_rel_path: str | None = None


@dataclass(frozen=True, slots=True)
class Measure:
    """The five numbers a keeper rule may compare, facts about the file and nothing else."""

    asset_id: str
    size_bytes: int | None
    width: int | None
    height: int | None
    #: When this library first saw the file, never a release date, which copies share.
    added_at: int


@dataclass(frozen=True, slots=True)
class Place:
    """Where one asset's bytes sit, by library folder id, since its name is scoped to a viewer."""

    asset_id: str
    root_id: str
    rel_path: str
    archive_rel_path: str | None = None
    #: How many copies of it are there, this one included.
    copies: int = 1


@dataclass(frozen=True, slots=True)
class Redundancy:
    """An asset whose bytes sit in two or more present places at the same time."""

    asset_id: str
    identity: str
    media_type: str
    copies: tuple[Copy, ...]

    @property
    def reclaimable_bytes(self) -> int:
        """What removing the extras frees: every copy but the largest; unknown sizes count zero."""
        sizes = sorted((copy.size_bytes or 0) for copy in self.copies)
        return sum(sizes[:-1])


# Every asset with a fingerprint, ordered by id so a scan is deterministic; a video with only
# an old `phash` is dropped by the matcher, so the screen can count it.
_FINGERPRINTS = """
SELECT id, identity, media_type, phash, videohash, video_phash, duration_ms,
       fingerprint_version, oshash, size_bytes
  FROM assets
 WHERE phash IS NOT NULL OR video_phash IS NOT NULL
 ORDER BY id
"""

#: The same read within a set of files composed into `{{FILES}}` at import.
FINGERPRINTS_WITHIN = _FINGERPRINTS.replace(
    " WHERE phash IS NOT NULL OR video_phash IS NOT NULL\n",
    " WHERE (phash IS NOT NULL OR video_phash IS NOT NULL)\n   AND id IN ({{FILES}})\n",
)

# Videos the fingerprint pass has not reached, by the pass's own WHERE so the counts agree;
# a standing verdict leaves it, and an older algorithm's fingerprint is still waiting. Each arm
# walks the index of the files waiting, never every video: the planner left alone takes the media
# index, which holds them all.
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
#: One of them: the screen names the video where exactly one waits.
_AWAITING_ONE = "SELECT a.id AS id" + _AWAITING + " LIMIT 1"

# Files the decoder refused, of every kind; a transient verdict clears at the next scan.
_CANNOT_FINGERPRINT = """
SELECT COUNT(*) AS total FROM file_verdicts
 WHERE product = ? AND transient = 0
"""

# One page of assets stored in more than one place; paged on the kept list's ids inside the
# subquery so a page never ends halfway through an asset's copies.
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

# One asset's copies, checked before releasing one.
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

# A redundant asset's place on the list from zero, counted only up to it; no row if absent.
_REDUNDANCY_POSITION = stored_twice.POSITION

# How many, and the extras' total, kept with the list.
_REDUNDANT_TOTALS = stored_twice.TOTALS


# Where each file is, present copies only, the first per asset as its record page shows.
_PLACES_OF = """
SELECT asset_id, root_id, rel_path, archive_rel_path
  FROM asset_locations
 WHERE status = 'present'
   AND asset_id IN (?*)
 ORDER BY asset_id, first_seen_at, id
"""


# By the unique identity in chunks: which of these exact files are here, whatever their fingerprint.
_HELD_BY_IDENTITY = """
SELECT id, identity
  FROM assets
 WHERE identity IN (?*)
"""


# By primary key, so only the queued files are read, never the library; the ids arrive as one
# JSON list, so tens of thousands of files are one read rather than one per page.
_MEASURES_OF = """
SELECT id, size_bytes, width, height, added_at
  FROM assets
 WHERE id IN (SELECT value FROM json_each(?))
"""


@dataclass(frozen=True, slots=True)
class RedundantTotals:
    """How much is stored twice across the library; a population, so not scoped to a viewer."""

    assets: int
    reclaimable_bytes: int


def _fingerprints_of(rows: Sequence[Row]) -> list[Fingerprint]:
    """The rows of `_FINGERPRINTS` as fingerprints, in the order they were read."""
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
    """The content-table reads duplicate-finding is allowed. One per database."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def fingerprints(
        self, *, within: tuple[str, Mapping[str, object]] | None = None
    ) -> list[Fingerprint]:
        """Every fingerprinted asset, or those `within` a composed statement, read in one go."""
        # Whole-library: the matcher's block index is built from every fingerprint.
        if within is None:
            rows = await self._db.sweep_all(_FINGERPRINTS, what="duplicate fingerprints")
        else:
            # The set's size, not the library's: a viewer's own files.
            statement, binds = within
            rows = await self._db.fetch_all(statement, binds)
        # On a thread: one object per fingerprinted file, a whole library's worth.
        return await in_turn(_fingerprints_of, rows)

    async def awaiting_fingerprint(self) -> int:
        """How many videos nothing has fingerprinted yet, so an empty queue can be read."""
        # Unpacked: a bare aggregate always answers with exactly one row.
        (row,) = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql (module constants; every value is bound)
            _AWAITING_FINGERPRINT,
            (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value),
        )
        return int(row["total"])

    async def awaiting_one(self) -> str | None:
        """One video nothing has fingerprinted yet, or None where every video has been."""
        rows = await self._db.fetch_all(
            # nosemgrep: sift-no-string-built-sql (module constants; every value is bound)
            _AWAITING_ONE,
            (FINGERPRINT_VERSION, VerdictProduct.FINGERPRINTS.value),
        )
        return str(rows[0]["id"]) if rows else None

    async def cannot_fingerprint(self) -> int:
        """How many files can never be compared, because the decoder refused their frames."""
        (row,) = await self._db.fetch_all(_CANNOT_FINGERPRINT, (VerdictProduct.FINGERPRINTS.value,))
        return int(row["total"])

    async def redundancies_page(self, *, limit: int, offset: int) -> list[Redundancy]:
        """One page of them, whole assets at a time. See `_REDUNDANCIES_PAGE`."""
        return _fold(
            await self._db.fetch_all(_REDUNDANCIES_PAGE, {"limit": limit, "offset": offset})
        )

    async def redundancy_position(self, asset_id: str) -> int | None:
        """Where one asset sits on the list `redundancies_page` pages, or None when not on it."""
        row = await self._db.fetch_one(_REDUNDANCY_POSITION, {"asset_id": asset_id})
        return None if row is None else int(row["at"])

    async def redundancy_for(self, asset_id: str) -> Redundancy | None:
        """One asset's copies, or None under two: losing the last copy would end the asset."""
        found = _fold(await self._db.fetch_all(_REDUNDANCY_FOR, {"asset_id": asset_id}))
        if not found or len(found[0].copies) < 2:
            return None
        return found[0]

    async def redundant_totals(self) -> RedundantTotals:
        """How many assets are stored more than once, and what the extra copies add up to."""
        # Unpacked: the kept totals are always one row.
        (row,) = await self._db.fetch_all(_REDUNDANT_TOTALS)
        return RedundantTotals(assets=int(row["assets"]), reclaimable_bytes=int(row["reclaimable"]))

    async def places_of(self, asset_ids: Sequence[str]) -> dict[str, Place]:
        """Where each file currently sits, the first present copy winning; chunked by page."""
        found: dict[str, Place] = {}
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_PLACES_OF, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                # The first row per asset wins, as the ORDER BY decides; the rest are counted.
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
        """What a keeper rule compares about each file, keyed by file; absent means it has gone.

        Asked of every file in a pair when the queue is grouped again, so through the sweep lane."""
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
        """The file here with each of these identities, keyed by identity; absent means none."""
        found: dict[str, str] = {}
        wanted = list(dict.fromkeys(identities))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_HELD_BY_IDENTITY, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                found[str(row["identity"])] = str(row["id"])
        return found


def _fold(rows: list[Row]) -> list[Redundancy]:
    """Flat location rows back into one entry per asset, in one pass over id order."""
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
