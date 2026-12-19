# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where each asset sits: its locations, the archives that carry them, and whether each copy is there."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from sift.kernel import lanes
from sift.kernel.archives import PART_SUFFIX, extract_member
from sift.kernel.changes import announce_arrival
from sift.kernel.content.identity_models import Carrier, Location, location_from_row
from sift.kernel.content.identity_paths import _confine_to_root, check_rel_path
from sift.kernel.content.identity_store import StoreCore
from sift.kernel.content.placeless import STRANDED
from sift.kernel.content.transfers import folder_moving, moving_at
from sift.kernel.db import Connection, in_clause
from sift.kernel.forgetting import forget_everywhere
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.threads import on_serving_thread

log = get_logger(__name__)

# The asset is untouched: what was recorded about it stays, and the digest reconnects it.
_MARK_MISSING = """
UPDATE asset_locations
   SET status = 'missing'
 WHERE id = ? AND status = 'present'
RETURNING *
"""

# `_MARK_MISSING` for a page of locations: one write, however many a sweep found gone.
_MARK_MANY_MISSING = """
UPDATE asset_locations
   SET status = 'missing'
 WHERE id IN (?*) AND status = 'present'
RETURNING *
"""

# The same bytes back at a missing path (a drive plugged in again): only status and time change.
_MARK_PRESENT = """
UPDATE asset_locations
   SET status = 'present', last_seen_at = ?
 WHERE id = ? AND status = 'missing'
RETURNING *
"""

# The same bytes, a new address, keeping the location id everything holds on to. Present again,
# as a rename can be what explains a location a scan marked missing.
_RELOCATE_LOCATION = """
UPDATE asset_locations
   SET root_id      = ?,
       folder_id    = ?,
       rel_path     = ?,
       filename     = ?,
       status       = 'present',
       last_seen_at = ?
 WHERE id = ?
RETURNING *
"""

# Every picture indexed from one archive, given the archive's new place: what sits under the
# archive's path keeps its name below it. One statement, so no reader sees half of them moved.
_RELOCATE_ARCHIVE = """
UPDATE asset_locations
   SET root_id          = ?,
       folder_id        = ?,
       rel_path         = ? || substr(rel_path, ?),
       archive_rel_path = ?,
       last_seen_at     = ?
 WHERE root_id = ? AND rel_path > ? AND rel_path < ? AND archive_rel_path = ?
RETURNING *
"""

_ARCHIVE_MEMBERS = """
SELECT * FROM asset_locations
 WHERE root_id = ? AND rel_path > ? AND rel_path < ? AND archive_rel_path = ?
 ORDER BY first_seen_at, id
"""

_LOCATIONS_UNDER = """
SELECT * FROM asset_locations
 WHERE root_id = ? AND rel_path > ? AND rel_path < ?
 ORDER BY first_seen_at, id
"""

_DELETE_LOCATION = "DELETE FROM asset_locations WHERE id = ? RETURNING id"


def _under(archive_rel_path: str) -> tuple[str, str]:
    """The bounds of every path under an archive's, for a seek on the path index: "0" is the
    character after "/"."""
    return archive_rel_path + "/", archive_rel_path + "0"


#: Which of these assets still have work queued or running: their local copies are kept for it.
_WORK_OWED = """
SELECT DISTINCT json_extract(payload, '$.asset_id') AS asset_id
  FROM jobs
 WHERE state IN ('queued', 'running', 'blocked', 'paused')
   AND json_extract(payload, '$.asset_id') IN (SELECT value FROM json_each(?))
"""

#: How long a copy handed to a reader is never dropped, in seconds: longer than any one job reads a
#: file it resolved, so a copy cannot go between the resolve and the read.
HANDED_OUT_SECONDS = 900.0

#: How long one answer to "which copies have work owed" stands, in seconds: the question reads the
#: queue, and a cache at its cap is asked it on every pull.
OWED_ANSWER_SECONDS = 30.0

#: How far over its budget a cache may grow to keep copies whose work is still owed, as a multiple
#: of the budget, and never past a quarter of the disk's free space.
OWED_CEILING_TIMES = 8
OWED_CEILING_FREE_SHARE = 4

#: A cache folder a walk left with nothing it may drop is walked at most this often, while what is
#: filed since stays under a budget more: at one library's ceiling every new picture walked 10,000
#: copies again, 7.8 s a walk, five times a minute.
KEEP_WALK_EVERY_SECONDS = 60.0

#: Where a walk over budget leaves a cache folder, in percent of its budget: dropped only to the
#: budget, the next copy filed walks the folder again.
LOW_WATER_PERCENT = 90

#: The most of the copies' budget one spooled file may take: the running tasks' files fit in it
#: together with the copies already kept.
SPOOL_SHARE_OF_BUDGET = 16

