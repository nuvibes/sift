# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sift.kernel import lifecycle
from sift.kernel.access import Viewer
from sift.kernel.config import LIBRARIES_HOME, LIBRARIES_MARK, Settings, libraries_folder
from sift.kernel.db import (
    DATABASE_FILENAME,
    VERDICT_CURRENT,
    VERDICT_EMPTY,
    VERDICT_NEWER,
    VERDICT_OLDER,
    VERDICT_UNREADABLE,
    Connection,
    Database,
    DatabaseError,
    adopt_database,
    copy_database_aside,
    execute_blocking,
    fetch_blocking,
    inspect_database,
)
from sift.kernel.jobs import (
    JobCanceled,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.long_paths import listed, read_bytes, real_path, system_path
from sift.kernel.paths import is_writable
from sift.kernel.refused import Answered
from sift.kernel.sizes import size_said
from sift.kernel.vocabulary import VIA_BACKUP
from sift.kernel.vocabulary import Subject as LedgerSubject
from sift.kernel.whole_file import write_json_whole
from sift.kernel.wiring import Part
from sift.slices.backup.copying import (
    _COPY_BATCH,
    _IN_FLIGHT,
    _IN_FLIGHT_PREFIX,
    CopiedFolder,
    _copy_files,
    _database_bytes,
    _walk,
)
from sift.slices.backup.recycle import NoRecycleBin, to_recycle_bin
from sift.slices.backup.service import (
    DELETING,
    DUPLICATING,
    NOT_WRITABLE,
    SWITCHING,
    BackupService,
    Busy,
    carried_in,
    drop_manifest,
    record_restored,
)
from sift.slices.backup.sizes import CarriedSizes, Folder
from sift.slices.backup.unpacking import ROOM_TO_SPARE, is_backup_archive
from sift.slices.backup.unpacking import free_bytes as _free_bytes

log = get_logger(__name__)

Seed = Callable[[Path, Path], Awaitable[None]]


REGISTRY_FILENAME = LIBRARIES_MARK

HANDOFF_FILENAME = "library-switch.json"

DATA_FOLDER = "data"
CACHE_FOLDER = "cache"

MAX_NAME = 64

_NAME = re.compile(r"^[^\W_][\w .()'&+-]*$")

# quirk: Windows takes nul.txt as the device nul, whatever the extension
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)

NEWER_REFUSAL = (
    "That library is from a newer version of Sift. Update Sift, then open the library again."
)


_NO_SUPERVISOR = (
    "Sift can't restart itself with another library because you started it manually."
    " Open the library the same way you started Sift."
)


class LibraryError(Answered):
    status = 409


class NoSupervisor(LibraryError):
    pass


class UnknownLibrary(LibraryError):
    status = 404


class BadName(LibraryError):
    status = 422


class NameTaken(LibraryError):
    pass


class BadPlace(LibraryError):
    status = 422


class NotALibrary(LibraryError):
    status = 422


class NeedsUpgrade(LibraryError):
    pass


class NoRoom(LibraryError):
    pass


class NotDeletable(LibraryError):
    pass


LIBRARY_DUPLICATE = "library_duplicate"

_SIGN_OUT = "DELETE FROM sessions"
_HAS_TABLE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"

_CANCEL_UNFINISHED = (
    "UPDATE jobs SET state = 'canceled', note = ?, updated_at = ? "
    "WHERE state IN ('queued', 'running', 'blocked', 'paused')"
)
DUPLICATED_NOTE = "Canceled in the copy when you duplicated this library."
COPIED_NOTE = "Canceled when you created this library from a copy of another one."


def sign_everyone_out(database: Path) -> None:
    if fetch_blocking(database, _HAS_TABLE, ("sessions",)):
        execute_blocking(database, _SIGN_OUT)


def cancel_unfinished(database: Path, *, now: int, note: str) -> None:
    if fetch_blocking(database, _HAS_TABLE, ("jobs",)):
        execute_blocking(database, _CANCEL_UNFINISHED, (note, now))


