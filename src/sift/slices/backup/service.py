# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a snapshot of the database, keeping the last few, and putting one back.

A backup is a zip of a manifest, the database and the two folders Sift cannot rebuild. The
snapshot is `VACUUM INTO`, never a file copy: in WAL mode a copied file misses the newest writes.
A restore keeps the old database aside and renames the new one over it, so one is always on disk.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import aiosqlite

from sift.kernel.access import Viewer, gone_from_hidden
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, announce_now
from sift.kernel.config import Settings
from sift.kernel.content import LibraryStore
from sift.kernel.db import Connection, Database, registered_components, too_old_to_bring_forward
from sift.kernel.db_damage import QuickCheck
from sift.kernel.db_library import vacuum_into
from sift.kernel.ids import new_id
from sift.kernel.jobs.quiet_hours import WHEN_PRESS
from sift.kernel.jobs.schedules import when_key
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.long_paths import listed, real_path, system_path
from sift.kernel.paths import is_writable
from sift.kernel.vocabulary import VIA_BACKUP
from sift.kernel.vocabulary import Subject as LedgerSubject
from sift.kernel.wiring import Part
from sift.slices.backup import recycle
from sift.slices.backup.keeping import Keeping, KeptBackup, dated_in, keeping_of
from sift.slices.backup.naming import (
    FILENAME_SUFFIX,
    UnmarkedBackup,
    _taken_at,
    _unmarked_in,
    _version_stamp,
    filename_for,
    is_backup_filename,
    is_saved_by_hand,
    mark_of_library,
    moment_in_name,
    the_backup_from,
)
from sift.slices.backup.packing import (
    DATABASE_MEMBER,
    Carried,
    Packing,
    _pack,
    _packed,
)
from sift.slices.backup.refusals import BackupError as BackupError
from sift.slices.backup.refusals import BackupTooNew as BackupTooNew
from sift.slices.backup.refusals import BackupTooOld as BackupTooOld
from sift.slices.backup.refusals import Busy as Busy
from sift.slices.backup.refusals import DestinationRefused as DestinationRefused
from sift.slices.backup.refusals import NoRoomToUnpack as NoRoomToUnpack
from sift.slices.backup.refusals import NotABackup as NotABackup
from sift.slices.backup.refusals import NotThere as NotThere
from sift.slices.backup.refusals import SnapshotDamaged as SnapshotDamaged
from sift.slices.backup.retention import Tiers
from sift.slices.backup.sizes import CarriedSizes
from sift.slices.backup.unpacking import (
    _extract_database,
    _extract_folder,
    _manifest_of,
    is_backup_archive,
)

log = get_logger(__name__)

#: The preferences kept in the settings hub; a few choices need no table of their own.
EVERY_DAYS_KEY = "backup.every_days"
AT_KEY = "backup.at"
#: The floor: this many of the newest automatic backups are kept whatever their day.
KEEP_KEY = "backup.keep"
#: The retired age rule, answered by `DAILY_KEY` now.
KEEP_DAYS_KEY = "backup.keep_days"
#: How many days, weeks and months keep their newest automatic backup.
DAILY_KEY = "backup.keep_daily"
WEEKLY_KEY = "backup.keep_weekly"
MONTHLY_KEY = "backup.keep_monthly"
FOLDER_KEY = "backup.folder"
#: Off by default: a Build makes them again, and they swell a backup a hundredfold.
INCLUDE_DETECTED_KEY = "backup.include_detected_faces"

#: The retired "How often", carried into `EVERY_DAYS_KEY` by the settings step.
RETIRED_SCHEDULE_KEY = "backup.schedule"

#: Said wherever a chosen folder is one Sift cannot write in.
NOT_WRITABLE = (
    "Sift can't write to that folder, because the folder is read-only or belongs to another "
    "user. Choose another folder."
)

#: The task's address on the Tasks screen, and the one its When is stored under.
TASK_ID = "backup"

#: A day, in seconds: what `EVERY_DAYS_KEY` is counted in.
DAY_SECONDS = 24 * 3600
#: A ceiling: a backup more than a year apart is a mistyped number.
MAX_EVERY_DAYS = 365
#: Three in the morning: the hour a machine left on is least likely to be in use.
DEFAULT_AT = "03:00"
#: A week of dailies, a month of weeklies and half a year of monthlies: fifteen backups at most on
#: a daily schedule, about five times the database at the measured compression.
DEFAULT_DAILY = 7
DEFAULT_WEEKLY = 4
DEFAULT_MONTHLY = 6
#: Ten years of each, the ceiling the retired age rule had.
MAX_KEEP_DAYS = 3650
MAX_KEEP_WEEKS = 520
MAX_KEEP_MONTHS = 120