#: How long a cache whose last walk had to drop copies owed work files no new copy from a take-in,
#: in seconds. A take-in's copy is owed work at the end of every pass's queue: with the passes far
#: behind, it would be dropped before they reach it, or push out a copy they reach sooner.
FULL_OF_OWED_SECONDS = 60.0

#: Each local copy handed out, and when (`time.monotonic`): for the whole process, as every store
#: of it reads the same cache.
_HANDED_OUT: dict[Path, float] = {}

#: The files with a copy recorded and none of them on disk, by the library folder that held it.
_GONE_BY_ROOT = """
SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS files
  FROM asset_locations l INDEXED BY ix_loc_missing
 WHERE l.status = 'missing'
   AND NOT EXISTS (SELECT 1 FROM asset_locations p
                    WHERE p.asset_id = l.asset_id AND p.status = 'present')
 GROUP BY l.root_id
"""

_GONE_IN_ALL = """
SELECT COUNT(DISTINCT l.asset_id) AS files
  FROM asset_locations l INDEXED BY ix_loc_missing
 WHERE l.status = 'missing'
   AND NOT EXISTS (SELECT 1 FROM asset_locations p
                    WHERE p.asset_id = l.asset_id AND p.status = 'present')
"""

_GONE_PAGE = """
SELECT DISTINCT l.asset_id
  FROM asset_locations l INDEXED BY ix_loc_missing
 WHERE l.status = 'missing' AND l.asset_id > ?
   AND NOT EXISTS (SELECT 1 FROM asset_locations p
                    WHERE p.asset_id = l.asset_id AND p.status = 'present')
 ORDER BY l.asset_id
 LIMIT ?
"""

_DELETE_LOCATIONS = "DELETE FROM asset_locations WHERE id IN (?*) RETURNING asset_id"

_LOCATIONS_OF_ASSETS = (
    "SELECT * FROM asset_locations WHERE asset_id IN (?*) ORDER BY asset_id, first_seen_at, id"
)

_EVERY_LOCATION = "SELECT * FROM asset_locations ORDER BY asset_id, first_seen_at, id"

#: Which files carry any of another library's identities (OSHash, video fingerprint, or a place:
#: folder, path, last part), each list one JSON array. A place probes the folded-name index.
_CARRIERS = """
SELECT 'oshash' AS kind, lower(a.oshash) AS key, NULL AS root_id, NULL AS rel_path,
       a.id AS asset_id
  FROM assets a
 WHERE lower(a.oshash) IN (SELECT value FROM json_each(?))
UNION ALL
SELECT 'phash', lower(a.video_phash), NULL, NULL, a.id
  FROM assets a
 WHERE lower(a.video_phash) IN (SELECT value FROM json_each(?))
UNION ALL
SELECT 'place', NULL, l.root_id, l.rel_path, l.asset_id
  FROM json_each(?) AS w
 CROSS JOIN asset_locations AS l
 WHERE lower(l.filename) = lower(json_extract(w.value, '$[2]'))
   AND l.root_id = json_extract(w.value, '$[0]')
   AND lower(l.rel_path) = lower(json_extract(w.value, '$[1]'))
"""

_COUNT_LOCATIONS = "SELECT COUNT(*) AS remaining FROM asset_locations WHERE asset_id = ?"

_LOCATIONS_OF_ASSET = "SELECT * FROM asset_locations WHERE asset_id = ? ORDER BY first_seen_at, id"

_LOCATION_AT = "SELECT * FROM asset_locations WHERE root_id = ? AND rel_path = ?"

#: What a scan needs of every file one folder row holds, to leave an unchanged one alone.
_KNOWN_IN_FOLDER = """
SELECT l.rel_path, l.size_bytes, l.mtime, l.status, a.probed_at IS NOT NULL AS probed,
       EXISTS (SELECT 1 FROM file_verdicts v WHERE v.asset_id = l.asset_id AND v.transient = 1)
         AS transient
  FROM folders f
  JOIN asset_locations l ON l.folder_id = f.id
  JOIN assets a ON a.id = l.asset_id
 WHERE f.root_id = ? AND f.rel_path = ?
"""

#: The same for every picture recorded inside one archive, in the order they were first recorded:
#: a seek on the path index, since every one sits under the archive's own path.
_KNOWN_IN_ARCHIVE = """
SELECT l.rel_path, l.asset_id, l.mtime, l.status, a.probed_at IS NOT NULL AS probed,
       EXISTS (SELECT 1 FROM file_verdicts v WHERE v.asset_id = l.asset_id AND v.transient = 1)
         AS transient
  FROM asset_locations l
  JOIN assets a ON a.id = l.asset_id
 WHERE l.root_id = :root AND l.rel_path > :under AND l.rel_path < :past
   AND l.archive_rel_path = :archive
 ORDER BY l.rowid
"""

_LOCATION_BY_ID = "SELECT * FROM asset_locations WHERE id = ?"

_ROOT_PATH = "SELECT abs_path FROM library_roots WHERE id = ?"