def make_its_own_library(database: Path, *, now: int, note: str) -> None:
    sign_everyone_out(database)
    cancel_unfinished(database, now=now, note=note)


ORIGIN_FILENAME = "library-origin.json"

FROM_BACKUP = "backup"
FROM_DATABASE_FILE = "database_file"

_MOST_NAME = 255

_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


def file_name_said(chosen: str | None) -> str | None:
    if not chosen:
        return None
    last = re.split(r"[\\/]", chosen)[-1]
    cleaned = _CONTROLS.sub("", last).strip()[:_MOST_NAME]
    return cleaned or None


def _origin_from_backup(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "from": FROM_BACKUP,
        "created_at": int(manifest["created_at"]),
        "app_version": str(manifest["app_version"]),
        "carried": [str(one) for one in manifest["carried"]],
    }


def _origin_from_file(name: str | None) -> dict[str, Any]:
    return {"from": FROM_DATABASE_FILE, "name": name}


def leave_origin_note(data_dir: Path, name: str | None) -> None:
    _write_json(data_dir / ORIGIN_FILENAME, _origin_from_file(name))


def _let_go(note: Path) -> None:
    with suppress(FileNotFoundError):
        os.unlink(system_path(note))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _read_origin(note: Path) -> dict[str, Any] | None:
    try:
        written = json.loads(read_bytes(note))
    except (OSError, ValueError):
        return None
    if not isinstance(written, dict):
        return None
    if written.get("from") == FROM_BACKUP:
        carried = written.get("carried")
        if (
            isinstance(written.get("created_at"), int)
            and isinstance(written.get("app_version"), str)
            and isinstance(carried, list)
            and all(isinstance(one, str) for one in carried)
        ):
            return written
        return None
    if written.get("from") == FROM_DATABASE_FILE:
        name = written.get("name")
        return written if name is None or isinstance(name, str) else None
    return None


async def _record_origin(connection: Connection, origin: dict[str, Any]) -> None:
    actor = Actor.sift(VIA_BACKUP)
    if origin["from"] == FROM_BACKUP:
        await record_restored(connection, origin, actor)
        return
    name = origin.get("name")
    await record_event(
        connection,
        actor=actor,
        verb="adopted",
        subject=LedgerSubject(
            kind="database_file",
            id=name or "",
            name=f"the database file {name}" if name else "a database file",
        ),
    )


@dataclass(frozen=True)
class Library:
    id: str
    name: str
    data_dir: Path
    cache_dir: Path
    in_folder: bool


def library_id(data_dir: Path) -> str:
    spelled = os.path.normcase(os.path.abspath(data_dir))
    return hashlib.sha256(spelled.encode("utf-8")).hexdigest()[:20]


def check_name(name: str) -> str:
    trimmed = name.strip()
    if not trimmed or len(trimmed) > MAX_NAME:
        raise BadName(f"Enter a name with 1 to {MAX_NAME} characters.")
    if not _NAME.match(trimmed) or trimmed.endswith("."):
        raise BadName("Use letters, numbers and spaces, and start with a letter or number.")
    if trimmed.split(".")[0].strip().lower() in _RESERVED:
        raise BadName("Windows reserves that name. Choose another one.")
    return trimmed


def _name_for(data_dir: Path) -> str:
    holding = data_dir.parent
    return holding.name or str(holding)


def _same(a: Path, b: Path) -> bool:
    return library_id(a) == library_id(b)


def _read_registry(folder: Path) -> list[dict[str, str]]:
    try:
        written = json.loads(read_bytes(folder / REGISTRY_FILENAME))
    except (OSError, ValueError):
        return []
    elsewhere = written.get("elsewhere") if isinstance(written, dict) else None
    if not isinstance(elsewhere, list):
        return []
    return [
        {"data_dir": str(one["data_dir"]), "cache_dir": str(one["cache_dir"])}
        for one in elsewhere
        if isinstance(one, dict)
        and isinstance(one.get("data_dir"), str)
        and isinstance(one.get("cache_dir"), str)
    ]


