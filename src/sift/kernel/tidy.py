# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import re
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.config import Settings
from sift.kernel.content import ROOT_REL_PATH, ContentStore, DerivativeKind, LibraryStore
from sift.kernel.covers import CoverPictures
from sift.kernel.db import Connection, Database, register_schema_initializer
from sift.kernel.log import get_logger
from sift.kernel.seams import SettingsSeam
from sift.kernel.threads import in_turn

log = get_logger(__name__)

COMPONENT = "tidy"
VERSION = 1

_CREATE_SURVEYS = """
CREATE TABLE IF NOT EXISTS tidy_surveys (
  name        TEXT PRIMARY KEY,
  count       INTEGER NOT NULL,
  frees_bytes INTEGER,
  surveyed_at INTEGER NOT NULL
)
"""

_LOAD_SURVEY = "SELECT count, frees_bytes, surveyed_at FROM tidy_surveys WHERE name = ?"
_SAVE_SURVEY = """
INSERT INTO tidy_surveys (name, count, frees_bytes, surveyed_at) VALUES (?, ?, ?, ?)
ON CONFLICT(name) DO UPDATE SET
  count = excluded.count, frees_bytes = excluded.frees_bytes, surveyed_at = excluded.surveyed_at
"""


async def _initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_SURVEYS)


register_schema_initializer(COMPONENT, VERSION, _initialize, baseline=1)


@dataclass(frozen=True, slots=True)
class LeftoverPlace:
    name: str
    count: int
    folder_id: str | None = None


@dataclass(frozen=True, slots=True)
class Leftovers:
    name: str
    title: str
    detail: str
    lost: str
    noun: str
    nouns: str
    count: int | None
    frees_bytes: int | None = None
    surveyed_at: int | None = None
    places: tuple[LeftoverPlace, ...] = ()


