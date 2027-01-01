# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping, Sequence
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from sift.kernel import lanes
from sift.kernel.archives import ArchiveRefused, extract_member
from sift.kernel.changes import announce_arrival, who_may_see_these_files
from sift.kernel.content.identity_local_copies import LocalCopies, _handed_out
from sift.kernel.content.identity_models import Carrier, Location, LocationStatus, location_from_row
from sift.kernel.content.identity_paths import _confine_to_root, check_rel_path
from sift.kernel.content.opened import OpenedFile, open_in_root, open_path, open_to_watch
from sift.kernel.content.placeless import STRANDED
from sift.kernel.content.still_there import still_there
from sift.kernel.content.transfers import folder_moving, moving_at
from sift.kernel.db import Connection, Row, in_clause, sole_row
from sift.kernel.db_judged import Run, in_one_trip
from sift.kernel.db_writer import PagePacer
from sift.kernel.forgetting import forget_everywhere
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paging import MAX_PAGE_SIZE
from sift.kernel.paths import PathEscape
from sift.kernel.threads import on_serving_thread

log = get_logger(__name__)

_MARK_MISSING = """
UPDATE asset_locations
   SET status = 'missing'
 WHERE id = ? AND status = 'present'
RETURNING *
"""

_MARK_MANY_MISSING = """
UPDATE asset_locations
   SET status = 'missing'
 WHERE id IN (?*) AND status = 'present'
RETURNING *
"""

_MARK_GONE = """
UPDATE asset_locations
   SET status = 'missing'
 WHERE id = ? AND root_id = ? AND rel_path = ? AND status = 'present'
RETURNING *
"""

_MARK_PRESENT = """
UPDATE asset_locations
   SET status = 'present', last_seen_at = ?
 WHERE id = ? AND status = 'missing'
RETURNING *
"""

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

_ARCHIVES_IN_FOLDER = """
SELECT root_id, archive_rel_path, asset_id FROM asset_locations
 WHERE folder_id = ? AND archive_rel_path IS NOT NULL AND status = 'present'
 ORDER BY root_id, archive_rel_path, first_seen_at, id
"""

_DELETE_LOCATION = "DELETE FROM asset_locations WHERE id = ? RETURNING id"


def _under(archive_rel_path: str) -> tuple[str, str]:
    return archive_rel_path + "/", archive_rel_path + "0"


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

_FILES_AT_LOCATIONS = "SELECT asset_id FROM asset_locations WHERE id IN (?*)"
_DELETE_LOCATIONS = "DELETE FROM asset_locations WHERE id IN (?*)"

_LOCATIONS_OF_ASSETS = (
    "SELECT * FROM asset_locations WHERE asset_id IN (?*) ORDER BY asset_id, first_seen_at, id"
)

_EVERY_LOCATION = "SELECT * FROM asset_locations ORDER BY asset_id, first_seen_at, id"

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

_SAME_NAME_SIZE_AND_AGE = """
SELECT w.key AS asked, l.*
  FROM json_each(?) AS w
 CROSS JOIN asset_locations AS l
 WHERE lower(l.filename) = lower(json_extract(w.value, '$[0]'))
   AND l.filename = json_extract(w.value, '$[0]')
   AND l.size_bytes = json_extract(w.value, '$[1]')
   AND l.mtime = json_extract(w.value, '$[2]')
   AND l.archive_rel_path IS NULL
"""

_KNOWN_IN_FOLDER = """
SELECT l.rel_path, l.size_bytes, l.mtime, l.status, a.probed_at IS NOT NULL AS probed,
       EXISTS (SELECT 1 FROM file_verdicts v WHERE v.asset_id = l.asset_id AND v.transient = 1)
         AS transient
  FROM folders f
  JOIN asset_locations l ON l.folder_id = f.id
  JOIN assets a ON a.id = l.asset_id
 WHERE f.root_id = ? AND f.rel_path = ?
"""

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