def _write_json(target: Path, value: Any) -> None:
    write_json_whole(target, value)


def _read_opening(folder: Path) -> dict[str, str] | None:
    try:
        written = json.loads(read_bytes(folder / REGISTRY_FILENAME))
    except (OSError, ValueError):
        return None
    opening = written.get(OPENS_AT_START) if isinstance(written, dict) else None
    if (
        isinstance(opening, dict)
        and isinstance(opening.get("data_dir"), str)
        and isinstance(opening.get("cache_dir"), str)
    ):
        return {"data_dir": opening["data_dir"], "cache_dir": opening["cache_dir"]}
    return None


OPENS_AT_START = "opens_at_start"

_KEEP = object()


def _mark(folder: Path, elsewhere: list[dict[str, str]], opening: object = _KEEP) -> None:
    os.makedirs(system_path(folder), exist_ok=True)
    chosen = _read_opening(folder) if opening is _KEEP else opening
    written: dict[str, Any] = {"format": 1, "elsewhere": elsewhere}
    if chosen is not None:
        written[OPENS_AT_START] = chosen
    _write_json(folder / REGISTRY_FILENAME, written)


def _inside_a_library(folder: Path, known: list[Library]) -> bool:
    spelled = real_path(folder)
    owned = (one for library in known for one in (library.data_dir, library.cache_dir))
    return any(spelled.is_relative_to(real_path(one)) for one in owned)


def _members(folder: Path) -> list[Path]:
    if not os.path.isdir(system_path(folder)):
        return []
    return sorted(
        (
            entry
            for entry, _entry in listed(folder)
            if os.path.isdir(system_path(entry)) and os.path.isdir(system_path(entry / DATA_FOLDER))
        ),
        key=lambda entry: entry.name.lower(),
    )


_READ_MAKER = (
    "SELECT id, username, password_hash, pin_hash, mk_wrapped, mk_nonce, mk_kdf_salt, created_at "
    "FROM users WHERE id = ? AND role = 'admin'"
)
_WRITE_MAKER = (
    "INSERT INTO users (id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, "
    "mk_kdf_salt, created_at) VALUES (?, ?, ?, ?, 'admin', ?, ?, ?, ?)"
)


def _write_maker(database: Path, row: tuple[Any, ...]) -> None:
    execute_blocking(database, _WRITE_MAKER, row)