class Tidying(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def costly(self) -> bool: ...

    @property
    def title(self) -> str: ...

    @property
    def detail(self) -> str: ...

    @property
    def lost(self) -> str: ...

    @property
    def noun(self) -> str: ...

    @property
    def nouns(self) -> str: ...

    async def survey(self) -> Leftovers: ...

    async def run(self) -> int: ...


@runtime_checkable
class Listed(Protocol):
    @property
    def hidden_known(self) -> bool: ...

    @property
    def opens(self) -> bool: ...

    async def files(self, after: str, limit: int) -> list[str]: ...


@dataclass(frozen=True, slots=True)
class Resources:
    database: Database
    settings: Settings
    preferences: SettingsSeam | None = None


Builder = Callable[[Resources], Tidying]


async def existing_asset_ids(resources: Resources, asset_ids: Sequence[str]) -> set[str]:
    return await ContentStore(resources.database, settings=resources.settings).existing_ids(
        asset_ids
    )


async def names_of(resources: Resources, asset_ids: Sequence[str]) -> dict[str, str]:
    from sift.kernel.content.dashboard_names import names_for_assets

    names = await names_for_assets(resources.database, asset_ids)
    unnamed = [one for one in asset_ids if one not in names]
    if unnamed:
        content = ContentStore(resources.database, settings=resources.settings)
        for asset_id, places in (await content.locations_of(unnamed)).items():
            names[asset_id] = places[0].filename
    return names


async def existing_job_ids(resources: Resources, job_ids: Sequence[str]) -> set[str]:
    if not job_ids:
        return set()
    from sift.kernel.db import in_clause

    found: set[str] = set()
    for start in range(0, len(job_ids), 500):
        chunk = list(job_ids[start : start + 500])
        sql, params = in_clause("SELECT id FROM jobs WHERE id IN (?*)", chunk)
        rows = await resources.database.fetch_all(sql, tuple(params))
        found.update(str(row["id"]) for row in rows)
    return found


_BUILDERS: dict[str, Builder] = {}

_JOBS: dict[str, str] = {}


def register_tidying(name: str, builder: Builder, *, job: str | None = None) -> None:
    if name in _BUILDERS:
        raise ValueError(f"a tidying named {name!r} is already registered")
    _BUILDERS[name] = builder
    if job is not None:
        _JOBS[name] = job


def job_of(name: str) -> str | None:
    return _JOBS.get(name)


def registered_tidyings() -> dict[str, Builder]:
    return dict(_BUILDERS)


def build_all(resources: Resources) -> list[Tidying]:
    return [builder(resources) for builder in _BUILDERS.values()]


SURVEY_FRESH_FOR = 3600


def is_stale(leftovers: Leftovers, *, now: float | None = None) -> bool:
    if leftovers.surveyed_at is None:
        return False
    moment = time.time() if now is None else now
    return moment - leftovers.surveyed_at > SURVEY_FRESH_FOR


async def current(resources: Resources, tidying: Tidying) -> Leftovers:
    return await _current(resources, tidying)


async def survey_all(resources: Resources) -> list[Leftovers]:
    return [await _current(resources, tidying) for tidying in build_all(resources)]


async def _current(resources: Resources, tidying: Tidying) -> Leftovers:
    if not tidying.costly:
        return await tidying.survey()
    row = await resources.database.fetch_one(_LOAD_SURVEY, (tidying.name,))
    return Leftovers(
        name=tidying.name,
        title=tidying.title,
        detail=tidying.detail,
        lost=tidying.lost,
        noun=tidying.noun,
        nouns=tidying.nouns,
        count=None if row is None else int(row["count"]),
        frees_bytes=None if row is None or row["frees_bytes"] is None else int(row["frees_bytes"]),
        surveyed_at=None if row is None else int(row["surveyed_at"]),
    )


async def remember_survey(resources: Resources, tidying: Tidying) -> Leftovers:
    found = await tidying.survey()
    now = int(time.time())
    async with telling(resources.database, EVERY_ADMIN, About.JOBS) as connection:
        await connection.execute(_SAVE_SURVEY, (tidying.name, found.count, found.frees_bytes, now))
    log.info("tidy.surveyed", name=tidying.name, count=found.count)
    return Leftovers(
        name=found.name,
        title=found.title,
        detail=found.detail,
        lost=found.lost,
        noun=found.noun,
        nouns=found.nouns,
        count=found.count,
        frees_bytes=found.frees_bytes,
        surveyed_at=now,
    )


async def survey_costly(resources: Resources) -> list[Leftovers]:
    return [
        await remember_survey(resources, tidying)
        for tidying in build_all(resources)
        if tidying.costly
    ]


def walk_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def size_of(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def remove_files(paths: list[Path]) -> int:
    removed = 0
    for path in paths:
        try:
            path.unlink()
            removed += 1
        except FileNotFoundError:
            removed += 1
        except OSError as error:
            log.warning("tidy.unlink_failed", detail=str(error))
    return removed


async def in_thread_files(root: Path) -> list[Path]:
    return await asyncio.to_thread(walk_files, root)


_SHARDED = re.compile(r"[0-9A-Za-z]{2}/[0-9A-Za-z]{2}/")


def _swept(rel: str) -> bool:
    return bool(_SHARDED.match(rel)) or rel.startswith(CoverPictures.FOLDER + "/")


def unrecorded(
    files: Sequence[Path], cache: Path, known: Collection[str], apart: Path
) -> list[Path]:
    inside, skipped = (os.path.normcase(os.path.join(one, "")) for one in (cache, apart))
    found = []
    for path in files:
        whole = os.path.normcase(path)
        if not whole.startswith(inside) or whole.startswith(skipped):
            continue
        rel = str(path)[len(inside) :].replace(os.sep, "/")
        if _swept(rel) and rel not in known:
            found.append(path)
    return found


STRANDED_KEEP_DAYS = 30


class StrandedAssets:
    name = "stranded-assets"
    costly = False
    title = "Files in folders you removed"
    noun = "file"
    nouns = "files"
    detail = (
        "Delete Sift's records of files in folders you removed from your library. Files"
        f" from a folder you removed in the last {STRANDED_KEEP_DAYS} days aren't"
        " included, because adding the folder back restores them. If a drive is only"
        " disconnected, connect it instead."
    )
    lost = "This also deletes the files' Tags, ratings, People and Favorites."
    hidden_known = False
    opens = False

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database
        self._content = ContentStore(resources.database, resources.settings)

    @staticmethod
    def _stranded_before() -> int:
        return int(time.time()) - STRANDED_KEEP_DAYS * 86_400

    async def survey(self) -> Leftovers:
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=len(await self._content.stranded_asset_ids(self._stranded_before())),
        )

    async def files(self, after: str, limit: int) -> list[str]:
        stranded = await self._content.stranded_asset_ids(self._stranded_before())
        return sorted(one for one in stranded if one > after)[:limit]

    async def run(self) -> int:
        from sift.kernel.access import ObjectType, Repository

        access = Repository(self._db, self._content)
        removed = 0
        for asset_id in await self._content.stranded_asset_ids(self._stranded_before()):
            if await self._content.remove_asset_if_unplaced(asset_id):
                await access.forget_object(ObjectType.ITEM, asset_id)
                removed += 1
        log.info("tidy.stranded_assets", removed=removed)
        return removed


CLEAR_GONE = "clear_gone_files"


class GoneFiles:
    name = "gone-files"
    costly = False
    title = "Files gone from disk"
    noun = "entry"
    nouns = "entries"
    detail = (
        "Delete Sift's records of files that a scan couldn't find. Sift looks for each"
        " file again first, and skips library folders it can't connect to. If you moved"
        " the files to a new folder, add and scan that folder first so the files keep"
        " their details."
    )
    lost = "This also deletes the files' Tags, ratings, People and Favorites."
    hidden_known = True
    opens = True

    def __init__(self, resources: Resources) -> None:
        self._content = ContentStore(resources.database, resources.settings)
        self._library = LibraryStore(resources.database, resources.settings)

    async def survey(self) -> Leftovers:
        held = await self._content.gone_by_root()
        names = {root.id: root.name for root in await self._library.roots()} if held else {}
        places = []
        for one, count in held.items():
            top = await self._library.folder_at(one, ROOT_REL_PATH)
            places.append(LeftoverPlace(names.get(one, one), count, top.id if top else None))
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=await self._content.gone_count() if held else 0,
            places=tuple(sorted(places, key=lambda one: (-one.count, one.name))),
        )

    async def files(self, after: str, limit: int) -> list[str]:
        return await self._content.gone_page(after, limit)

    async def run(self) -> int:
        return 0


