# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leftovers, counted before anything is removed, and never removed on their own.

Each area registers its own; a costly tidying reads the disk, so it answers from its last survey."""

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

#: The last survey of each costly tidying: what it counted and when.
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
    """How many of a tidying's leftovers one library folder held."""

    name: str
    count: int
    #: The folder's own id, for a link to it; None once Sift has no folder for it.
    folder_id: str | None = None


@dataclass(frozen=True, slots=True)
class Leftovers:
    """What one tidying would remove; `frees_bytes` None for rows, `count` None before a survey."""

    name: str
    title: str
    detail: str
    #: What deleting them loses, in one sentence: the confirm says it beside the count.
    lost: str
    #: What one counted thing is called, and more than one ("134 jobs").
    noun: str
    nouns: str
    count: int | None
    frees_bytes: int | None = None
    surveyed_at: int | None = None
    #: The library folders they were in, most first, for a tidying that knows.
    places: tuple[LeftoverPlace, ...] = ()


class Tidying(Protocol):
    """One kind of leftover: how to count it, and how to remove it; `costly` reads the disk."""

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
    """A tidying whose files can be read before they go."""

    @property
    def hidden_known(self) -> bool:
        """Whether Sift still knows which of its files are in Hidden. Where it does not, no file
        is named while Hidden is locked."""
        ...

    @property
    def opens(self) -> bool:
        """Whether each of its files still has a page to open. A file in no folder has none."""
        ...

    async def files(self, after: str, limit: int) -> list[str]:
        """The next of its files by id, after this one."""
        ...


@dataclass(frozen=True, slots=True)
class Resources:
    """What a tidying is built from: the database, settings and the preference seam, if any."""

    database: Database
    settings: Settings
    preferences: SettingsSeam | None = None


Builder = Callable[[Resources], Tidying]


async def existing_asset_ids(resources: Resources, asset_ids: Sequence[str]) -> set[str]:
    """Which of these ids are still assets, as no feature may read the content store."""
    return await ContentStore(resources.database, settings=resources.settings).existing_ids(
        asset_ids
    )


async def names_of(resources: Resources, asset_ids: Sequence[str]) -> dict[str, str]:
    """What these files are called; one with no copy left goes by its last one's name."""
    from sift.kernel.content.dashboard_names import names_for_assets

    names = await names_for_assets(resources.database, asset_ids)
    unnamed = [one for one in asset_ids if one not in names]
    if unnamed:
        content = ContentStore(resources.database, settings=resources.settings)
        for asset_id, places in (await content.locations_of(unnamed)).items():
            names[asset_id] = places[0].filename
    return names


async def existing_job_ids(resources: Resources, job_ids: Sequence[str]) -> set[str]:
    """Which of these ids are still rows in the queue, asked in chunked statements."""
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


# Registered at import by the areas that own the leftovers.
_BUILDERS: dict[str, Builder] = {}

#: The job that carries out a tidying too long for a press, by the tidying's name.
_JOBS: dict[str, str] = {}


def register_tidying(name: str, builder: Builder, *, job: str | None = None) -> None:
    """Claim a name. Registering the same one twice is a bug, not an override.

    `job` is the job type that removes these in the background; without one, `run` does."""
    if name in _BUILDERS:
        raise ValueError(f"a tidying named {name!r} is already registered")
    _BUILDERS[name] = builder
    if job is not None:
        _JOBS[name] = job


def job_of(name: str) -> str | None:
    """The job that carries out this tidying, or None for one its own `run` does."""
    return _JOBS.get(name)


def registered_tidyings() -> dict[str, Builder]:
    """The registry, copied. Nothing mutates it through here."""
    return dict(_BUILDERS)


def build_all(resources: Resources) -> list[Tidying]:
    """Every registered tidying in registration order: rows first, then the files they stranded."""
    return [builder(resources) for builder in _BUILDERS.values()]


#: How long a count that read the disk may stand behind a permanent delete. The confirm quotes
#: it, and the delete removes whatever is there by then.
SURVEY_FRESH_FOR = 3600