class KnownPlace(NamedTuple):
    """One file as its location row records it, for a scan deciding without a read per file."""

    size_bytes: int | None
    mtime: int | None
    status: str
    probed: bool
    transient: bool


class ArchivePlace(NamedTuple):
    """One picture recorded inside an archive, for a scan deciding whether to open it again."""

    rel_path: str
    asset_id: str
    mtime: int | None
    status: str
    probed: bool
    transient: bool


class Places(StoreCore):
    """Where each asset sits and whether its copies are there."""

    async def relocate(
        self,
        location_id: str,
        *,
        root_id: str,
        rel_path: str,
        folder_id: str | None = None,
        then: tuple[str, tuple[Any, ...]] | None = None,
    ) -> Location | None:
        """Point a location at a new path, keeping its id, or None for no such row. The index half
        of a move; the disk half is one feature's, called beside this. `then` is committed in the
        same write, where the row was found."""
        rel_path = check_rel_path(rel_path)
        rows = await self._write_moving_files(
            _RELOCATE_LOCATION,
            (
                root_id,
                folder_id,
                rel_path,
                rel_path.rsplit("/", 1)[-1],
                self._now(),
                location_id,
            ),
            then=then,
        )
        if not rows:
            return None
        log.info("content.location_relocated", location_id=location_id)
        return location_from_row(rows[0])

    async def relocate_archive(
        self,
        root_id: str,
        archive_rel_path: str,
        *,
        to_root_id: str,
        to_rel_path: str,
        folder_id: str | None,
        then: tuple[str, tuple[Any, ...]] | None = None,
    ) -> int:
        """Point every picture indexed from one archive at the archive's new place, keeping their
        ids, in one write with `then`; how many moved, `then` run only where any did."""
        to_rel_path = check_rel_path(to_rel_path)
        rows = await self._write_moving_files(
            _RELOCATE_ARCHIVE,
            (
                to_root_id,
                folder_id,
                to_rel_path,
                len(archive_rel_path) + 1,
                to_rel_path,
                self._now(),
                root_id,
                *_under(archive_rel_path),
                archive_rel_path,
            ),
            then=then,
        )
        if rows:
            log.info("content.archive_relocated", pictures=len(rows))
        return len(rows)

    async def archive_members(self, root_id: str, archive_rel_path: str) -> list[Location]:
        """Every picture indexed from the archive at this path, whatever its state."""
        rows = await self._db.fetch_all(
            _ARCHIVE_MEMBERS, (root_id, *_under(archive_rel_path), archive_rel_path)
        )
        return [location_from_row(row) for row in rows]

    async def remove_location(self, location_id: str) -> bool:
        """Forget one place an asset sits, touching no file and never the asset
        (`remove_asset_if_unplaced`). False for no such location: a race, not an error."""
        rows = await self._write_moving_files(_DELETE_LOCATION, (location_id,))
        if not rows:
            return False
        log.info("content.location_removed", location_id=location_id)
        return True

    async def remove_asset_if_unplaced(self, asset_id: str) -> bool:
        """Remove the asset row once nothing places it, and whether it went: losing the LAST copy
        ends an asset, and this is the only place that is decided."""
        row = await self._db.fetch_one(_COUNT_LOCATIONS, (asset_id,))
        if row is None or row["remaining"] != 0:
            return False
        # The answer comes from the delete: a COUNT over a missing asset is zero too. No picture
        # address counter is raised, or every OTHER picture's address would change.
        async with self._db.write() as connection:
            ended = await self._end_unplaced(connection, [asset_id])
            if not ended:
                return False
            await announce_arrival(connection)

        # The stores SQLite cannot cascade, cleared OUTSIDE the write: they open their own, and the
        # guard refuses one inside another. See `kernel/forgetting.py`.
        cleared = await forget_everywhere(self._db, (asset_id,))

        log.info("content.asset_removed", asset_id=asset_id, cleared=cleared)
        return True

    async def forget_locations(
        self,
        location_ids: Sequence[str],
        *,
        recorded: Callable[[Connection, list[str]], Awaitable[None]] | None = None,
    ) -> list[str]:
        """Drop these copies and end every file left with none, in one transaction and one
        announcement; returns the files that ended. `recorded` writes what the caller keeps of
        the files that ended in the same transaction, so neither lands without the other."""
        wanted = list(dict.fromkeys(location_ids))
        if not wanted:
            return []
        ended: list[str] = []
        async with self._db.write() as connection:
            touched: list[str] = []
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, params = in_clause(_DELETE_LOCATIONS, wanted[start : start + MAX_PAGE_SIZE])
                rows = await connection.execute_fetchall(sql, params)
                touched.extend(str(row["asset_id"]) for row in rows)
            ended = await self._end_unplaced(connection, touched)
            if recorded is not None and ended:
                await recorded(connection, ended)
            if touched:
                await announce_arrival(connection)
        cleared = await forget_everywhere(self._db, ended)
        log.info(
            "content.locations_forgotten",
            locations=len(wanted),
            assets_ended=len(ended),
            cleared=cleared,
        )
        return ended

    async def locations_of(self, asset_ids: Sequence[str]) -> dict[str, list[Location]]:
        """Everywhere each of these files sits, in one read, keyed by file."""
        found: dict[str, list[Location]] = {}
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_LOCATIONS_OF_ASSETS, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                found.setdefault(str(row["asset_id"]), []).append(location_from_row(row))
        return found

    async def every_location(self) -> list[Location]:
        """Every place every file sits, for a whole-library matcher (else `locations_of`)."""
        rows = await self._db.sweep_all(_EVERY_LOCATION, what="every_location")
        return [location_from_row(row) for row in rows]

    async def carriers_of(
        self,
        *,
        oshashes: Sequence[str] = (),
        phashes: Sequence[str] = (),
        places: Sequence[tuple[str, str]] = (),
    ) -> list[Carrier]:
        """Which files carry any of these identities, once per identity carried; `places` are
        (library folder id, path under it). The narrow `every_fingerprint` and `every_location`."""
        if not (oshashes or phashes or places):
            return []
        wanted_places = [[root_id, rel, rel.rsplit("/", 1)[-1]] for root_id, rel in places]
        rows = await self._db.sweep_all(
            _CARRIERS,
            (
                json.dumps([one.lower() for one in oshashes]),
                json.dumps([one.lower() for one in phashes]),
                json.dumps(wanted_places),
            ),
            what="carriers_of",
        )
        return [
            Carrier(
                kind=str(row["kind"]),
                key=row["key"],
                root_id=row["root_id"],
                rel_path=row["rel_path"],
                asset_id=str(row["asset_id"]),
            )
            for row in rows
        ]

    async def mark_present(self, location_id: str) -> bool:
        """The bytes are back, unchanged, at a missing path, so not gated or read again; False
        when the row was not missing."""
        rows = await self._write_moving_files(_MARK_PRESENT, (self._now(), location_id))
        return bool(rows)

    async def mark_missing(self, location_id: str) -> bool:
        """The bytes are not at this path any more; the asset stays. False: nothing to lose."""
        rows = await self._write_moving_files(_MARK_MISSING, (location_id,))
        if not rows:
            return False

        location = location_from_row(rows[0])
        log.info(
            "content.location_missing",
            location_id=location.id,
            asset_id=location.asset_id,
            root_id=location.root_id,
        )
        return True

    async def mark_many_missing(self, location_ids: Sequence[str]) -> int:
        """`mark_missing` for many, one write a page rather than one a file: how many it marked."""
        wanted = list(dict.fromkeys(location_ids))
        marked = 0
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_MARK_MANY_MISSING, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._write_moving_files(sql, tuple(params)):
                location = location_from_row(row)
                log.info(
                    "content.location_missing",
                    location_id=location.id,
                    asset_id=location.asset_id,
                    root_id=location.root_id,
                )
                marked += 1
        return marked

    async def stranded_asset_ids(self, stranded_before: int) -> list[str]:
        """Assets with no location left, stranded at or before `stranded_before` (or at an unknown
        moment): a fresh strand is left alone while adding its folder back can still restore it."""
        rows = await self._db.fetch_all(STRANDED, (stranded_before,))
        return [str(row["id"]) for row in rows]

    async def gone_by_root(self) -> dict[str, int]:
        """How many files have every recorded copy gone, by library folder; one recorded in two
        folders counts in both."""
        rows = await self._db.sweep_all(_GONE_BY_ROOT, what="gone_by_root")
        return {str(row["root_id"]): int(row["files"]) for row in rows}

    async def gone_count(self) -> int:
        """How many files have every recorded copy gone, each counted once."""
        rows = await self._db.sweep_all(_GONE_IN_ALL, what="gone_count")
        return int(rows[0]["files"])

    async def gone_page(self, after: str, limit: int) -> list[str]:
        """The next files with every recorded copy gone, by id, after this one."""
        rows = await self._db.fetch_all(_GONE_PAGE, (after, limit))
        return [str(row["asset_id"]) for row in rows]

    async def locations(self, asset_id: str) -> list[Location]:
        """Everywhere this asset sits, missing too: a visibility check seeing fewer fails open."""
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        return [location_from_row(row) for row in rows]

    async def location(self, location_id: str) -> Location | None:
        """One place, by its id. None if there is no such row."""
        row = await self._db.fetch_one(_LOCATION_BY_ID, (location_id,))
        return None if row is None else location_from_row(row)

    async def location_at(self, root_id: str, rel_path: str) -> Location | None:
        row = await self._db.fetch_one(_LOCATION_AT, (root_id, rel_path))
        return None if row is None else location_from_row(row)

    async def moving_at(self, root_id: str, rel_path: str) -> bool:
        """Whether this path is one end of a move between disks in progress (`transfers`)."""
        return await moving_at(self._db, root_id, rel_path)

    async def folder_moving(self, root_id: str) -> bool:
        """Whether a folder is leaving this library folder, or this one is still arriving."""
        return await folder_moving(self._db, root_id)

    async def locations_under(self, root_id: str, rel_dir: str) -> list[Location]:
        """Every row under a folder of a library folder, whatever its state, oldest first."""
        low, high = _under(rel_dir)
        rows = await self._db.fetch_all(_LOCATIONS_UNDER, (root_id, low, high))
        return [location_from_row(row) for row in rows]

    async def known_in_folder(self, root_id: str, folder_rel_path: str) -> dict[str, KnownPlace]:
        """Every file the folder row at this path holds, by path, in one statement."""
        rows = await self._db.fetch_all(_KNOWN_IN_FOLDER, (root_id, folder_rel_path))
        return {
            str(row["rel_path"]): KnownPlace(
                row["size_bytes"],
                row["mtime"],
                str(row["status"]),
                bool(row["probed"]),
                bool(row["transient"]),
            )
            for row in rows
        }

    async def known_in_archive(self, root_id: str, archive_rel_path: str) -> list[ArchivePlace]:
        """Every picture recorded inside the archive at this path, in one statement."""
        rows = await self._db.fetch_all(
            _KNOWN_IN_ARCHIVE,
            {
                "root": root_id,
                "under": archive_rel_path + "/",
                # The character after "/": every path under the archive sorts before it.
                "past": archive_rel_path + "0",
                "archive": archive_rel_path,
            },
        )
        return [
            ArchivePlace(
                str(row["rel_path"]),
                str(row["asset_id"]),
                row["mtime"],
                str(row["status"]),
                bool(row["probed"]),
                bool(row["transient"]),
            )
            for row in rows
        ]

    async def path_of(self, location: Location) -> Path:
        """Where a location's bytes actually are: the ONLY way from an asset to a file, so the
        checks happen once. The path is validated AGAIN on the way out, as rows outlive their
        writers. A picture inside an archive comes out here and nowhere else (`_materialised`).
        """
        if location.inside_an_archive:
            return await self._materialised(location)
        return await self.container_path_of(location)

    async def container_path_of(self, location: Location) -> Path:
        """The file on disk that HOLDS this location's bytes (for an archive member, the ARCHIVE),
        producing nothing: "is it still on disk?" asked of `path_of` would find a cached copy."""
        row = await self._db.fetch_one(_ROOT_PATH, (location.root_id,))
        if row is None:
            raise LookupError(f"location {location.id} points at a root that no longer exists")

        root = Path(str(row["abs_path"]))
        candidate = root / check_rel_path(location.archive_rel_path or location.rel_path)
        # A symlink inside the root can still lead out of it, so the resolved path is confined and
        # opened; resolving reads the disk, so it runs on the SERVING threads.
        return await on_serving_thread(_confine_to_root, candidate, root, location.id)

    #: Where a picture pulled out of an archive is put, under the cache.
    ARCHIVE_CACHE = "archives"

    #: The cap that keeps archives "indexed in place": without it the probe would leave a second
    #: copy of every picture. Two gigabytes is more than one shoot being looked at and far less
    #: than a library of them.
    ARCHIVE_CACHE_BUDGET = 2 * 1024**3

    #: Where a file read from a share at its take-in is kept for the passes after it, under the
    #: cache: in flight, so a duplicate of the library leaves it out.
    LOCAL_COPIES = Path("incoming") / "copies"

    #: The local copies' cap for copies no work is owed, as the archives' is.
    LOCAL_COPIES_BUDGET = 2 * 1024**3

    async def _materialised(self, location: Location) -> Path:
        """One picture pulled out of its archive into the cache, when a reader needs it: a cache,
        never an unpacking. Filed under the ASSET's id (minted per set of bytes), so a copy already
        there is correct. The archive is confined as every read is; `extract_member` re-proves the
        member's name. The pull is a read of the archive's storage, so it takes a place in its lane.
        """
        archive = await self.container_path_of(location)
        member = location.member_path or ""
        destination = (
            self._settings.cache_dir / self.ARCHIVE_CACHE / location.asset_id / Path(member).name
        )
        if await asyncio.to_thread(destination.is_file):
            return _handed_out(destination)
        async with lanes.reading(archive):
            written = await asyncio.to_thread(
                extract_member, archive, member, destination, cache_dir=self._settings.cache_dir
            )
        lanes.note_read(archive, written)
        _handed_out(destination)
        # Only after writing a NEW one: on every hit, a free read would become a directory walk.
        await self._keep(self.ARCHIVE_CACHE, self.ARCHIVE_CACHE_BUDGET, destination)
        return destination

    async def tidy_incoming(self) -> int:
        """Remove the take-in's scratch folders a stopped process left under the cache, at start
        before any job runs; the kept copies beside them stay. How many were removed."""
        removed = await asyncio.to_thread(_tidy_scratch, self._settings.cache_dir / "incoming")
        if removed:
            log.info("content.scratch_tidied", folders=removed)
        return removed

    async def local_copy(self, asset_id: str) -> Path | None:
        """The copy of this asset kept in the cache, where one is: read from a share at its take-in,
        or a picture already pulled out of its archive."""
        cache = self._settings.cache_dir
        folders = (cache / self.LOCAL_COPIES / asset_id, cache / self.ARCHIVE_CACHE / asset_id)
        found = await asyncio.to_thread(_the_first_copy_in, folders)
        return None if found is None else _handed_out(found)

    async def keep_local_copy(
        self, asset_id: str, scratch: Path, *, from_archive: bool = False
    ) -> Path | None:
        """File a copy just read from a share under its asset, for the passes after the take-in to
        read instead of the share; the scratch file is gone either way. A picture out of an archive
        goes where `_materialised` looks for it, so it is not pulled out again. None where the cache
        is full of copies owed work (`FULL_OF_OWED_SECONDS`): the passes read the share."""
        folder, budget = (
            (self.ARCHIVE_CACHE, self.ARCHIVE_CACHE_BUDGET)
            if from_archive
            else (self.LOCAL_COPIES, self.LOCAL_COPIES_BUDGET)
        )
        if self._at_its_ceiling(str(folder)):
            await asyncio.to_thread(scratch.unlink, True)
            self._not_kept = {**self._not_kept, str(folder): self._not_kept.get(str(folder), 0) + 1}
            return None
        destination = self._settings.cache_dir / folder / asset_id / scratch.name
        await asyncio.to_thread(_place_copy, scratch, destination)
        _handed_out(destination)
        await self._keep(folder, budget, destination)
        return destination

    async def spool_room(self) -> int:
        """The largest file the spool may copy now, in bytes: a sixteenth of the copies' budget,
        and never so much that the cache's disk keeps less free than the budget or a tenth of
        itself. 0 or less: no spool."""
        budget = self.LOCAL_COPIES_BUDGET
        cache = self._settings.cache_dir
        try:
            total, free = await asyncio.to_thread(_disk_of, cache)
        except OSError:
            return 0
        return min(budget // SPOOL_SHARE_OF_BUDGET, free - max(budget, total // 10))

    async def spooled(self, asset_id: str, path: Path) -> Path | None:
        """A file on a share copied into the cache in one sequential read, its storage's place held
        for that read only, and kept for every reader after it as a take-in's copy is (pinned while
        handed out). None where it could not be kept: the readers read the share. A failed read
        leaves nothing behind."""
        incoming = self._settings.cache_dir / "incoming"
        await asyncio.to_thread(incoming.mkdir, parents=True, exist_ok=True)
        folder = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="spool-", dir=incoming))
        scratch = folder / path.name
        try:
            async with lanes.reading(path):
                written = await asyncio.to_thread(_copy_bytes, path, scratch)
            lanes.note_read(path, written)
            return await self.keep_local_copy(asset_id, scratch)
        finally:
            # Sift's own scratch folder under its cache, never a library file.
            await asyncio.to_thread(
                shutil.rmtree,  # nosemgrep: sift-no-file-removal-outside-delete-trash
                folder,
                True,
            )

    #: The last answer to which assets have work owed: when, what was asked, and what was owed.
    _owed_answer: tuple[float, frozenset[str], frozenset[str]] = (
        float("-inf"),
        frozenset(),
        frozenset(),
    )

    async def _work_owed(self, asset_ids: Iterable[str]) -> frozenset[str]:
        """Which of these assets still have work queued or running, asked of the queue at most once
        per `OWED_ANSWER_SECONDS`; an asset the last answer was not asked about counts as owed."""
        wanted = frozenset(asset_ids)
        at, asked, owed = self._owed_answer
        if time.monotonic() - at < OWED_ANSWER_SECONDS:
            return owed | (wanted - asked)
        rows = await self._db.fetch_all(_WORK_OWED, (json.dumps(sorted(wanted)),))
        owed = frozenset(str(row["asset_id"]) for row in rows)
        self._owed_answer = (time.monotonic(), wanted, owed)
        return owed

    #: Each cache folder as its last walk left it: when (`time.monotonic`), its bytes counted since
    #: (each copy filed adds its own), the bytes the walk left, and whether it left nothing free.
    _cache_walks: Mapping[str, tuple[float, int, int, bool]] = MappingProxyType({})

    #: Each cache folder whose last walk dropped copies owed work, and when (`time.monotonic`); and
    #: how many take-in copies were not kept since that walk.
    _full_of_owed: Mapping[str, float] = MappingProxyType({})
    _not_kept: Mapping[str, int] = MappingProxyType({})

    def _at_its_ceiling(self, name: str) -> bool:
        """Whether this cache folder's walk had to drop copies owed work, `FULL_OF_OWED_SECONDS` ago
        or less."""
        return time.monotonic() - self._full_of_owed.get(name, float("-inf")) < FULL_OF_OWED_SECONDS

    async def _keep(self, folder: Path | str, budget: int, keep: Path) -> None:
        """Hold a cache folder to its budget: never the copy just made, one handed out lately, or,
        up to a ceiling, one whose asset still has work owed (`_drop`). Walked only when the bytes
        counted since the last walk say it is over budget; a folder whose walk left nothing it may
        drop, at most once a minute while what is filed since stays under a budget more."""
        name = str(folder)
        walked_at, counted, left_then, stuck = self._cache_walks.get(
            name, (float("-inf"), None, 0, False)
        )
        if counted is not None:
            counted += await asyncio.to_thread(_size_of, keep)
            allowed = budget
            if stuck and time.monotonic() - walked_at < KEEP_WALK_EVERY_SECONDS:
                allowed = left_then + budget
            if counted <= allowed:
                self._cache_walks = {
                    **self._cache_walks,
                    name: (walked_at, counted, left_then, stuck),
                }
                return
        directory = self._settings.cache_dir / folder
        # Timed: at one library's ceiling this walk was most of a probe's unrecorded time.
        with timing_hook("content.cache_keep", folder=str(folder)):
            held = await asyncio.to_thread(_cached, directory)
            total = sum(size for _, size, _ in held)
            if total <= budget:
                self._cache_walks = {
                    **self._cache_walks,
                    name: (time.monotonic(), total, total, False),
                }
                return
            # Named in the thread: thousands of paths, and the loop is everybody's.
            owed = await self._work_owed(await asyncio.to_thread(_assets_of, directory, held))
            ceiling = await asyncio.to_thread(_owed_ceiling, directory, budget)
            dropped, owed_dropped, freed, nothing_free = await asyncio.to_thread(
                _drop, directory, held, budget, keep, owed=owed, ceiling=ceiling
            )
            left = total - freed
            # Nothing free was left to drop: the next copies wait for the minute, not a walk each.
            stuck = nothing_free and (left > budget or owed_dropped > 0)
            self._cache_walks = {**self._cache_walks, name: (time.monotonic(), left, left, stuck)}
        full = {**self._full_of_owed}
        full.pop(name, None)
        if owed_dropped:
            full[name] = time.monotonic()
            log.warning(
                "content.cache_dropped_owed",
                cache=str(folder),
                dropped=dropped,
                owed=owed_dropped,
                ceiling_bytes=ceiling,
                not_kept=self._not_kept.get(name, 0),
            )
            self._not_kept = {key: n for key, n in self._not_kept.items() if key != name}
        self._full_of_owed = full