#: The backup format's own version (1 a bare database, 2 the archive), not the app's.
FORMAT_VERSION = 2

#: What tells a restore this is a Sift backup, and which version wrote it; dropped once adopted.
MANIFEST_TABLE = "backup_manifest"

# Written out rather than built: built query text is how somebody later builds it from a variable.
_CREATE_MANIFEST = """
CREATE TABLE backup_manifest (
  format_version INTEGER NOT NULL,
  app_version    TEXT NOT NULL,
  created_at     INTEGER NOT NULL
)
"""
_INSERT_MANIFEST = (
    "INSERT INTO backup_manifest (format_version, app_version, created_at) VALUES (?, ?, ?)"
)
_READ_MANIFEST = "SELECT format_version, app_version, created_at FROM backup_manifest"
#: Whether the user a saved backup's line names is still there: the ledger keys its user.
_USER_THERE = "SELECT 1 FROM users WHERE id = ?"
_DROP_MANIFEST = "DROP TABLE IF EXISTS backup_manifest"

#: Whether the user who pressed Restore is a user of the library that came back.
_A_USER_HERE = "SELECT 1 FROM users WHERE id = ?"


#: On every database from outside: its views and triggers may use only harmless functions.
_DISTRUST_SCHEMA = "PRAGMA trusted_schema=OFF"


#: The undo for the last restore, replaced by the next one.
SUPERSEDED_SUFFIX = ".superseded"

#: Beside the database, so the swap is a rename within one filesystem.
INCOMING_SUFFIX = ".incoming"


#: The four kinds of that work, by the word `BackupService.exclusively` is handed.
BACKING_UP = "backup"
RESTORING = "restore"
DUPLICATING = "duplicate"
SWITCHING = "switch"
DELETING = "delete"
PRUNING = "prune"

#: One sentence each, naming the work running and what to do.
BUSY = {
    BACKING_UP: "A backup is being saved right now. Try again when the backup has finished.",
    RESTORING: "A backup is being restored right now. Try again when the restore has finished.",
    DUPLICATING: "This library is being duplicated right now. Try again when the copy has finished.",
    SWITCHING: "Sift is switching libraries right now. Try again when the other library is open.",
    DELETING: "A library is being deleted right now. Try again when the delete has finished.",
    PRUNING: "Older backups are being deleted right now. Try again when the delete has finished.",
}


@dataclass(frozen=True, slots=True)
class BackupPlan:
    """What a backup now would do: the file it would write, then the older ones it would delete."""

    file: Path
    drop: tuple[Path, ...]


class Workers(Protocol):
    """The worker pool, as much as a restore needs to stop and start it."""

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


def _size_of(path: Path) -> int:
    """The size of a file, off the event loop."""
    return os.stat(system_path(path)).st_size


def _size_or_none(path: Path) -> int:
    """A file's size, or nought for one already gone. Blocking."""
    try:
        return os.stat(system_path(path)).st_size
    except OSError:
        return 0


def _swap_folder(live: Path, incoming: Path) -> None:
    """Put `incoming` where `live` is, renaming what was there aside as the undo."""
    superseded = live.with_name(live.name + SUPERSEDED_SUFFIX)
    if os.path.exists(system_path(superseded)):
        shutil.rmtree(system_path(superseded), ignore_errors=True)
    if os.path.exists(system_path(live)):
        os.replace(system_path(live), system_path(superseded))
    os.makedirs(system_path(live.parent), exist_ok=True)
    os.replace(system_path(incoming), system_path(live))


def _let_go(file: Path) -> None:
    """Remove a file of Sift's own, where it is still there. Blocking."""
    with suppress(FileNotFoundError):
        os.unlink(system_path(file))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _listing(folder: Path) -> list[Path]:
    """What is in a folder, as a list, off the event loop."""
    return [one for one, _entry in listed(folder)]


def _resolved(chosen: str) -> Path:
    """A typed folder as an absolute path (a `~` expanded); a disk read, so off the loop."""
    return real_path(Path(chosen).expanduser())