def is_stale(leftovers: Leftovers, *, now: float | None = None) -> bool:
    """Whether a kept count is too old to delete from. A count taken just now never is."""
    if leftovers.surveyed_at is None:
        return False
    moment = time.time() if now is None else now
    return moment - leftovers.surveyed_at > SURVEY_FRESH_FOR


async def current(resources: Resources, tidying: Tidying) -> Leftovers:
    """What one tidying would remove, reading no directory."""
    return await _current(resources, tidying)


async def survey_all(resources: Resources) -> list[Leftovers]:
    """What every tidying would remove, reading no directory: a costly one gives its last survey."""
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
    """Take one costly tidying's survey now and keep it as the answer the screen reads."""
    found = await tidying.survey()
    now = int(time.time())
    # Maintenance draws the kept survey and reads it again on the jobs bell.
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
    """Every costly tidying's survey, taken now and kept: what the survey job does."""
    return [
        await remember_survey(resources, tidying)
        for tidying in build_all(resources)
        if tidying.costly
    ]


def walk_files(root: Path) -> list[Path]:
    """Every file under a directory, or nothing where it is not there yet."""
    if not root.is_dir():
        return []
    return [path for path in root.rglob("*") if path.is_file()]


def size_of(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            # A file that vanished between listing and measuring is one fewer to remove.
            continue
    return total


def remove_files(paths: list[Path]) -> int:
    """Unlink each, and say how many went; one already gone counts as done."""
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
    """`walk_files` off the event loop, as a large cache walk would stop the application."""
    return await asyncio.to_thread(walk_files, root)


#: Where a derivative is written: two folders of two characters, off the end of its file's id.
_SHARDED = re.compile(r"[0-9A-Za-z]{2}/[0-9A-Za-z]{2}/")


def _swept(rel: str) -> bool:
    """Whether a cache path is in a folder this sweep owns. Uploads being staged, downloads in
    flight and the kept copies share the cache and each has its own keeper."""
    return bool(_SHARDED.match(rel)) or rel.startswith(CoverPictures.FOLDER + "/")


def unrecorded(
    files: Sequence[Path], cache: Path, known: Collection[str], apart: Path
) -> list[Path]:
    """The derivative and cover files no row names. Blocking, as there are hundreds of
    thousands: compared as text, since a path's own parents cost many times as much. What is not
    plainly inside the cache is left alone."""
    inside, skipped = (os.path.normcase(os.path.join(one, "")) for one in (cache, apart))
    found = []
    for path in files:
        whole = os.path.normcase(path)
        if not whole.startswith(inside) or whole.startswith(skipped):
            continue
        # Rows use slashes everywhere.
        rel = str(path)[len(inside) :].replace(os.sep, "/")
        if _swept(rel) and rel not in known:
            found.append(path)
    return found


#: How long a stranded record is kept before Maintenance offers it, so re-adding brings it back.
STRANDED_KEEP_DAYS = 30


class StrandedAssets:
    """Files Sift still has a record of in no folder it can reach, kept until cleared."""

    name = "stranded-assets"
    costly = False
    title = "Files missing from every folder"
    noun = "file"
    nouns = "files"
    detail = (
        "Delete what Sift remembers about files whose folders you removed from your library. If "
        "a drive is only unplugged, plug it back in first, and its files leave this list by "
        f"themselves. Files in a folder removed in the last {STRANDED_KEEP_DAYS} days aren't "
        "counted, because adding that folder back restores everything about them."
    )
    lost = "The files' tags, ratings, People and favorites are deleted too."
    #: A file hidden by its folder stops being so once the folder is gone.
    hidden_known = False
    opens = False

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database
        self._content = ContentStore(resources.database, resources.settings)

    @staticmethod
    def _stranded_before() -> int:
        """The moment before which a strand is old enough to be offered."""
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
        # Imported here, as the access repository holds a content store and would close a cycle.
        from sift.kernel.access import ObjectType, Repository

        access = Repository(self._db, self._content)
        removed = 0
        for asset_id in await self._content.stranded_asset_ids(self._stranded_before()):
            if await self._content.remove_asset_if_unplaced(asset_id):
                # Grants carry no foreign key; one left behind would apply to a reused id.
                await access.forget_object(ObjectType.ITEM, asset_id)
                removed += 1
        log.info("tidy.stranded_assets", removed=removed)
        return removed


#: The job that clears `GoneFiles`; the delete slice owns its handler.
CLEAR_GONE = "clear_gone_files"


class GoneFiles:
    """Entries whose every copy a scan found gone, in library folders that are still there."""

    name = "gone-files"
    costly = False
    title = "Files gone from disk"
    noun = "entry"
    nouns = "entries"
    detail = (
        "Delete entries for files a scan found gone from your library folders. Sift looks for "
        "each file again first, and keeps the entry if the file is there. A library folder "
        "that doesn't answer, or is empty, is skipped. If you moved files to a folder Sift "
        "doesn't have, add and scan that folder first, so the entries find their files. A file "
        "that comes back after its entry is deleted is imported as new."
    )
    lost = "The files' tags, ratings, People and favorites are deleted too."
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
        """Nothing here: `CLEAR_GONE` does it, as it reads the disk for every entry."""
        return 0


class LeftoverDerivatives:
    """Thumbnails, previews and sprite sheets nothing points at; all rebuildable from originals."""

    name = "leftover-derivatives"
    #: Reads the whole cache directory.
    costly = True
    title = "Leftover thumbnails and previews"
    noun = "file"
    nouns = "files"
    detail = (
        "Delete pictures Sift generated for files that are no longer in your library. Sift "
        "doesn't show these pictures anywhere."
    )
    lost = (
        "You lose nothing, because Sift generates a picture again from its original file "
        "whenever one is needed."
    )

    def __init__(self, resources: Resources) -> None:
        self._settings = resources.settings
        self._content = ContentStore(resources.database, resources.settings)
        self._covers = CoverPictures(resources.database, resources.settings)

    async def _orphans(self) -> list[Path]:
        known = await self._content.derivative_paths() | await self._covers.kept()
        files = await in_thread_files(self._settings.cache_dir)
        # The transcode cache has its own lifetime and no rows here; never swept from this.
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
    """Jobs that failed on every attempt; clearing them loses only the recorded reasons."""

    name = "settled-failures"
    costly = False
    title = "Tasks that won't be retried"
    noun = "task"
    nouns = "tasks"
    detail = "Delete the records of tasks that failed so many times that Sift stopped trying."
    lost = "The reason each task failed is deleted too, and none of the tasks is tried again."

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
        # Activity and Maintenance both read again on the jobs bell.
        async with telling(self._db, EVERY_ADMIN, About.JOBS) as connection:
            cursor = await connection.execute(_DELETE_SETTLED_FAILURES)
            removed = cursor.rowcount
        log.info("tidy.settled_failures", removed=removed)
        return max(removed, 0)


#: The repair switch, named as a string, as the kernel may not import its feature.
REPAIR_PLAYBACK_KEY = "performance.repair_playback"


class RepackagedCopies:
    """Whole second copies of videos, offered only while the switch that makes them is off."""

    name = "repackaged-copies"
    costly = False
    title = "Repackaged copies of videos"
    noun = "copy"
    nouns = "copies"
    detail = (
        "Delete the second copies Sift keeps so videos skip smoothly or play in your browser. "
        "The copies are listed here only while Repair videos that stutter when skipping is off."
    )
    lost = (
        "Your own files never change, and Sift creates a video's copy again if the video needs "
        "one when you play it."
    )

    def __init__(self, resources: Resources) -> None:
        self._db = resources.database
        self._content = ContentStore(resources.database, resources.settings)
        self._preferences = resources.preferences

    async def _offered(self) -> bool | None:
        """Whether the switch is off, so the copies are leftovers; None where it cannot be read."""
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


# Registered in run order: rows first, then the files they held (see `build_all`).
register_tidying(StrandedAssets.name, StrandedAssets)
register_tidying(GoneFiles.name, GoneFiles, job=CLEAR_GONE)
register_tidying(SettledFailures.name, SettledFailures)
register_tidying(LeftoverDerivatives.name, LeftoverDerivatives)
register_tidying(RepackagedCopies.name, RepackagedCopies)