#: The prefixes of a take-in's own scratch folders under `incoming` (`tempfile.mkdtemp`'s).
_SCRATCH_PREFIXES = ("copy-", "archive-", "spool-")


def _tidy_scratch(incoming: Path) -> int:
    """Remove every take-in scratch folder directly under `incoming`. Blocking, for a thread."""
    try:
        found = [one for one in incoming.iterdir() if one.name.startswith(_SCRATCH_PREFIXES)]
    except OSError:
        return 0
    for folder in found:
        # Sift's own scratch under its cache, never a library file.
        shutil.rmtree(  # nosemgrep: sift-no-file-removal-outside-delete-trash
            folder, ignore_errors=True
        )
    return len(found)


#: How many notes of copies handed out are kept before the stale ones are let go.
_HANDED_OUT_NOTES = 10_000


#: The keeper reads the handed-out copies in a thread while the loop hands more out: one lock.
_HANDED_OUT_LOCK = threading.RLock()


def _handed_out(path: Path) -> Path:
    lanes.own_copy(path)
    with _HANDED_OUT_LOCK:
        _HANDED_OUT[path] = time.monotonic()
        if len(_HANDED_OUT) > _HANDED_OUT_NOTES:
            _lately_handed_out()
        return path


def _lately_handed_out() -> frozenset[Path]:
    """The copies handed out within `HANDED_OUT_SECONDS`; older notes are let go."""
    with _HANDED_OUT_LOCK:
        now = time.monotonic()
        for path in [one for one, at in _HANDED_OUT.items() if now - at >= HANDED_OUT_SECONDS]:
            del _HANDED_OUT[path]
        return frozenset(_HANDED_OUT)