def carried_in(data_dir: Path, cache_dir: Path) -> tuple[Carried, ...]:
    """The folders a backup carries, laid out in one library's two directories."""
    return (
        Carried("faces/references", "Confirmed faces", data_dir / "faces" / "references", True),
        Carried("covers", "Uploaded covers", cache_dir / "covers", True),
        Carried("faces/detected", "Detected face pictures", data_dir / "faces" / "detected", False),
    )


def drop_manifest(database: Path) -> None:
    """Take the backup's own stamp out of a database that is becoming a library. Blocking."""
    connection = sqlite3.connect(system_path(database))
    try:
        connection.execute(_DISTRUST_SCHEMA)
        connection.execute(_DROP_MANIFEST)
        connection.commit()
    finally:
        connection.close()


class BackupService:
    """Snapshots, rotation and restore; it holds the database, which a restore reopens."""

    def __init__(
        self,
        database: Database,
        settings: Settings,
        read_setting: Callable[[str], Awaitable[Any]],
        write_settings: Callable[[Viewer, dict[str, Any]], Awaitable[None]],
        *,
        workers: Workers | None = None,
        clock: Callable[[], float] = time.time,
        library: LibraryStore | None = None,
        on_restored: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._db = database
        # Told once a restored library is open, so what is read from settings at a start is
        # read again from the settings that came back.
        self._on_restored = on_restored
        self._settings = settings
        self._read = read_setting
        self._write = write_settings
        self._workers = workers
        self._clock = clock
        # The granted folders and the libraries decide where a backup folder may be.
        self._library = library if library is not None else LibraryStore(database, settings)
        # One piece of whole-library work at a time; one event loop, so no interleaving.
        self._exclusive = asyncio.Lock()
        self._working: str | None = None
        # A press's check and its queueing, one press at a time, so two presses make one backup.
        self.pressing = asyncio.Lock()
        # Read once: the data folder cannot change under a running process.
        self._mark: str | None = None
        # The carried folders' sizes, walked off every request.
        self.sizes = CarriedSizes(self.carried, database, clock)

    async def library_mark(self) -> str:
        """The mark this library's backups are named with. See `mark_of_library`."""
        if self._mark is None:
            self._mark = await asyncio.to_thread(mark_of_library, self._settings.data_dir)
        return self._mark

    @property
    def working(self) -> str | None:
        """The whole-library work running now, by its word (`BACKING_UP` and the rest), or None."""
        return self._working

    def refusal_while_busy(self) -> str | None:
        """The sentence a request would be refused with right now, or None when nothing runs."""
        return None if self._working is None else BUSY[self._working]

    @asynccontextmanager
    async def exclusively(self, what: str) -> AsyncIterator[None]:
        """Run one piece of whole-library work, refused with `Busy` while another runs."""
        if self._exclusive.locked():
            raise Busy(BUSY.get(self._working or "", BUSY[BACKING_UP]))
        async with self._exclusive:
            # Its start and end are a settings change, so every admin's open Backup pane re-reads.
            self._working = what
            announce_now(EVERY_ADMIN, About.SETTINGS)
            try:
                yield
            finally:
                self._working = None
                announce_now(EVERY_ADMIN, About.SETTINGS)

    def now(self) -> float:
        """The clock this feature runs on. Taken from here so a test can move time."""
        return self._clock()

    async def setting(self, key: str) -> Any:
        """One of this feature's preferences, read fresh. The screen shows what the job will use."""
        return await self._read(key)

    # --- what rides along ---------------------------------------------------------------------

    def carried(self) -> tuple[Carried, ...]:
        """The folders a backup can carry; the detected faces only when asked."""
        return carried_in(self._settings.data_dir, self._settings.cache_dir)

    async def _going_in(self) -> list[Carried]:
        """The folders the next export takes: every one that always goes, and the rest as set."""
        detected = bool(await self._read(INCLUDE_DETECTED_KEY))
        return [one for one in self.carried() if one.always or detected]

    async def contents(self) -> list[dict[str, Any]]:
        """What the next backup would hold beside the database, with the sizes known now; a folder
        not walked yet has none. Never walks: it starts the walk when a figure is missing or old."""
        going = {one.name for one in await self._going_in()}
        self.sizes.ask()
        listed: list[dict[str, Any]] = []
        for one in self.carried():
            known = self.sizes.known(one.name)
            listed.append(
                {
                    "name": one.name,
                    "label": one.label,
                    "files": None if known is None else known.files,
                    "bytes": None if known is None else known.bytes,
                    "included": one.name in going,
                }
            )
        return listed

    # --- taking one --------------------------------------------------------------------------

    async def export_to(
        self,
        destination: Path,
        *,
        report: Callable[[float], Awaitable[None]] | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None:
        """Write one archive to `destination`, which must not exist. `report` hears the share of
        bytes packed; `stopped` asked true ends it with `PackingStopped` and nothing left behind."""
        snapshot = destination.with_name(destination.name + ".snapshot")
        await self.snapshot_into(snapshot)
        try:
            await self._stamp(snapshot)
            carried = await self._going_in()
            manifest = {
                "format": FORMAT_VERSION,
                "app_version": _version_stamp(),
                "created_at": int(self._clock()),
                "carried": [one.name for one in carried],
            }
            packing = Packing(stopped or (lambda: False))
            await _packed(
                asyncio.to_thread(_pack, destination, snapshot, carried, manifest, packing),
                packing,
                report,
            )
        finally:
            await asyncio.to_thread(_let_go, snapshot)
        log.info(
            "backup.exported",
            size_bytes=await asyncio.to_thread(_size_of, destination),
            carried=[one.name for one in carried],
        )

    async def snapshot_into(self, target: Path) -> None:
        """A consistent copy of the live database at `target`, by `VACUUM INTO` beside the writer
        (`vacuum_into`), checked whole before anything keeps it: a backup is what a damaged
        library is restored from."""
        await asyncio.to_thread(vacuum_into, self._db.path, target)
        problems = await asyncio.to_thread(QuickCheck(target).run)
        if problems:
            await asyncio.to_thread(_let_go, target)
            log.error("backup.snapshot_damaged", problems=len(problems))
            raise SnapshotDamaged(
                "The copy of the library came out damaged, so it wasn't kept. Earlier backups "
                "are untouched."
            )

    async def _stamp(self, path: Path) -> None:
        """Record what wrote this file inside it, where it cannot be separated from it."""
        async with aiosqlite.connect(system_path(path)) as connection:
            await connection.execute(_CREATE_MANIFEST)
            await connection.execute(
                _INSERT_MANIFEST, (FORMAT_VERSION, _version_stamp(), int(self._clock()))
            )
            await connection.commit()

    # --- the scheduled one -------------------------------------------------------------------

    async def destination(self) -> Path:
        """The backup folder, proven writable and made if missing; a chosen one must be granted."""
        return await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""), ensuring=True)

    async def in_a_library_folder(self, folder: Path) -> bool:
        """Whether a resolved folder is, or is inside, a folder Sift reads media from."""
        libraries = [Path(root.abs_path) for root in await self._library.roots()]
        return any(folder == library or library in folder.parents for library in libraries)

    async def resolve_folder(self, chosen: str, *, ensuring: bool = False) -> Path:
        """The folder a setting names, proven usable and outside every library."""
        chosen = chosen.strip()
        if not chosen:
            folder = self._settings.data_dir / "backups"
            if ensuring:
                await asyncio.to_thread(os.makedirs, system_path(folder), exist_ok=True)
            return folder

        folder = await asyncio.to_thread(_resolved, chosen)
        if await self.in_a_library_folder(folder):
            raise DestinationRefused(
                "That folder is part of your library, so Sift would read its own backups back in "
                "as files. Choose a folder outside your libraries."
            )

        if not await asyncio.to_thread(os.path.isdir, system_path(folder)):
            raise DestinationRefused("That folder isn't there any more. Pick another one.")
        if not await asyncio.to_thread(is_writable, folder):
            raise DestinationRefused(NOT_WRITABLE)
        if ensuring:
            await self._library.ensure_grant(folder)
        return folder

    async def folders_in_use(self) -> list[Path]:
        """The chosen backup folder, for its grant; none when backups stay beside the data."""
        chosen = str(await self._read(FOLDER_KEY) or "").strip()
        return [await asyncio.to_thread(_resolved, chosen)] if chosen else []

    async def plan(self, *, ensuring: bool = False, pressed: bool = False) -> BackupPlan:
        """The file a backup now would write and the older ones it would delete; raises if refused.

        A pressed run is saved by hand: no rule deletes it, and it deletes nothing.
        """
        if ensuring:
            folder = await self.destination()
        else:
            folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        library = await self.library_mark()
        produced = folder / filename_for(self._clock(), library=library, saved=pressed)
        if pressed:
            return BackupPlan(file=produced, drop=())
        keeping = await self._keeping_in(folder, await self.tiers(), adding=produced.name)
        return BackupPlan(file=produced, drop=tuple(folder / one.name for one in keeping.going))

    async def run_scheduled(
        self,
        *,
        pressed: bool = False,
        report: Callable[[float], Awaitable[None]] | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> Path:
        """Take a backup and then rotate, never before; a pressed run rotates nothing."""
        async with self.exclusively(BACKING_UP):
            planned = await self.plan(ensuring=True, pressed=pressed)
            await self.export_to(planned.file, report=report, stopped=stopped)
            await self._drop(planned.drop, by=Actor.sift(VIA_BACKUP))
            await self._drop_set_asides(planned.file.parent)
        self.sizes.ask(again=True)
        return planned.file

    async def record_saved(self, saved: Path, user_id: str) -> None:
        """Say on History that this user saved this backup, and where."""
        taken = moment_in_name(saved.name) or self._clock()
        async with self._db.write() as connection:
            if not await connection.execute_fetchall(_USER_THERE, (user_id,)):
                return
            # The History feed on every admin's open tab re-reads on the library bell.
            announce(EVERY_ADMIN, About.LIBRARY)
            await record_event(
                connection,
                actor=Actor.user(user_id),
                verb="saved",
                subject=LedgerSubject(kind="backup", id=saved.name, name=the_backup_from(taken)),
                payload=json.dumps({"folder": str(saved.parent)}),
            )

    # --- which are kept ----------------------------------------------------------------------

    async def tiers(self) -> Tiers:
        """The saved figures: days, weeks and months kept, and the floor of newest."""
        return Tiers(
            daily=int(await self._read(DAILY_KEY)),
            weekly=int(await self._read(WEEKLY_KEY)),
            monthly=int(await self._read(MONTHLY_KEY)),
            newest=int(await self._read(KEEP_KEY)),
        )

    async def keeping(self, tiers: Tiers) -> Keeping:
        """What these figures keep and delete in the backup folder now; nothing at all while the
        folder cannot be reached or read whole."""
        folder = await self.folder_now()
        if folder is None:
            return Keeping(folder="", readable=False, kept=(), going=())
        return await self._keeping_in(folder, tiers)

    async def _keeping_in(self, folder: Path, tiers: Tiers, *, adding: str = "") -> Keeping:
        """The one answer behind the preview, the press and the schedule's own rotation."""
        library = await self.library_mark()
        try:
            listed = await asyncio.to_thread(dated_in, folder, library)
        except OSError as unread:
            # Half a listing would make the rule delete what it cannot see the newer copies of.
            log.warning("backup.rotation_skipped", reason=type(unread).__name__)
            return Keeping(folder=str(folder), readable=False, kept=(), going=())
        if adding:
            listed.append(KeptBackup(adding, float(self._clock()), 0, by_hand=False))
        return keeping_of(str(folder), listed, tiers)

    async def prune(self, by: Viewer, tiers: Tiers, shown: Sequence[str]) -> Keeping:
        """Save these figures and delete what they let go now, only if that is what the screen
        showed; refused while a backup, a restore or other whole-library work runs."""
        async with self.exclusively(PRUNING):
            keeping = await self.keeping(tiers)
            if not keeping.readable:
                raise NotThere("Sift couldn't read the backup folder, so nothing was deleted.")
            if sorted(one.name for one in keeping.going) != sorted(shown):
                raise Busy(
                    "The backups in the folder changed since the list was shown, so nothing was "
                    "deleted. Look at the list again."
                )
            await self._write(
                by,
                {
                    DAILY_KEY: tiers.daily,
                    WEEKLY_KEY: tiers.weekly,
                    MONTHLY_KEY: tiers.monthly,
                    KEEP_KEY: tiers.newest,
                },
            )
            folder = Path(keeping.folder)
            await self._drop([folder / one.name for one in keeping.going], by=Actor.user(by.id))
        return await self.keeping(tiers)

    async def _drop(self, stale: Sequence[Path], *, by: Actor) -> None:
        """Delete these backups, each on History once it is gone, and log the count and bytes."""
        freed = 0
        for entry in stale:
            taken = await asyncio.to_thread(_taken_at, entry)
            freed += await asyncio.to_thread(_size_or_none, entry)
            await asyncio.to_thread(_let_go, entry)
            async with self._db.write() as connection:
                # The History feed on every admin's open tab re-reads on the library bell.
                announce(EVERY_ADMIN, About.LIBRARY)
                await record_event(
                    connection,
                    actor=by,
                    verb="deleted",
                    subject=LedgerSubject(
                        kind="backup", id=entry.name, name=the_backup_from(taken)
                    ),
                )
        if stale:
            log.info("backup.rotated", removed=len(stale), bytes=freed)

    async def _drop_set_asides(self, folder: Path) -> None:
        """A repair's set-aside database, removed once two backups taken after it are kept here."""
        # Here, not at the top: the repair is loaded only when something asks about one.
        from sift.kernel.db_repair import outlived_set_asides

        library = await self.library_mark()
        try:
            listed = await asyncio.to_thread(_listing, folder)
        except OSError as unread:
            # The backup is saved; a set-aside kept one run longer costs only its space.
            log.warning("backup.set_asides_kept", reason=type(unread).__name__)
            return
        taken = [
            moment_in_name(entry.name)
            for entry in listed
            if is_backup_filename(entry.name, library=library)
            or is_saved_by_hand(entry.name, library=library)
        ]
        beside = self._db.path.parent
        known = [one for one in taken if one is not None]
        for aside in await asyncio.to_thread(outlived_set_asides, beside, known):
            await asyncio.to_thread(shutil.rmtree, system_path(aside), True)
            log.info("backup.set_aside_removed", name=aside.name)

    # --- the backups no library's rule takes ---------------------------------------------------

    async def folder_now(self) -> Path | None:
        """The backup folder as set, or None while it cannot be reached."""
        try:
            return await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        except DestinationRefused:
            return None

    async def unmarked(self) -> list[UnmarkedBackup]:
        """The backups in the backup folder no rule deletes, newest first."""
        folder = await self.folder_now()
        if folder is None:
            return []
        return await asyncio.to_thread(_unmarked_in, folder, await self.library_mark())

    async def recycles(self) -> bool:
        """Whether a backup deleted from the backup folder goes to a Recycle Bin."""
        try:
            folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        except DestinationRefused:
            return False
        return await asyncio.to_thread(recycle.has_recycle_bin, folder)

    async def left_alone_file(self, name: str) -> Path:
        """The file of one backup the list shows, by its name only."""
        listed = {one.name for one in await self.unmarked()}
        if name not in listed:
            raise NotThere("That backup isn't in the backup folder any more.")
        folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        return folder / name

    async def delete_unmarked(self, name: str, by: Viewer) -> bool:
        """Delete one listed backup by name, to a Recycle Bin where there is one; True if so."""
        listed = {one.name: one for one in await self.unmarked()}
        chosen = listed.get(name)
        if chosen is None:
            raise NotThere("That backup isn't in the backup folder any more.")
        folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        entry = folder / chosen.name
        binned = await asyncio.to_thread(recycle.has_recycle_bin, folder)
        if binned:
            try:
                await asyncio.to_thread(recycle.to_recycle_bin, entry)
            except recycle.NoRecycleBin as refused:
                raise NotThere(
                    "Windows didn't move that backup to the Recycle Bin. Nothing was deleted."
                ) from refused
        else:
            await asyncio.to_thread(_let_go, entry)
        async with self._db.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            await record_event(
                connection,
                actor=Actor.user(by.id),
                verb="deleted",
                subject=LedgerSubject(
                    kind="backup", id=chosen.name, name=the_backup_from(chosen.taken_at)
                ),
            )
        log.info("backup.unmarked_deleted", recycled=binned)
        return binned

    async def folder_refusal(self, chosen: Any) -> str | None:
        """Why `backup.folder` may not be this, or None: the same check as `resolve_folder`."""
        try:
            await self.resolve_folder(str(chosen or ""))
        except DestinationRefused as refused:
            return str(refused)
        return None

    async def starts_on_its_own(self) -> bool:
        """Whether the backup's When lets it start without a press. The When alone decides it."""
        return str(await self._read(when_key(TASK_ID))) != WHEN_PRESS

    async def set_schedule(
        self,
        actor: Viewer,
        *,
        folder: str,
        figures: dict[str, int] | None = None,
        every_days: int | None = None,
        at: str | None = None,
    ) -> None:
        """Save the preferences, the folder proved first; values only when given. `figures` are
        the kept counts by their keys."""
        if await self.starts_on_its_own():
            await self.resolve_folder(folder)
        values: dict[str, Any] = {FOLDER_KEY: folder, **(figures or {})}
        if every_days is not None:
            values[EVERY_DAYS_KEY] = every_days
        if at is not None:
            values[AT_KEY] = at
        await self._write(actor, values)
        # The folder just left may have been its grant's last use.
        await self._library.release_unused_grants()

    # --- files this feature holds for the length of one request ------------------------------

    async def staged(self) -> Path:
        """A path in Sift's own directory for a file that lives only while a request runs."""
        staging = self._settings.data_dir / "backup-staging"
        await asyncio.to_thread(os.makedirs, system_path(staging), exist_ok=True)
        return staging / f"{new_id()}{FILENAME_SUFFIX}"

    async def _discard_tree(self, path: Path) -> None:
        await asyncio.to_thread(shutil.rmtree, system_path(path), True)

    async def discard(self, path: Path) -> None:
        """Drop a staged file this module made, once its request is done."""
        await asyncio.to_thread(_let_go, path)

    # --- putting one back --------------------------------------------------------------------

    async def inspect(self, source: Path) -> dict[str, Any]:
        """What a candidate file says about itself; refused before anything moves."""
        if not await asyncio.to_thread(is_backup_archive, source):
            described = await self._inspect_database(source)
            described["carried"] = []
            return described
        manifest = await asyncio.to_thread(_manifest_of, source)
        unpacked = source.with_name(source.name + ".database")
        try:
            await asyncio.to_thread(_extract_database, source, unpacked)
            described = await self._inspect_database(unpacked)
        finally:
            await asyncio.to_thread(_let_go, unpacked)
        known = {one.name for one in self.carried()}
        described["carried"] = [str(name) for name in manifest["carried"] if str(name) in known]
        return described

    async def _inspect_database(self, source: Path) -> dict[str, Any]:
        try:
            async with aiosqlite.connect(
                f"file:{quote(system_path(source), safe='')}?mode=ro", uri=True
            ) as connection:
                await connection.execute(_DISTRUST_SCHEMA)
                connection.row_factory = aiosqlite.Row
                cursor = await connection.execute(_READ_MANIFEST)
                rows = list(await cursor.fetchall())
                await cursor.close()
                versions = await self._schema_versions(connection)
        except sqlite3.DatabaseError as broken:
            raise NotABackup(
                "That file isn't a Sift backup. Choose a file that Save a backup saved, "
                "which ends in .zip or .sqlite3."
            ) from broken

        if len(rows) != 1:
            raise NotABackup("That file isn't a Sift backup.")

        self._refuse_if_newer(versions)
        too_old = too_old_to_bring_forward(versions)
        if too_old is not None:
            raise BackupTooOld(too_old)
        return {
            "format_version": int(rows[0]["format_version"]),
            "app_version": str(rows[0]["app_version"]),
            "created_at": int(rows[0]["created_at"]),
        }

    @staticmethod
    async def _schema_versions(connection: aiosqlite.Connection) -> dict[str, int]:
        cursor = await connection.execute("SELECT component, version FROM schema_version")
        try:
            return {str(row["component"]): int(row["version"]) for row in await cursor.fetchall()}
        finally:
            await cursor.close()

    @staticmethod
    def _refuse_if_newer(versions: dict[str, int]) -> None:
        """Refuse a backup written by a newer Sift: tables moved on, or a feature unknown here."""
        components = registered_components()
        for name, on_file in sorted(versions.items()):
            known = components.get(name)
            if known is None or on_file > known.version:
                raise BackupTooNew(
                    "This backup is from a newer version of Sift than the one running. Update "
                    "Sift, then restore the backup again."
                )

    async def unpack_into(self, source: Path, data_dir: Path, cache_dir: Path) -> dict[str, Any]:
        """Make a new library's database and folders from a backup, leaving the live one alone."""
        manifest = await self.inspect(source)
        database = data_dir / DATABASE_MEMBER
        if await asyncio.to_thread(os.path.exists, system_path(database)):
            raise FileExistsError(f"there is already a library database at {database}")
        await asyncio.to_thread(os.makedirs, system_path(data_dir), exist_ok=True)
        if await asyncio.to_thread(is_backup_archive, source):
            await asyncio.to_thread(_extract_database, source, database)
        else:
            await asyncio.to_thread(shutil.copyfile, system_path(source), system_path(database))
        for one in carried_in(data_dir, cache_dir):
            if one.name in manifest["carried"]:
                await asyncio.to_thread(_extract_folder, source, one.name, one.path)
        await asyncio.to_thread(drop_manifest, database)
        log.info("backup.unpacked", from_app_version=manifest["app_version"])
        return manifest

    async def restore(
        self,
        source: Path,
        by: Viewer | None = None,
        *,
        signed_in: Callable[[], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Adopt a backup as the live database, then bring its schema up to date. `signed_in`
        settles who is signed in to the library that came back, before any work starts on it."""
        async with self.exclusively(RESTORING):
            return await self._restore(source, by, signed_in)

    async def _restore(
        self,
        source: Path,
        by: Viewer | None = None,
        signed_in: Callable[[], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        manifest = await self.inspect(source)
        archived = await asyncio.to_thread(is_backup_archive, source)

        live = self._db.path
        incoming = live.with_name(live.name + INCOMING_SUFFIX)
        superseded = live.with_name(live.name + SUPERSEDED_SUFFIX)
        if archived:
            await asyncio.to_thread(_extract_database, source, incoming)
        else:
            await asyncio.to_thread(shutil.copyfile, system_path(source), system_path(incoming))
        await self._say_never_hidden_in(incoming, by)
        # Assembled before anything stops, so every refusal comes while the application runs.
        folders: list[tuple[Path, Path]] = []
        for one in self.carried():
            if one.name not in manifest["carried"]:
                continue
            arriving = one.path.with_name(one.path.name + INCOMING_SUFFIX)
            await self._discard_tree(arriving)
            try:
                await asyncio.to_thread(_extract_folder, source, one.name, arriving)
            except BackupError:
                await asyncio.to_thread(_let_go, incoming)
                for _live, made in folders:
                    await self._discard_tree(made)
                await self._discard_tree(arriving)
                raise
            folders.append((one.path, arriving))

        if self._workers is not None:
            await self._workers.stop()
        await self._db.close()

        # Copied, not moved, so the database is never absent; the rename after is atomic.
        await asyncio.to_thread(shutil.copyfile, system_path(live), system_path(superseded))
        # A stale write-ahead log would be replayed over the new file.
        for suffix in ("-wal", "-shm"):
            await asyncio.to_thread(_let_go, live.with_name(live.name + suffix))
        await asyncio.to_thread(os.replace, system_path(incoming), system_path(live))

        for live_folder, arriving in folders:
            await asyncio.to_thread(_swap_folder, live_folder, arriving)
        self.sizes.forget()

        await self._db.connect()
        await self._db.initialize_schema()
        await self._db.execute(_DROP_MANIFEST)
        await self._settle(manifest, by, signed_in)
        if self._workers is not None:
            await self._workers.start()

        log.info(
            "backup.restored", from_app_version=manifest["app_version"], carried=manifest["carried"]
        )
        return manifest

    async def _say_never_hidden_in(self, incoming: Path, by: Viewer | None) -> None:
        """The answer this library was given, in the file before it is live: a stop at any moment
        leaves no library without it."""
        said_at = await gone_from_hidden.said_never_hidden(self._db)
        if said_at is not None and by is not None:
            await asyncio.to_thread(gone_from_hidden.say_in_a_copy, incoming, said_at, by.id)

    async def _settle(
        self,
        manifest: dict[str, Any],
        by: Viewer | None,
        signed_in: Callable[[], Awaitable[None]] | None,
    ) -> None:
        """Who is signed in, the History line, and what is read from settings, before work starts."""
        if signed_in is not None:
            await signed_in()
        await self._record_restored(manifest, by)
        if self._on_restored is not None:
            await self._on_restored()

    async def _record_restored(self, manifest: dict[str, Any], by: Viewer | None) -> None:
        """Say on the restored library's History that it came back, and from which day."""
        known = by is not None and await self._db.fetch_one(_A_USER_HERE, (by.id,)) is not None
        async with self._db.write() as connection:
            # Every open screen redraws the library that came back.
            announce(EVERY_ADMIN, About.LIBRARY)
            await record_restored(
                connection,
                manifest,
                Actor.user(by.id) if known and by is not None else Actor.sift(VIA_BACKUP),
            )


async def record_restored(connection: Connection, manifest: dict[str, Any], actor: Actor) -> None:
    """The line a library says when it came back from a backup, on the caller's connection."""
    await record_event(
        connection,
        actor=actor,
        verb="restored",
        subject=LedgerSubject(
            kind="backup",
            id=str(manifest["created_at"]),
            name=the_backup_from(int(manifest["created_at"])),
        ),
        payload=json.dumps(
            {"app_version": manifest["app_version"], "carried": manifest["carried"]}
        ),
    )


#: Snapshots of the database.
SERVICE: Part[BackupService] = Part("backup")