class LeftoverDerivatives:
    name = "leftover-derivatives"
    costly = True
    title = "Leftover thumbnails and previews"
    noun = "file"
    nouns = "files"
    detail = "Delete thumbnails and previews of files that aren't in your library anymore."
    lost = "Sift generates new ones when it needs them."

    def __init__(self, resources: Resources) -> None:
        self._settings = resources.settings
        self._content = ContentStore(resources.database, resources.settings)
        self._covers = CoverPictures(resources.database, resources.settings)

    async def _orphans(self) -> list[Path]:
        known = await self._content.derivative_paths() | await self._covers.kept()
        files = await in_thread_files(self._settings.cache_dir)
        return await in_turn(
            unrecorded, files, self._settings.cache_dir, known, self._settings.transcode_cache_dir
        )

    async def survey(self) -> Leftovers:
        orphans = await self._orphans()
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=len(orphans),
            frees_bytes=await asyncio.to_thread(size_of, orphans),
        )

    async def run(self) -> int:
        removed = await asyncio.to_thread(remove_files, await self._orphans())
        log.info("tidy.leftover_derivatives", removed=removed)
        return removed


_SETTLED_FAILURES = "SELECT COUNT(*) AS total FROM jobs WHERE state = 'failed'"
_DELETE_SETTLED_FAILURES = "DELETE FROM jobs WHERE state = 'failed'"


class SettledFailures:
    name = "settled-failures"
    costly = False
    title = "Failed tasks that stopped retrying"
    noun = "task"
    nouns = "tasks"
    detail = "Delete the records of tasks that failed too many times."
    lost = "This also deletes the reason each task failed."

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database

    async def survey(self) -> Leftovers:
        rows = await self._db.fetch_all(_SETTLED_FAILURES, ())
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=int(rows[0]["total"]) if rows else 0,
        )

    async def run(self) -> int:
        async with telling(self._db, EVERY_ADMIN, About.JOBS) as connection:
            cursor = await connection.execute(_DELETE_SETTLED_FAILURES)
            removed = cursor.rowcount
        log.info("tidy.settled_failures", removed=removed)
        return max(removed, 0)


REPAIR_PLAYBACK_KEY = "performance.repair_playback"


class RepackagedCopies:
    name = "repackaged-copies"
    costly = False
    title = "Transmuxed copies of videos"
    noun = "copy"
    nouns = "copies"
    detail = (
        "Delete the copies Sift created so videos play smoothly when you skip through"
        " them. They only appear here while Repair videos that stutter when skipping is"
        " off."
    )
    lost = "Sift creates a copy again if a video needs one."

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database
        self._content = ContentStore(resources.database, resources.settings)
        self._preferences = resources.preferences

    async def _offered(self) -> bool | None:
        if self._preferences is None:
            return None
        return not await self._preferences.get_app(REPAIR_PLAYBACK_KEY)

    async def survey(self) -> Leftovers:
        offered = await self._offered()
        count: int | None = None
        freed: int | None = None
        if offered is False:
            count, freed = 0, 0
        elif offered:
            count, freed = await self._content.derivative_totals(DerivativeKind.REMUX)
        return Leftovers(
            name=self.name,
            title=self.title,
            detail=self.detail,
            lost=self.lost,
            noun=self.noun,
            nouns=self.nouns,
            count=count,
            frees_bytes=freed,
        )

    async def run(self) -> int:
        if not await self._offered():
            return 0
        removed, freed = await self._content.drop_derivatives(DerivativeKind.REMUX)
        log.info("tidy.repackaged_copies", removed=removed, bytes=freed)
        return removed


register_tidying(StrandedAssets.name, StrandedAssets)
register_tidying(GoneFiles.name, GoneFiles, job=CLEAR_GONE)
register_tidying(SettledFailures.name, SettledFailures)
register_tidying(LeftoverDerivatives.name, LeftoverDerivatives)
register_tidying(RepackagedCopies.name, RepackagedCopies)