def _the_copy_in(folder: Path) -> Path | None:
    """The one whole file in an asset's copy folder, or None. Blocking."""
    try:
        for entry in os.scandir(folder):
            if entry.is_file() and not entry.name.endswith(PART_SUFFIX):
                return Path(entry.path)
    except OSError:
        return None
    return None


def _the_first_copy_in(folders: Sequence[Path]) -> Path | None:
    return next((found for one in folders if (found := _the_copy_in(one)) is not None), None)


def _disk_of(folder: Path) -> tuple[int, int]:
    """The size and free bytes of the disk where `folder` is, or will be made. Blocking."""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    usage = shutil.disk_usage(folder)
    return usage.total, usage.free


def _copy_bytes(source: Path, scratch: Path) -> int:
    """Copy a file's bytes in one sequential pass; how many. Blocking."""
    with source.open("rb") as reading, scratch.open("wb") as writing:
        shutil.copyfileobj(reading, writing, 1 << 20)
        return writing.tell()


def _place_copy(scratch: Path, destination: Path) -> None:
    """Rename a scratch copy into its place; one already there is the same bytes, so it stays."""
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.is_file():
            scratch.unlink(missing_ok=True)  # nosemgrep: sift-no-file-removal-outside-delete-trash
            return
        # The cache's own scratch file into its place, nobody's file.
        os.replace(scratch, destination)  # nosemgrep: sift-no-file-removal-outside-delete-trash
    except OSError:
        scratch.unlink(missing_ok=True)  # nosemgrep: sift-no-file-removal-outside-delete-trash
        raise