_STILL_RECORDED = (
    "SELECT 1 FROM asset_locations WHERE id = ? AND asset_id = ? AND root_id = ? AND rel_path = ?"
)

_ROOT_PATH = "SELECT abs_path FROM library_roots WHERE id = ?"


_UPKEEP: set[asyncio.Task[None]] = set()


def _later(work: Coroutine[Any, Any, None]) -> None:
    task = asyncio.create_task(work, name="content.cache_keep")
    _UPKEEP.add(task)
    task.add_done_callback(_kept)


def _kept(task: asyncio.Task[None]) -> None:
    _UPKEEP.discard(task)
    if not task.cancelled() and (failed := task.exception()) is not None:
        log.warning("content.cache_not_kept", error=type(failed).__name__)


class KnownPlace(NamedTuple):
    size_bytes: int | None
    mtime: int | None
    status: str
    probed: bool
    transient: bool


class ArchivePlace(NamedTuple):
    rel_path: str
    asset_id: str
    mtime: int | None
    status: str
    probed: bool
    transient: bool


class MovedFile(NamedTuple):
    asset_id: str
    root_id: str
    rel_path: str
    folder_id: str | None
    size_bytes: int
    mtime: int
    left: Sequence[Location]


MoveRecord = Callable[[Location, Location, int], tuple[str, tuple[Any, ...]]]


def _holds_anything(folder: Path) -> bool:
    try:
        with os.scandir(system_path(folder)) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def _say_missing(rows: Sequence[Row]) -> None:
    for row in rows:
        log.info(
            "content.location_missing",
            location_id=row["id"],
            asset_id=row["asset_id"],
            root_id=row["root_id"],
        )


