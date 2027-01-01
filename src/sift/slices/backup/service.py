# SPDX-License-Identifier: AGPL-3.0-or-later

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

EVERY_DAYS_KEY = "backup.every_days"
AT_KEY = "backup.at"
KEEP_KEY = "backup.keep"
KEEP_DAYS_KEY = "backup.keep_days"
DAILY_KEY = "backup.keep_daily"
WEEKLY_KEY = "backup.keep_weekly"
MONTHLY_KEY = "backup.keep_monthly"
FOLDER_KEY = "backup.folder"
INCLUDE_DETECTED_KEY = "backup.include_detected_faces"

RETIRED_SCHEDULE_KEY = "backup.schedule"

NOT_WRITABLE = (
    "Sift can't save files in that folder. It's read-only or belongs to another"
    " Windows user. Choose another folder."
)

TASK_ID = "backup"

DAY_SECONDS = 24 * 3600
MAX_EVERY_DAYS = 365
DEFAULT_AT = "03:00"
DEFAULT_DAILY = 7
DEFAULT_WEEKLY = 4
DEFAULT_MONTHLY = 6
MAX_KEEP_DAYS = 3650
MAX_KEEP_WEEKS = 520
MAX_KEEP_MONTHS = 120

FORMAT_VERSION = 2

MANIFEST_TABLE = "backup_manifest"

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
_USER_THERE = "SELECT 1 FROM users WHERE id = ?"
_DROP_MANIFEST = "DROP TABLE IF EXISTS backup_manifest"

_A_USER_HERE = "SELECT 1 FROM users WHERE id = ?"


_DISTRUST_SCHEMA = "PRAGMA trusted_schema=OFF"


SUPERSEDED_SUFFIX = ".superseded"

INCOMING_SUFFIX = ".incoming"


BACKING_UP = "backup"
RESTORING = "restore"
DUPLICATING = "duplicate"
SWITCHING = "switch"
DELETING = "delete"
PRUNING = "prune"

BUSY = {
    BACKING_UP: "Sift is saving a backup. Try again when it's done.",
    RESTORING: "Sift is restoring a backup. Try again when it's done.",
    DUPLICATING: "Sift is duplicating this library. Try again when it's done.",
    SWITCHING: "Sift is opening another library. Try again when it's done.",
    DELETING: "Sift is deleting a library. Try again when it's done.",
    PRUNING: "Sift is deleting older backups. Try again when it's done.",
}


@dataclass(frozen=True, slots=True)
class BackupPlan:
    file: Path
    drop: tuple[Path, ...]