def _asset_of(directory: Path, path: Path) -> str:
    """The asset a cached copy is filed under: the folder named for it."""
    return path.parts[len(directory.parts)]


def _assets_of(directory: Path, held: list[tuple[float, int, Path]]) -> frozenset[str]:
    return frozenset(_asset_of(directory, path) for _, _, path in held)


def _owed_ceiling(directory: Path, budget: int) -> int:
    """How far the copies owed work may take a cache: `OWED_CEILING_TIMES` its budget, and never
    past a share of the disk's free space. Blocking."""
    try:
        free = shutil.disk_usage(directory).free
    except OSError:  # pragma: no cover (the cache's disk went away)
        return budget
    return max(budget, min(budget * OWED_CEILING_TIMES, free // OWED_CEILING_FREE_SHARE))


def _cached(directory: Path) -> list[tuple[float, int, Path]]:
    """Every whole file under a cache folder, with when it was last read and its size. Blocking;
    `scandir` carries each entry's figures, so a folder of 10,000 copies is one pass, not two."""
    held: list[tuple[float, int, Path]] = []
    pending = [directory]
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False) and not entry.name.endswith(
                            PART_SUFFIX
                        ):
                            stat = entry.stat(follow_symlinks=False)
                            held.append((stat.st_atime, stat.st_size, Path(entry.path)))
                    except OSError:  # pragma: no cover (it went away between listing and asking)
                        continue
        except OSError:  # pragma: no cover (the directory was removed under us)
            continue
    return held


def _drop(
    directory: Path,
    held: list[tuple[float, int, Path]],
    budget: int,
    keep: Path,
    *,
    owed: frozenset[str] = frozenset(),
    ceiling: int | None = None,
) -> tuple[int, int, int, bool]:
    """Drop the least recently ACCESSED copies down to the low-water mark; blocking and
    best-effort. Never `keep`, which a caller is about to open. A copy handed out lately, or whose
    asset still has work owed, goes only while the folder is over `ceiling`, oldest first. How
    many went, how many of those were spared until then, the bytes freed, and whether the folder
    was still over budget once every free copy had gone."""
    total = sum(size for _, size, _ in held)
    lately = _lately_handed_out()
    others = [one for one in sorted(held) if one[2] != keep]
    spared = {one[2] for one in others if one[2] in lately or _asset_of(directory, one[2]) in owed}
    free = [one for one in others if one[2] not in spared]
    still = [one for one in others if one[2] in spared]
    dropped = owed_dropped = freed = 0
    nothing_free = False
    # The free copies go down to the low-water mark, so the next walk waits for a tenth of the
    # budget to be filed rather than for the next copy.
    low = budget * LOW_WATER_PERCENT // 100
    for limit, pool in ((low, free), (budget if ceiling is None else ceiling, still)):
        # Judged from what the free copies left: over budget with none of them left to drop.
        nothing_free = nothing_free or (pool is still and total > budget)
        for _, size, path in pool:
            if total <= limit:
                break
            try:
                path.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash
            except OSError:  # pragma: no cover (somebody else got there first)
                continue
            total -= size
            freed += size
            dropped += 1
            owed_dropped += pool is still
            # Its directory holds only this picture, so it goes too.
            with suppress(OSError):
                path.parent.rmdir()  # nosemgrep: sift-no-file-removal-outside-delete-trash
    return dropped, owed_dropped, freed, nothing_free


def _size_of(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:  # pragma: no cover (gone between filing and asking)
        return 0


def _keep_under_budget(directory: Path, budget: int, keep: Path) -> None:
    """`_drop` with no work owed: the least recently read copies go until the folder fits."""
    _drop(directory, _cached(directory), budget, keep)