class Places(LocalCopies):
    async def relocate(
        self,
        location_id: str,
        *,
        root_id: str,
        rel_path: str,
        folder_id: str | None = None,
        then: tuple[str, tuple[Any, ...]] | None = None,
    ) -> Location | None:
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
        rows = await self._db.fetch_all(
            _ARCHIVE_MEMBERS, (root_id, *_under(archive_rel_path), archive_rel_path)
        )
        return [location_from_row(row) for row in rows]

    async def archives_in(self, folder_id: str) -> dict[tuple[str, str], list[str]]:
        found: dict[tuple[str, str], list[str]] = {}
        for row in await self._db.fetch_all(_ARCHIVES_IN_FOLDER, (folder_id,)):
            where = (str(row["root_id"]), str(row["archive_rel_path"]))
            found.setdefault(where, []).append(str(row["asset_id"]))
        return found

    async def place_unread(
        self, moved: Sequence[MovedFile], *, pacer: PagePacer, record: MoveRecord | None = None
    ) -> set[str]:
        placed: set[str] = set()
        at = 0
        while at < len(moved):
            page = moved[at : at + pacer.size]
            at += len(page)
            async with self._db.write() as connection:
                began = time.monotonic()
                done = await self._place_page(connection, page, record)
                if done:
                    announce_arrival()
            pacer.held((time.monotonic() - began) * 1000, carried=len(page))
            for one, location, kept in done:
                placed.add(one.rel_path)
                log.info(
                    "content.placed_unread",
                    asset_id=one.asset_id,
                    location_id=location.id,
                    kept=kept,
                )
            if at < len(moved):
                await asyncio.sleep(pacer.pause)
        return placed

    async def _place_page(
        self, connection: Connection, page: Sequence[MovedFile], record: MoveRecord | None
    ) -> list[tuple[MovedFile, Location, int]]:
        from sift.kernel.content.kept_from import kept_from_somebody

        now = self._now()
        into: dict[tuple[str, str | None], list[str]] = {}
        for one in page:
            into.setdefault((one.root_id, one.folder_id), []).extend(was.id for was in one.left)
        keeping = {
            (root_id, folder_id): await kept_from_somebody(
                connection, ids, root_id=root_id, folder_id=folder_id
            )
            for (root_id, folder_id), ids in into.items()
        }
        return await in_one_trip(connection, partial(self._place_each, page, keeping, record, now))

    def _place_each(
        self,
        page: Sequence[MovedFile],
        keeping: Mapping[tuple[str, str | None], set[str]],
        record: MoveRecord | None,
        now: int,
        run: Run,
    ) -> list[tuple[MovedFile, Location, int]]:
        done: list[tuple[MovedFile, Location, int]] = []
        for one in page:
            kept = keeping[one.root_id, one.folder_id]
            location = self._place_one(run, one, kept, now)
            if location is None:
                continue
            if record is not None:
                run(*record(one.left[0], location, now))
            done.append((one, location, sum(was.id in kept for was in one.left)))
        return done

    def _place_one(self, run: Run, one: MovedFile, kept: set[str], now: int) -> Location | None:
        left = [
            was.id
            for was in one.left
            if run(_STILL_RECORDED, (was.id, one.asset_id, was.root_id, was.rel_path))
        ]
        came_from = one.left[0].id
        if came_from not in left:
            return None
        going = [was for was in left if was not in kept]
        rel_path = check_rel_path(one.rel_path)
        taken = run(_LOCATION_AT, (one.root_id, rel_path))
        if came_from in going and not taken:
            going.remove(came_from)
            name = rel_path.rsplit("/", 1)[-1]
            rows = run(
                _RELOCATE_LOCATION, (one.root_id, one.folder_id, rel_path, name, now, came_from)
            )
            location = location_from_row(rows[0])
        else:
            location = self._add_location(
                run,
                asset_id=one.asset_id,
                root_id=one.root_id,
                folder_id=one.folder_id,
                rel_path=rel_path,
                size_bytes=one.size_bytes,
                mtime=one.mtime,
                now=now,
            )
        for was in going:
            run(_DELETE_LOCATION, (was,))
        return location

    async def proved_gone(self, location: Location) -> bool:
        row = await self._db.fetch_one(_ROOT_PATH, (location.root_id,))
        if row is None:
            return False
        root = Path(str(row["abs_path"]))
        try:
            if await still_there(self, location, root):
                return False
            if not await lanes.ask(root / "any", partial(_holds_anything, root)):
                return False
            return not await still_there(self, location, root)
        except (lanes.StoppedAnswering, LookupError, OSError, ValueError, PathEscape):
            return False

    async def lost_beside(self, asset_id: str, going: Sequence[Location]) -> list[Location]:
        ids = {one.id for one in going}
        others = [one for one in await self.locations(asset_id) if one.id not in ids]
        for one in others:
            if one.status is not LocationStatus.MISSING or not await self.proved_gone(one):
                return []
        return others

    async def remove_location(self, location_id: str) -> bool:
        rows = await self._write_moving_files(_DELETE_LOCATION, (location_id,))
        if not rows:
            return False
        log.info("content.location_removed", location_id=location_id)
        return True

    async def remove_asset_if_unplaced(self, asset_id: str) -> bool:
        row = await self._db.fetch_one(_COUNT_LOCATIONS, (asset_id,))
        if sole_row(row)["remaining"] != 0:
            return False
        async with self._db.write() as connection:
            ended = await self._end_unplaced(connection, [asset_id])
            if not ended:
                return False
            announce_arrival()

        cleared = await forget_everywhere(self._db, (asset_id,))

        log.info("content.asset_removed", asset_id=asset_id, cleared=cleared)
        return True

    async def forget_locations(
        self,
        location_ids: Sequence[str],
        *,
        recorded: Callable[[Connection, list[str]], Awaitable[None]] | None = None,
        pacer: PagePacer | None = None,
    ) -> list[str]:
        wanted = list(dict.fromkeys(location_ids))
        if not wanted:
            return []
        ended: list[str] = []
        async with self._db.write() as connection:
            began = time.monotonic()
            touched: list[str] = []
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, params = in_clause(_FILES_AT_LOCATIONS, wanted[start : start + MAX_PAGE_SIZE])
                rows = await connection.execute_fetchall(sql, params)
                touched.extend(str(row["asset_id"]) for row in rows)
            gone = await who_may_see_these_files(connection, touched)
            ended = await self._end_unplaced(connection, touched, wanted)
            for start in range(0, len(wanted), MAX_PAGE_SIZE):
                sql, params = in_clause(_DELETE_LOCATIONS, wanted[start : start + MAX_PAGE_SIZE])
                await connection.execute(sql, params)
            if recorded is not None and ended:
                await recorded(connection, ended)
            if touched:
                announce_arrival(gone)
        if pacer is not None:
            pacer.held((time.monotonic() - began) * 1000, carried=len(set(touched)))
        cleared = await forget_everywhere(self._db, ended)
        log.info(
            "content.locations_forgotten",
            locations=len(wanted),
            assets_ended=len(ended),
            cleared=cleared,
        )
        return ended

    async def locations_of(self, asset_ids: Sequence[str]) -> dict[str, list[Location]]:
        found: dict[str, list[Location]] = {}
        wanted = list(dict.fromkeys(asset_ids))
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_LOCATIONS_OF_ASSETS, wanted[start : start + MAX_PAGE_SIZE])
            for row in await self._db.fetch_all(sql, params):
                found.setdefault(str(row["asset_id"]), []).append(location_from_row(row))
        return found

    async def every_location(self) -> list[Location]:
        rows = await self._db.sweep_all(_EVERY_LOCATION, what="every_location")
        return [location_from_row(row) for row in rows]

    async def carriers_of(
        self,
        *,
        oshashes: Sequence[str] = (),
        phashes: Sequence[str] = (),
        places: Sequence[tuple[str, str]] = (),
    ) -> list[Carrier]:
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
        rows = await self._write_moving_files(_MARK_PRESENT, (self._now(), location_id))
        return bool(rows)

    async def mark_missing(self, location_id: str) -> bool:
        rows = await self._write_moving_files(_MARK_MISSING, (location_id,))
        _say_missing(rows)
        return bool(rows)

    async def mark_gone(self, copies: Sequence[Location]) -> int:
        marked = 0
        for one in copies:
            if await self.proved_gone(one):
                rows = await self._write_moving_files(
                    _MARK_GONE, (one.id, one.root_id, one.rel_path)
                )
                _say_missing(rows)
                marked += len(rows)
        return marked

    async def mark_many_missing(self, location_ids: Sequence[str]) -> int:
        wanted = list(dict.fromkeys(location_ids))
        marked = 0
        for start in range(0, len(wanted), MAX_PAGE_SIZE):
            sql, params = in_clause(_MARK_MANY_MISSING, wanted[start : start + MAX_PAGE_SIZE])
            rows = await self._write_moving_files(sql, tuple(params))
            _say_missing(rows)
            marked += len(rows)
        return marked

    async def stranded_asset_ids(self, stranded_before: int) -> list[str]:
        rows = await self._db.fetch_all(STRANDED, (stranded_before,))
        return [str(row["id"]) for row in rows]

    async def gone_by_root(self) -> dict[str, int]:
        rows = await self._db.sweep_all(_GONE_BY_ROOT, what="gone_by_root")
        return {str(row["root_id"]): int(row["files"]) for row in rows}

    async def gone_count(self) -> int:
        rows = await self._db.sweep_all(_GONE_IN_ALL, what="gone_count")
        return int(rows[0]["files"])

    async def gone_page(self, after: str, limit: int) -> list[str]:
        rows = await self._db.fetch_all(_GONE_PAGE, (after, limit))
        return [str(row["asset_id"]) for row in rows]

    async def locations(self, asset_id: str) -> list[Location]:
        rows = await self._db.fetch_all(_LOCATIONS_OF_ASSET, (asset_id,))
        return [location_from_row(row) for row in rows]

    async def location(self, location_id: str) -> Location | None:
        row = await self._db.fetch_one(_LOCATION_BY_ID, (location_id,))
        return None if row is None else location_from_row(row)

    async def location_at(self, root_id: str, rel_path: str) -> Location | None:
        row = await self._db.fetch_one(_LOCATION_AT, (root_id, rel_path))
        return None if row is None else location_from_row(row)

    async def recorded_like(self, files: Sequence[tuple[str, int, int]]) -> list[list[Location]]:
        found: list[list[Location]] = [[] for _ in files]
        for row in await self._db.fetch_all(_SAME_NAME_SIZE_AND_AGE, (json.dumps(files),)):
            found[row["asked"]].append(location_from_row(row))
        return found

    async def moving_at(self, root_id: str, rel_path: str) -> bool:
        return await moving_at(self._db, root_id, rel_path)

    async def folder_moving(self, root_id: str) -> bool:
        return await folder_moving(self._db, root_id)

    async def locations_under(self, root_id: str, rel_dir: str) -> list[Location]:
        low, high = _under(rel_dir)
        rows = await self._db.fetch_all(_LOCATIONS_UNDER, (root_id, low, high))
        return [location_from_row(row) for row in rows]

    async def known_in_folder(self, root_id: str, folder_rel_path: str) -> dict[str, KnownPlace]:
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
        rows = await self._db.fetch_all(
            _KNOWN_IN_ARCHIVE,
            {
                "root": root_id,
                "under": archive_rel_path + "/",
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
        if location.inside_an_archive:
            return await self._materialised(location)
        return await self.container_path_of(location)

    async def container_path_of(self, location: Location) -> Path:
        candidate, root = await self._recorded(location)
        return await on_serving_thread(_confine_to_root, candidate, root, location.id)

    async def open_to_watch(self, location: Location) -> OpenedFile:
        if location.inside_an_archive:
            path = await self._materialised(location, waited_on=True)
            return await open_to_watch(path, partial(open_path, path))
        candidate, root = await self._recorded(location)
        return await open_to_watch(candidate, partial(open_in_root, candidate, root, location.id))

    async def _recorded(self, location: Location) -> tuple[Path, Path]:
        row = await self._db.fetch_one(_ROOT_PATH, (location.root_id,))
        if row is None:
            raise LookupError(f"location {location.id} points at a root that no longer exists")

        root = Path(str(row["abs_path"]))
        return root / check_rel_path(location.archive_rel_path or location.rel_path), root

    async def _materialised(self, location: Location, *, waited_on: bool = False) -> Path:
        archive = await self.container_path_of(location)
        member = location.member_path or ""
        destination = (
            self._settings.cache_dir / self.ARCHIVE_CACHE / location.asset_id / Path(member).name
        )
        look = on_serving_thread if waited_on else asyncio.to_thread
        if await look(partial(os.path.isfile, system_path(destination))):
            return _handed_out(destination)

        def pull(moved: lanes.Moved) -> int:
            return extract_member(
                archive, member, destination, cache_dir=self._settings.cache_dir, moved=moved
            )

        if waited_on:
            moved = lanes.Moved(lanes.NO_PROGRESS_SECONDS)
            try:
                async with lanes.watching(archive):
                    await lanes.answer(archive, lambda: on_serving_thread(pull, moved), moved)
            except ArchiveRefused:
                if not await on_serving_thread(partial(os.path.isfile, system_path(destination))):
                    raise
            _handed_out(destination)
            _later(self._keep(self.ARCHIVE_CACHE, self.ARCHIVE_CACHE_BUDGET, destination))
            return destination
        lanes.note_read(archive, await lanes.read_moving(archive, pull))
        _handed_out(destination)
        await self._keep(self.ARCHIVE_CACHE, self.ARCHIVE_CACHE_BUDGET, destination)
        return destination