class LibrariesService:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        backup: BackupService,
        *,
        can_restart: Callable[[], bool] = lifecycle.can_restart,
        ask_to_restart: Callable[[], bool] = lifecycle.ask_to_restart,
    ) -> None:
        self._db = database
        self._settings = settings
        self._backup = backup
        self._can_restart = can_restart
        self._ask_to_restart = ask_to_restart
        self._listed: list[Folder] = []
        self._sizes = CarriedSizes(lambda: self._listed, database, backup.now)

    @property
    def folder(self) -> Path:
        return libraries_folder(self._settings.data_dir)

    async def folder_shown(self) -> str:
        return str(await asyncio.to_thread(libraries_folder, self._settings.data_dir))

    def can_switch(self) -> bool:
        return self._can_restart()

    def _current(self) -> Library:
        data_dir = self._settings.data_dir
        return Library(
            library_id(data_dir),
            data_dir.parent.name if self._in_folder(data_dir) else _name_for(data_dir),
            data_dir,
            self._settings.cache_dir,
            self._in_folder(data_dir),
        )

    def _in_folder(self, data_dir: Path) -> bool:
        return _same(data_dir.parent.parent, self.folder) and data_dir.name == DATA_FOLDER

    def _known(self) -> list[Library]:
        current = self._current()
        found = [current]
        for member in _members(self.folder):
            data_dir = member / DATA_FOLDER
            if not _same(data_dir, current.data_dir):
                found.append(
                    Library(
                        library_id(data_dir), member.name, data_dir, member / CACHE_FOLDER, True
                    )
                )
        for one in _read_registry(self.folder):
            data_dir = Path(one["data_dir"])
            if not any(_same(data_dir, seen.data_dir) for seen in found):
                found.append(
                    Library(
                        library_id(data_dir),
                        _name_for(data_dir),
                        data_dir,
                        Path(one["cache_dir"]),
                        False,
                    )
                )
        return found

    async def listed(self) -> list[dict[str, Any]]:
        known = await asyncio.to_thread(self._known)
        opening = await asyncio.to_thread(lambda: _read_opening(self.folder))
        opens = library_id(Path(opening["data_dir"])) if opening is not None else None
        answer: list[dict[str, Any]] = []
        for index, one in enumerate(known):
            report = await asyncio.to_thread(inspect_database, one.data_dir / DATABASE_FILENAME)
            answer.append(
                {
                    "id": one.id,
                    "name": one.name,
                    "data_dir": str(one.data_dir),
                    "in_folder": one.in_folder,
                    "current": index == 0,
                    "verdict": VERDICT_CURRENT if index == 0 else report.verdict,
                    "detail": (
                        report.detail if index != 0 and report.verdict == VERDICT_UNREADABLE else ""
                    ),
                    "opens_at_start": one.id == opens,
                }
            )
        return answer

    async def name_of(self, library: str) -> str | None:
        known = await asyncio.to_thread(self._known)
        return next((one.name for one in known if one.id == library), None)

    async def brought_forward(self, library: str) -> bool:
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            return False
        report = await asyncio.to_thread(inspect_database, chosen.data_dir / DATABASE_FILENAME)
        return report.verdict == VERDICT_OLDER

    async def open(self, library: str, *, upgrade: bool = False) -> bool:
        async with self._backup.exclusively(SWITCHING):
            return await self._open(library, upgrade=upgrade)

    async def _open(self, library: str, *, upgrade: bool) -> bool:
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            raise UnknownLibrary("That library isn't on the list anymore. Reload the page.")
        if chosen is known[0]:
            return False
        self._require_supervisor()

        database = chosen.data_dir / DATABASE_FILENAME
        report = await asyncio.to_thread(inspect_database, database)
        if report.verdict == VERDICT_EMPTY:
            raise NotALibrary(
                "Sift can't find that library. If it's on another drive or a network share, check"
                " that it's connected."
            )
        if report.verdict == VERDICT_NEWER:
            raise NotALibrary(NEWER_REFUSAL)
        if report.verdict not in (VERDICT_CURRENT, VERDICT_OLDER):
            raise NotALibrary(
                report.detail
                or "That folder doesn't contain a library this version of Sift can open."
            )
        if not await asyncio.to_thread(is_writable, chosen.data_dir):
            raise NotALibrary(
                "Sift doesn't have permission to change files in that library's folder, so it"
                " can't open the library."
            )
        if report.verdict == VERDICT_OLDER:
            if not upgrade:
                raise NeedsUpgrade(
                    "That library is from an older version of Sift. Opening it here upgrades it"
                    " permanently. Sift saves a backup first."
                )
            try:
                copy = await asyncio.to_thread(copy_database_aside, database)
            except (OSError, DatabaseError) as failed:
                raise NotALibrary(
                    "Sift didn't open that library, because it couldn't save a backup first."
                ) from failed
            log.info("libraries.backed_up", copy=str(copy))

        await self._switch(chosen)
        return True

    async def create(
        self, name: str, actor: Viewer, *, seed: Seed | None = None, place: str | None = None
    ) -> Library:
        async with self._backup.exclusively(SWITCHING):
            return await self._create(name, actor, seed=seed, place=place)

    async def _create(
        self, name: str, actor: Viewer, *, seed: Seed | None = None, place: str | None = None
    ) -> Library:
        self._require_supervisor()
        found = await self._db.fetch_one(_READ_MAKER, (actor.id,))
        if found is None:
            raise NotALibrary("Only an admin of this library can create another.")
        maker = tuple(found)
        root = await self._claim(name, place)
        in_folder = _same(root.parent, self.folder)
        data_dir, cache_dir = root / DATA_FOLDER, root / CACHE_FOLDER
        try:
            await asyncio.to_thread(os.makedirs, system_path(data_dir))
            await asyncio.to_thread(os.makedirs, system_path(cache_dir))
            fresh = Database(data_dir / DATABASE_FILENAME, readers=1)
            await fresh.connect()
            try:
                await fresh.initialize_schema()
            finally:
                await fresh.close()
            await asyncio.to_thread(_write_maker, data_dir / DATABASE_FILENAME, maker)
            if seed is not None:
                await seed(data_dir / DATABASE_FILENAME, data_dir)
            if not in_folder:
                await asyncio.to_thread(self._keep_elsewhere, root, data_dir, cache_dir)
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, system_path(root), True)
            raise
        made = Library(library_id(data_dir), root.name, data_dir, cache_dir, in_folder)
        log.info("libraries.created", in_folder=in_folder)
        await self._switch(made)
        return made

    async def import_file(self, source: Path, name: str, *, chosen: str | None = None) -> Library:
        async with self._backup.exclusively(SWITCHING):
            return await self._import_file(source, name, chosen)

    async def _import_file(self, source: Path, name: str, chosen: str | None = None) -> Library:
        self._require_supervisor()
        archive = await asyncio.to_thread(is_backup_archive, source)
        if not archive:
            report = await asyncio.to_thread(inspect_database, source)
            if report.verdict == VERDICT_NEWER:
                raise NotALibrary(NEWER_REFUSAL)
            if report.verdict not in (VERDICT_CURRENT, VERDICT_OLDER):
                raise NotALibrary(
                    report.detail or "That file isn't a Sift library or a Sift backup."
                )
        root = await self._claim(name)
        data_dir, cache_dir = root / DATA_FOLDER, root / CACHE_FOLDER
        try:
            await asyncio.to_thread(os.makedirs, system_path(cache_dir))
            if archive:
                manifest = await self._backup.unpack_into(source, data_dir, cache_dir)
                origin = _origin_from_backup(manifest)
            else:
                database = await asyncio.to_thread(adopt_database, source, data_dir)
                await asyncio.to_thread(drop_manifest, database)
                origin = _origin_from_file(file_name_said(chosen))
            await asyncio.to_thread(
                make_its_own_library,
                data_dir / DATABASE_FILENAME,
                now=int(time.time()),
                note=COPIED_NOTE,
            )
            await asyncio.to_thread(_write_json, data_dir / ORIGIN_FILENAME, origin)
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, system_path(root), True)
            raise
        made = Library(library_id(data_dir), root.name, data_dir, cache_dir, True)
        log.info("libraries.imported")
        await self._switch(made)
        return made

    def _copied_folders(self, root: Path, *, pictures: bool) -> list[CopiedFolder]:
        data, cache = self._settings.data_dir, self._settings.cache_dir
        mine = carried_in(data, cache)
        theirs = carried_in(root / DATA_FOLDER, root / CACHE_FOLDER)
        folders = [
            CopiedFolder(one.path, into.path)
            for one, into in zip(mine, theirs, strict=True)
            if one.always
        ]
        if not pictures:
            return folders
        taken = {one.path for one in mine if one.always}
        for here, there in (
            (data / "faces", root / DATA_FOLDER / "faces"),
            (cache, root / CACHE_FOLDER),
        ):
            if not os.path.isdir(system_path(here)):
                continue
            for child in sorted((one for one, _entry in listed(here)), key=lambda one: one.name):
                if (
                    not os.path.isdir(system_path(child))
                    or child in taken
                    or child.name == "models"
                    or child.name in _IN_FLIGHT
                    or child.name.startswith(_IN_FLIGHT_PREFIX)
                ):
                    continue
                folders.append(CopiedFolder(child, there / child.name))
        return folders

    def _sized(self, *, pictures: bool = True) -> list[Folder]:
        copied = self._copied_folders(self.folder / "measure", pictures=pictures)
        return [Folder(str(one.source), one.source) for one in copied]

    async def duplicate_plan(self) -> dict[str, Any]:
        self._listed = await asyncio.to_thread(self._sized)
        self._sizes.ask()
        measuring = self._sizes.measuring
        records = self._sizes.total(await asyncio.to_thread(self._sized, pictures=False))
        everything = self._sizes.total(self._listed)
        database = await asyncio.to_thread(_database_bytes, self._db.path)
        pictures = None if everything is None or records is None else everything - records
        return {
            "folder": str(self.folder),
            "refusal": self._backup.refusal_while_busy(),
            "records_bytes": None if records is None else database + records,
            "pictures_bytes": pictures,
            "free_bytes": await asyncio.to_thread(_free_bytes, self.folder),
            "measuring": measuring,
        }

    async def ask_to_duplicate(
        self, name: str, *, pictures: bool, actor: Viewer, queue: JobQueue
    ) -> str:
        root = await self._free_root(name)
        refusal = self._backup.refusal_while_busy()
        if refusal is not None:
            raise Busy(refusal)
        for state in (JobState.QUEUED, JobState.RUNNING):
            waiting = await queue.list(job_type=LIBRARY_DUPLICATE, state=state, limit=1)
            if waiting.total:
                raise Busy("Sift is already duplicating this library. Try again when it's done.")
        known = self._sizes.total(await asyncio.to_thread(self._sized, pictures=pictures))
        if known is not None:
            need = known + await asyncio.to_thread(_database_bytes, self._db.path)
            if await asyncio.to_thread(_free_bytes, self.folder) < need + ROOM_TO_SPARE:
                raise NoRoom(_no_room(need))
        return await queue.enqueue(
            LIBRARY_DUPLICATE,
            {"name": root.name, "pictures": pictures},
            requested_by=actor.id,
        )

    async def run_duplicate(self, context: JobContext) -> None:
        name = str(context.payload.get("name", ""))
        pictures = bool(context.payload.get("pictures", True))
        try:
            async with self._backup.exclusively(DUPLICATING):
                await self._duplicate(context, name, pictures=pictures)
        except (LibraryError, Busy) as refused:
            raise JobFailedPermanently(str(refused)) from refused

    async def _duplicate(self, context: JobContext, name: str, *, pictures: bool) -> None:
        root = await self._claim(name)
        folders = await asyncio.to_thread(self._copied_folders, root, pictures=pictures)

        def listed() -> list[tuple[Path, Path, int]]:
            return [
                (source, one.target / source.relative_to(one.source), size)
                for one in folders
                for source, size in _walk(one.source)
            ]

        files = await asyncio.to_thread(listed)
        live = self._db.path
        total = await asyncio.to_thread(_database_bytes, live) + sum(size for *_, size in files)
        if await asyncio.to_thread(_free_bytes, self.folder) < total + ROOM_TO_SPARE:
            raise NoRoom(_no_room(total))

        data_dir, cache_dir = root / DATA_FOLDER, root / CACHE_FOLDER
        done = 0
        try:
            await asyncio.to_thread(os.makedirs, system_path(data_dir))
            await asyncio.to_thread(os.makedirs, system_path(cache_dir))
            database = data_dir / DATABASE_FILENAME
            await self._backup.snapshot_into(database)
            await asyncio.to_thread(
                make_its_own_library, database, now=int(time.time()), note=DUPLICATED_NOTE
            )
            done = await asyncio.to_thread(_database_bytes, database)
            await context.report_progress(min(done / max(total, 1), 0.99))
            for start in range(0, len(files), _COPY_BATCH):
                if context.called_off():
                    raise JobCanceled
                batch = [
                    (source, target) for source, target, _ in files[start : start + _COPY_BATCH]
                ]
                done += await asyncio.to_thread(_copy_files, batch)
                await context.report_progress(min(done / max(total, 1), 0.99))
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, system_path(root), True)
            raise
        await context.set_progress(1.0)
        await context.set_note(f"{root.name} is ready. You can open it from the list.")
        log.info("libraries.duplicated", pictures=pictures, files=len(files), size_bytes=done)

    async def choose_opening(self, library: str | None) -> None:
        if library is None:
            chosen = None
        else:
            known = await asyncio.to_thread(self._known)
            found = next((one for one in known if one.id == library), None)
            if found is None:
                raise UnknownLibrary("That library isn't on the list anymore. Reload the page.")
            chosen = {"data_dir": str(found.data_dir), "cache_dir": str(found.cache_dir)}

        def write() -> None:
            self._ensure_folder()
            _mark(self.folder, _read_registry(self.folder), chosen)

        await asyncio.to_thread(write)
        log.info("libraries.opening_chosen", chosen=chosen is not None)

    async def delete(
        self, library: str, typed: str, *, recycle: Callable[[Path], None] = to_recycle_bin
    ) -> None:
        async with self._backup.exclusively(DELETING):
            known = await asyncio.to_thread(self._known)
            chosen = next((one for one in known if one.id == library), None)
            if chosen is None:
                raise UnknownLibrary("That library isn't on the list anymore. Reload the page.")
            if chosen is known[0]:
                raise NotDeletable(
                    "You can't delete the library that's open. Open another library first."
                )
            if not chosen.in_folder:
                raise NotDeletable(
                    "Sift can't delete a library outside its own libraries folder. Remove it "
                    "from the"
                    " list instead."
                )
            if typed.strip() != chosen.name:
                raise NotDeletable(f"To delete the library, enter {chosen.name} exactly.")
            root = chosen.data_dir.parent
            try:
                await asyncio.to_thread(recycle, root)
            except NoRecycleBin as refused:
                raise NotDeletable(str(refused)) from refused
            opening = await asyncio.to_thread(_read_opening, self.folder)
            if opening is not None and _same(Path(opening["data_dir"]), chosen.data_dir):
                await self.choose_opening(None)
        log.info("libraries.deleted")

    async def forget(self, library: str) -> None:
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            raise UnknownLibrary("That library isn't on the list anymore. Reload the page.")
        if chosen is known[0] or chosen.in_folder:
            raise NotDeletable(
                "You can only remove a library from the list if it isn't open and is outside"
                " Sift's libraries folder."
            )

        def write() -> None:
            folder = self.folder
            kept = [
                one
                for one in _read_registry(folder)
                if not _same(Path(one["data_dir"]), chosen.data_dir)
            ]
            opening = _read_opening(folder)
            if opening is not None and _same(Path(opening["data_dir"]), chosen.data_dir):
                opening = None
            _mark(folder, kept, opening)

        await asyncio.to_thread(write)
        log.info("libraries.forgotten")

    def _require_supervisor(self) -> None:
        if not self._can_restart():
            raise NoSupervisor(_NO_SUPERVISOR)

    async def _claim(self, name: str, place: str | None = None) -> Path:
        root = await (self._free_root(name) if place is None else self._free_place(name, place))
        await asyncio.to_thread(self._ensure_folder)
        return root

    async def _free_place(self, name: str, place: str) -> Path:
        chosen = check_name(name)
        folder = Path(place)
        if not folder.is_absolute() or not await asyncio.to_thread(
            os.path.isdir, system_path(folder)
        ):
            raise BadPlace("Choose a folder that's on the computer running Sift.")
        if _same(folder, self.folder):
            return await self._free_root(name)
        known = await asyncio.to_thread(self._known)
        if await asyncio.to_thread(_inside_a_library, folder, known):
            raise BadPlace("Choose a folder outside every library's own folders.")
        if await self._backup.in_a_library_folder(await asyncio.to_thread(real_path, folder)):
            raise BadPlace(
                "That folder is part of your library. Choose a folder outside your libraries for"
                " Sift's data."
            )
        if not await asyncio.to_thread(is_writable, folder, making="folder"):
            raise BadPlace(NOT_WRITABLE)
        if any(library.name.lower() == chosen.lower() for library in known):
            raise NameTaken("You already have a library with that name. Choose another one.")
        root = folder / chosen
        if await asyncio.to_thread(os.path.exists, system_path(root)):
            raise NameTaken("A folder with that name already exists. Choose another one.")
        return root

    def _keep_elsewhere(self, root: Path, data_dir: Path, cache_dir: Path) -> None:
        _write_json(root / LIBRARIES_HOME, {"libraries": str(self.folder)})
        self._remember(data_dir, cache_dir)

    async def _free_root(self, name: str) -> Path:
        chosen = check_name(name)
        folder = self.folder
        if any(member.name.lower() == chosen.lower() for member in await self._listing(folder)):
            raise NameTaken("You already have a library with that name. Choose another one.")
        root = folder / chosen
        if await asyncio.to_thread(os.path.exists, system_path(root)):
            raise NameTaken("A folder with that name already exists. Choose another one.")
        return root

    @staticmethod
    async def _listing(folder: Path) -> list[Path]:
        def read() -> list[Path]:
            if not os.path.isdir(system_path(folder)):
                return []
            return [one for one, _entry in listed(folder)]

        return await asyncio.to_thread(read)

    def _ensure_folder(self) -> None:
        folder = self.folder
        if not os.path.isfile(system_path(folder / REGISTRY_FILENAME)):
            _mark(folder, _read_registry(folder))

    def _remember_current(self) -> None:
        current = self._current()
        if not current.in_folder:
            self._remember(current.data_dir, current.cache_dir)

    def _remember(self, data_dir: Path, cache_dir: Path) -> None:
        folder = self.folder
        elsewhere = _read_registry(folder)
        if not any(_same(Path(one["data_dir"]), data_dir) for one in elsewhere):
            elsewhere.append({"data_dir": str(data_dir), "cache_dir": str(cache_dir)})
        _mark(folder, elsewhere)

    async def _switch(self, target: Library) -> None:
        await asyncio.to_thread(self._remember_current)
        note = self._settings.data_dir / HANDOFF_FILENAME
        await asyncio.to_thread(
            _write_json,
            note,
            {"data_dir": str(target.data_dir), "cache_dir": str(target.cache_dir)},
        )
        if not self._ask_to_restart():
            await asyncio.to_thread(_let_go, note)
            raise NoSupervisor(_NO_SUPERVISOR)
        log.info("libraries.switch_asked", in_folder=target.in_folder)

    async def record_origin(self) -> None:
        note = self._settings.data_dir / ORIGIN_FILENAME
        if not await asyncio.to_thread(os.path.exists, system_path(note)):
            return
        origin = await asyncio.to_thread(_read_origin, note)
        if origin is None:
            log.warning("libraries.origin_note_unreadable")
        else:
            async with self._db.write() as connection:
                await _record_origin(connection, origin)
            log.info("libraries.origin_recorded", origin=origin["from"])
        await asyncio.to_thread(_let_go, note)

    async def forget_stale_note(self) -> None:
        note = self._settings.data_dir / HANDOFF_FILENAME
        if await asyncio.to_thread(os.path.exists, system_path(note)):
            await asyncio.to_thread(_let_go, note)
            log.warning("libraries.stale_switch_note_removed")


def _no_room(need: int) -> str:
    return (
        f"The copy needs about {size_said(need + ROOM_TO_SPARE)} of free space on the"
        " drive your libraries are on. Free up disk space, or don't include generated"
        " pictures."
    )


def register_library_handlers(libraries: LibrariesService) -> None:

    async def handle(context: JobContext) -> None:
        await libraries.run_duplicate(context)

    register_handler(LIBRARY_DUPLICATE, handle, name="Duplicating library", alone=True)


LIBRARIES: Part[LibrariesService] = Part("libraries")