class Workers(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...


def _size_of(path: Path) -> int:
    return os.stat(system_path(path)).st_size


def _size_or_none(path: Path) -> int:
    try:
        return os.stat(system_path(path)).st_size
    except OSError:
        return 0


def _swap_folder(live: Path, incoming: Path) -> None:
    superseded = live.with_name(live.name + SUPERSEDED_SUFFIX)
    if os.path.exists(system_path(superseded)):
        shutil.rmtree(system_path(superseded), ignore_errors=True)
    if os.path.exists(system_path(live)):
        os.replace(system_path(live), system_path(superseded))
    os.makedirs(system_path(live.parent), exist_ok=True)
    os.replace(system_path(incoming), system_path(live))


def _let_go(file: Path) -> None:
    with suppress(FileNotFoundError):
        os.unlink(system_path(file))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _listing(folder: Path) -> list[Path]:
    return [one for one, _entry in listed(folder)]


def _resolved(chosen: str) -> Path:
    return real_path(Path(chosen).expanduser())


def carried_in(data_dir: Path, cache_dir: Path) -> tuple[Carried, ...]:
    return (
        Carried(
            "faces/references", "Faces Sift learned from", data_dir / "faces" / "references", True
        ),
        Carried("covers", "Uploaded covers", cache_dir / "covers", True),
        Carried("faces/detected", "Detected face pictures", data_dir / "faces" / "detected", False),
    )


def drop_manifest(database: Path) -> None:
    connection = sqlite3.connect(system_path(database))
    try:
        connection.execute(_DISTRUST_SCHEMA)
        connection.execute(_DROP_MANIFEST)
        connection.commit()
    finally:
        connection.close()


class BackupService:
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
        self._on_restored = on_restored
        self._settings = settings
        self._read = read_setting
        self._write = write_settings
        self._workers = workers
        self._clock = clock
        self._library = library if library is not None else LibraryStore(database, settings)
        self._exclusive = asyncio.Lock()
        self._working: str | None = None
        self.pressing = asyncio.Lock()
        self._mark: str | None = None
        self.sizes = CarriedSizes(self.carried, database, clock)

    async def library_mark(self) -> str:
        if self._mark is None:
            self._mark = await asyncio.to_thread(mark_of_library, self._settings.data_dir)
        return self._mark

    @property
    def working(self) -> str | None:
        return self._working

    def refusal_while_busy(self) -> str | None:
        return None if self._working is None else BUSY[self._working]

    @asynccontextmanager
    async def exclusively(self, what: str) -> AsyncIterator[None]:
        if self._exclusive.locked():
            raise Busy(BUSY.get(self._working or "", BUSY[BACKING_UP]))
        async with self._exclusive:
            self._working = what
            announce_now(EVERY_ADMIN, About.SETTINGS)
            try:
                yield
            finally:
                self._working = None
                announce_now(EVERY_ADMIN, About.SETTINGS)

    def now(self) -> float:
        return self._clock()

    async def setting(self, key: str) -> Any:
        return await self._read(key)

    def carried(self) -> tuple[Carried, ...]:
        return carried_in(self._settings.data_dir, self._settings.cache_dir)

    async def _going_in(self) -> list[Carried]:
        detected = bool(await self._read(INCLUDE_DETECTED_KEY))
        return [one for one in self.carried() if one.always or detected]

    async def contents(self) -> list[dict[str, Any]]:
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

    async def export_to(
        self,
        destination: Path,
        *,
        report: Callable[[float], Awaitable[None]] | None = None,
        stopped: Callable[[], bool] | None = None,
    ) -> None:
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
        await asyncio.to_thread(vacuum_into, self._db.path, target)
        problems = await asyncio.to_thread(QuickCheck(target).run)
        if problems:
            await asyncio.to_thread(_let_go, target)
            log.error("backup.snapshot_damaged", problems=len(problems))
            raise SnapshotDamaged(
                "The new backup was damaged, so Sift deleted it. Your earlier backups weren't"
                " affected."
            )

    async def _stamp(self, path: Path) -> None:
        async with aiosqlite.connect(system_path(path)) as connection:
            await connection.execute(_CREATE_MANIFEST)
            await connection.execute(
                _INSERT_MANIFEST, (FORMAT_VERSION, _version_stamp(), int(self._clock()))
            )
            await connection.commit()

    async def destination(self) -> Path:
        return await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""), ensuring=True)

    async def in_a_library_folder(self, folder: Path) -> bool:
        libraries = [Path(root.abs_path) for root in await self._library.roots()]
        return any(folder == library or library in folder.parents for library in libraries)

    async def resolve_folder(self, chosen: str, *, ensuring: bool = False) -> Path:
        chosen = chosen.strip()
        if not chosen:
            folder = self._settings.data_dir / "backups"
            if ensuring:
                await asyncio.to_thread(os.makedirs, system_path(folder), exist_ok=True)
            return folder

        folder = await asyncio.to_thread(_resolved, chosen)
        if await self.in_a_library_folder(folder):
            raise DestinationRefused(
                "That folder is part of your library. Choose a folder outside your libraries for"
                " backups."
            )

        if not await asyncio.to_thread(os.path.isdir, system_path(folder)):
            raise DestinationRefused("That folder doesn't exist anymore. Choose another one.")
        if not await asyncio.to_thread(is_writable, folder):
            raise DestinationRefused(NOT_WRITABLE)
        if ensuring:
            await self._library.ensure_grant(folder)
        return folder

    async def folders_in_use(self) -> list[Path]:
        chosen = str(await self._read(FOLDER_KEY) or "").strip()
        return [await asyncio.to_thread(_resolved, chosen)] if chosen else []

    async def plan(self, *, ensuring: bool = False, pressed: bool = False) -> BackupPlan:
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
        async with self.exclusively(BACKING_UP):
            planned = await self.plan(ensuring=True, pressed=pressed)
            await self.export_to(planned.file, report=report, stopped=stopped)
            await self._drop(planned.drop, by=Actor.sift(VIA_BACKUP))
            await self._drop_set_asides(planned.file.parent)
        self.sizes.ask(again=True)
        return planned.file

    async def record_saved(self, saved: Path, user_id: str) -> None:
        taken = moment_in_name(saved.name) or self._clock()
        async with self._db.write() as connection:
            if not await connection.execute_fetchall(_USER_THERE, (user_id,)):
                return
            announce(EVERY_ADMIN, About.LIBRARY)
            await record_event(
                connection,
                actor=Actor.user(user_id),
                verb="saved",
                subject=LedgerSubject(kind="backup", id=saved.name, name=the_backup_from(taken)),
                payload=json.dumps({"folder": str(saved.parent)}),
            )

    async def tiers(self) -> Tiers:
        return Tiers(
            daily=int(await self._read(DAILY_KEY)),
            weekly=int(await self._read(WEEKLY_KEY)),
            monthly=int(await self._read(MONTHLY_KEY)),
            newest=int(await self._read(KEEP_KEY)),
        )

    async def keeping(self, tiers: Tiers) -> Keeping:
        folder = await self.folder_now()
        if folder is None:
            return Keeping(folder="", readable=False, kept=(), going=())
        return await self._keeping_in(folder, tiers)

    async def _keeping_in(self, folder: Path, tiers: Tiers, *, adding: str = "") -> Keeping:
        library = await self.library_mark()
        try:
            listed = await asyncio.to_thread(dated_in, folder, library)
        except OSError as unread:
            log.warning("backup.rotation_skipped", reason=type(unread).__name__)
            return Keeping(folder=str(folder), readable=False, kept=(), going=())
        if adding:
            listed.append(KeptBackup(adding, float(self._clock()), 0, by_hand=False))
        return keeping_of(str(folder), listed, tiers)

    async def prune(self, by: Viewer, tiers: Tiers, shown: Sequence[str]) -> Keeping:
        async with self.exclusively(PRUNING):
            keeping = await self.keeping(tiers)
            if not keeping.readable:
                raise NotThere(
                    "Sift couldn't open the backup folder, so it didn't delete anything."
                )
            if sorted(one.name for one in keeping.going) != sorted(shown):
                raise Busy(
                    "The list of backups changed, so Sift didn't delete anything. Check the list"
                    " again."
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
        freed = 0
        for entry in stale:
            taken = await asyncio.to_thread(_taken_at, entry)
            freed += await asyncio.to_thread(_size_or_none, entry)
            await asyncio.to_thread(_let_go, entry)
            async with self._db.write() as connection:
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
        from sift.kernel.db_repair import outlived_set_asides

        library = await self.library_mark()
        try:
            listed = await asyncio.to_thread(_listing, folder)
        except OSError as unread:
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

    async def folder_now(self) -> Path | None:
        try:
            return await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        except DestinationRefused:
            return None

    async def unmarked(self) -> list[UnmarkedBackup]:
        folder = await self.folder_now()
        if folder is None:
            return []
        return await asyncio.to_thread(_unmarked_in, folder, await self.library_mark())

    async def recycles(self) -> bool:
        try:
            folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        except DestinationRefused:
            return False
        return await asyncio.to_thread(recycle.has_recycle_bin, folder)

    async def left_alone_file(self, name: str) -> Path:
        listed = {one.name for one in await self.unmarked()}
        if name not in listed:
            raise NotThere("That backup isn't in the backup folder anymore.")
        folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        return folder / name

    async def delete_unmarked(self, name: str, by: Viewer) -> bool:
        listed = {one.name: one for one in await self.unmarked()}
        chosen = listed.get(name)
        if chosen is None:
            raise NotThere("That backup isn't in the backup folder anymore.")
        folder = await self.resolve_folder(str(await self._read(FOLDER_KEY) or ""))
        entry = folder / chosen.name
        binned = await asyncio.to_thread(recycle.has_recycle_bin, folder)
        if binned:
            try:
                await asyncio.to_thread(recycle.to_recycle_bin, entry)
            except recycle.NoRecycleBin as refused:
                raise NotThere(
                    "Windows couldn't move that backup to the Recycle Bin. Sift didn't delete"
                    " anything."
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
        try:
            await self.resolve_folder(str(chosen or ""))
        except DestinationRefused as refused:
            return str(refused)
        return None

    async def starts_on_its_own(self) -> bool:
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
        if await self.starts_on_its_own():
            await self.resolve_folder(folder)
        values: dict[str, Any] = {FOLDER_KEY: folder, **(figures or {})}
        if every_days is not None:
            values[EVERY_DAYS_KEY] = every_days
        if at is not None:
            values[AT_KEY] = at
        await self._write(actor, values)
        await self._library.release_unused_grants()

    async def staged(self) -> Path:
        staging = self._settings.data_dir / "backup-staging"
        await asyncio.to_thread(os.makedirs, system_path(staging), exist_ok=True)
        return staging / f"{new_id()}{FILENAME_SUFFIX}"

    async def _discard_tree(self, path: Path) -> None:
        await asyncio.to_thread(shutil.rmtree, system_path(path), True)

    async def discard(self, path: Path) -> None:
        await asyncio.to_thread(_let_go, path)

    async def inspect(self, source: Path) -> dict[str, Any]:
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
                "That file isn't a Sift backup. Choose a .zip or .sqlite3 file you saved with"
                " Save a backup."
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
        components = registered_components()
        for name, on_file in sorted(versions.items()):
            known = components.get(name)
            if known is None or on_file > known.version:
                raise BackupTooNew(
                    "This backup is from a newer version of Sift. Update Sift, then restore the"
                    " backup again."
                )

    async def unpack_into(self, source: Path, data_dir: Path, cache_dir: Path) -> dict[str, Any]:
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

        await asyncio.to_thread(shutil.copyfile, system_path(live), system_path(superseded))
        # quirk: SQLite replays a write-ahead log left beside a new file into that file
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
        said_at = await gone_from_hidden.said_never_hidden(self._db)
        if said_at is not None and by is not None:
            await asyncio.to_thread(gone_from_hidden.say_in_a_copy, incoming, said_at, by.id)

    async def _settle(
        self,
        manifest: dict[str, Any],
        by: Viewer | None,
        signed_in: Callable[[], Awaitable[None]] | None,
    ) -> None:
        if signed_in is not None:
            await signed_in()
        await self._record_restored(manifest, by)
        if self._on_restored is not None:
            await self._on_restored()

    async def _record_restored(self, manifest: dict[str, Any], by: Viewer | None) -> None:
        known = by is not None and await self._db.fetch_one(_A_USER_HERE, (by.id,)) is not None
        async with self._db.write() as connection:
            announce(EVERY_ADMIN, About.LIBRARY)
            await record_restored(
                connection,
                manifest,
                Actor.user(by.id) if known and by is not None else Actor.sift(VIA_BACKUP),
            )


async def record_restored(connection: Connection, manifest: dict[str, Any], actor: Actor) -> None:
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


SERVICE: Part[BackupService] = Part("backup")
