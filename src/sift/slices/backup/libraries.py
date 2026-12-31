# SPDX-License-Identifier: AGPL-3.0-or-later
"""Making libraries, and switching the running server from one to another.

Libraries live in a folder the server owns beside the first library's data folder, found again
from inside it by its mark. A switch is a restart, not a reopen: some seventy places read a
library's two folders at start. So the server leaves a note and asks its supervisor to start it
again; with no supervisor a switch is refused. The page names a library by an id, never a path.
"""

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

#: The folder's mark, with the libraries kept outside it; declared in the kernel's config.
#: What fills a new library before it opens: handed the database file and the data folder.
Seed = Callable[[Path, Path], Awaitable[None]]


REGISTRY_FILENAME = LIBRARIES_MARK

#: The note naming the library to start on: `SWITCH_NOTE` in the desktop app's libraries.ts.
HANDOFF_FILENAME = "library-switch.json"

#: The two folders every library holds, the same pair first run makes.
DATA_FOLDER = "data"
CACHE_FOLDER = "cache"

#: The longest a library name may be. A name is a folder, and a folder name is not prose.
MAX_NAME = 64

#: One folder name that reads the same everywhere: no path marks, nothing reserved, no leading dot.
_NAME = re.compile(r"^[^\W_][\w .()'&+-]*$")

#: Windows device names: `nul.txt` is still the device, so the stem is compared.
_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)

#: What a library from a newer Sift is told, at every door: the same sentence the desktop app says.
NEWER_REFUSAL = (
    "That library was last opened by a newer version of Sift than this one. Update Sift, "
    "then open it again. Nothing has been changed."
)


_NO_SUPERVISOR = (
    "This copy of Sift was started by hand, so it can't restart itself on another library. Open "
    "the library the way this copy was started."
)


class LibraryError(Exception):
    """Base for the refusals this feature makes. `status` is the HTTP answer the router gives."""

    status = 409


class NoSupervisor(LibraryError):
    """Nothing would start this process again, so it cannot switch."""


class UnknownLibrary(LibraryError):
    """The id names nothing on the list."""

    status = 404


class BadName(LibraryError):
    """The name is not one folder name."""

    status = 422


class NameTaken(LibraryError):
    """A library by that name is already in the folder."""


class BadPlace(LibraryError):
    """The folder chosen to keep a new library in is not one it can be made in."""

    status = 422


class NotALibrary(LibraryError):
    """The file or folder is not a Sift library this build can open."""

    status = 422


class NeedsUpgrade(LibraryError):
    """The library is behind this build, and opening it upgrades it. Asked, never assumed."""


class NoRoom(LibraryError):
    """The drive the libraries folder is on has no room for the copy."""


class NotDeletable(LibraryError):
    """This library cannot be deleted from here: it is open, kept elsewhere, or not named right."""


#: The job that makes a duplicate: minutes of copying, so it goes through the queue with progress.
LIBRARY_DUPLICATE = "library_duplicate"

_SIGN_OUT = "DELETE FROM sessions"
_HAS_TABLE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"

#: A copy's waiting work, canceled not deleted: it is about the same files the original keeps.
_CANCEL_UNFINISHED = (
    "UPDATE jobs SET state = 'canceled', note = ?, updated_at = ? "
    "WHERE state IN ('queued', 'running', 'blocked', 'paused')"
)
DUPLICATED_NOTE = "Canceled in the copy when this library was duplicated."
COPIED_NOTE = "Canceled when this library was created from a copy of another library."


def sign_everyone_out(database: Path) -> None:
    """Remove every sign-in from a database becoming a library of its own, if it has the table."""
    if fetch_blocking(database, _HAS_TABLE, ("sessions",)):
        execute_blocking(database, _SIGN_OUT)


def cancel_unfinished(database: Path, *, now: int, note: str) -> None:
    """Cancel every job a copied database still had waiting or running. Blocking."""
    if fetch_blocking(database, _HAS_TABLE, ("jobs",)):
        execute_blocking(database, _CANCEL_UNFINISHED, (note, now))


def make_its_own_library(database: Path, *, now: int, note: str) -> None:
    """Take a copied database's sign-ins and waiting work out, before the new library opens."""
    sign_everyone_out(database)
    cancel_unfinished(database, now=now, note=note)


#: The note, in the NEW library's data folder: nothing else reads that folder before it opens.
ORIGIN_FILENAME = "library-origin.json"

#: What the note says the library was made from: a backup archive, or a Sift database file.
FROM_BACKUP = "backup"
FROM_DATABASE_FILE = "database_file"

#: The longest file name a line keeps. A name is a label; anything longer is not one somebody typed.
_MOST_NAME = 255

#: Characters a file name on a line never carries: the controls, which draw as nothing or as noise.
_CONTROLS = re.compile(r"[\x00-\x1f\x7f]")


def file_name_said(chosen: str | None) -> str | None:
    """The chosen file's name as a line may say it (its last part, cleaned, short), or None."""
    if not chosen:
        return None
    last = re.split(r"[\\/]", chosen)[-1]
    cleaned = _CONTROLS.sub("", last).strip()[:_MOST_NAME]
    return cleaned or None


def _origin_from_backup(manifest: dict[str, Any]) -> dict[str, Any]:
    """The note for a library unpacked from a backup: what `record_restored` says it with."""
    return {
        "from": FROM_BACKUP,
        "created_at": int(manifest["created_at"]),
        "app_version": str(manifest["app_version"]),
        "carried": [str(one) for one in manifest["carried"]],
    }


def _origin_from_file(name: str | None) -> dict[str, Any]:
    """The note for a library made from a Sift database file, by the name it was chosen under."""
    return {"from": FROM_DATABASE_FILE, "name": name}


def leave_origin_note(data_dir: Path, name: str | None) -> None:
    """Leave the note a library made from a database file reads at its first start."""
    _write_json(data_dir / ORIGIN_FILENAME, _origin_from_file(name))


def _let_go(note: Path) -> None:
    """Remove a note of Sift's own, where it is still there. Blocking."""
    with suppress(FileNotFoundError):
        os.unlink(system_path(note))  # nosemgrep: sift-no-file-removal-outside-delete-trash


def _read_origin(note: Path) -> dict[str, Any] | None:
    """The note as written, or None where it cannot be read as one. Blocking."""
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
    """The line, on the caller's connection, as the task's act (`VIA_BACKUP`)."""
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
    """One library the server knows of. `id` is what the page names it by."""

    id: str
    name: str
    data_dir: Path
    cache_dir: Path
    in_folder: bool


def library_id(data_dir: Path) -> str:
    """An opaque, case-folded digest of a library's path: it can only match a fresh listing."""
    spelled = os.path.normcase(os.path.abspath(data_dir))
    return hashlib.sha256(spelled.encode("utf-8")).hexdigest()[:20]


def check_name(name: str) -> str:
    """The name as a folder name, or BadName. Trimmed; nothing else is changed."""
    trimmed = name.strip()
    if not trimmed or len(trimmed) > MAX_NAME:
        raise BadName(f"Give the library a name of 1 to {MAX_NAME} characters.")
    if not _NAME.match(trimmed) or trimmed.endswith("."):
        raise BadName(
            "Use letters, numbers and spaces for the name, starting with a letter or a number."
        )
    if trimmed.split(".")[0].strip().lower() in _RESERVED:
        raise BadName("That name is reserved by Windows. Choose another.")
    return trimmed


def _name_for(data_dir: Path) -> str:
    """What to call a library kept elsewhere: the folder holding its data folder, as the app does."""
    holding = data_dir.parent
    return holding.name or str(holding)


def _same(a: Path, b: Path) -> bool:
    return library_id(a) == library_id(b)


def _read_registry(folder: Path) -> list[dict[str, str]]:
    """The libraries kept elsewhere, as written. Blocking. A damaged file lists nothing."""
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
    """Write a small JSON file whole or not at all. Blocking. See `kernel.whole_file`."""
    write_json_whole(target, value)


def _read_opening(folder: Path) -> dict[str, str] | None:
    """The library chosen to open when Sift starts, as written, or None. Blocking."""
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


#: `OPENS_AT_START` in the desktop app's libraries.ts, read before it starts a backend.
OPENS_AT_START = "opens_at_start"

#: Leave the library that opens at start as the mark has it.
_KEEP = object()


def _mark(folder: Path, elsewhere: list[dict[str, str]], opening: object = _KEEP) -> None:
    """Make the folder if missing and write its mark with this list; `opening` as given."""
    os.makedirs(system_path(folder), exist_ok=True)
    chosen = _read_opening(folder) if opening is _KEEP else opening
    written: dict[str, Any] = {"format": 1, "elsewhere": elsewhere}
    if chosen is not None:
        written[OPENS_AT_START] = chosen
    _write_json(folder / REGISTRY_FILENAME, written)


def _inside_a_library(folder: Path, known: list[Library]) -> bool:
    """Whether a folder is in, or is, one of these libraries' own folders. Blocking."""
    spelled = real_path(folder)
    owned = (one for library in known for one in (library.data_dir, library.cache_dir))
    return any(spelled.is_relative_to(real_path(one)) for one in owned)


def _members(folder: Path) -> list[Path]:
    """The library folders in the libraries folder: every one holding a data folder. Blocking."""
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


#: An admin making a library, as the new library's one user. See `LibrariesService.create`.
_READ_MAKER = (
    "SELECT id, username, password_hash, pin_hash, mk_wrapped, mk_nonce, mk_kdf_salt, created_at "
    "FROM users WHERE id = ? AND role = 'admin'"
)
_WRITE_MAKER = (
    "INSERT INTO users (id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, "
    "mk_kdf_salt, created_at) VALUES (?, ?, ?, ?, 'admin', ?, ?, ?, ?)"
)


def _write_maker(database: Path, row: tuple[Any, ...]) -> None:
    """Put the maker's row into a new library's database. Blocking."""
    execute_blocking(database, _WRITE_MAKER, row)


class LibrariesService:
    """The list, making one, and asking to be started on another. One per application."""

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
        # The Duplicate form's folders, listed off the event loop as it asks: the cache has many.
        self._listed: list[Folder] = []
        self._sizes = CarriedSizes(lambda: self._listed, database, backup.now)

    @property
    def folder(self) -> Path:
        return libraries_folder(self._settings.data_dir)

    async def folder_shown(self) -> str:
        """The libraries folder for the screen, found off the event loop: it reads small files."""
        return str(await asyncio.to_thread(libraries_folder, self._settings.data_dir))

    def can_switch(self) -> bool:
        """Whether anything would start this process again. Asked before anything is made."""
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
        """Every library, the running one first. Blocking: it reads the folder."""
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
        """The list for the screen, each with what its database says about itself."""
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
                    # Why it can't be read, where its database can say.
                    "detail": (
                        report.detail if index != 0 and report.verdict == VERDICT_UNREADABLE else ""
                    ),
                    "opens_at_start": one.id == opens,
                }
            )
        return answer

    async def name_of(self, library: str) -> str | None:
        """The name a library on the list goes by, or None where the list has no such id."""
        known = await asyncio.to_thread(self._known)
        return next((one.name for one in known if one.id == library), None)

    async def brought_forward(self, library: str) -> bool:
        """Whether a library on the list was last opened by an older Sift, so its next start checks
        it and brings it forward. Reads only."""
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            return False
        report = await asyncio.to_thread(inspect_database, chosen.data_dir / DATABASE_FILENAME)
        return report.verdict == VERDICT_OLDER

    async def open(self, library: str, *, upgrade: bool = False) -> bool:
        """Ask to be started on a library from the list; False when it is the one running."""
        async with self._backup.exclusively(SWITCHING):
            return await self._open(library, upgrade=upgrade)

    async def _open(self, library: str, *, upgrade: bool) -> bool:
        """`open`, once nothing else runs on the library as a whole; every refusal comes first."""
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            raise UnknownLibrary(
                "That library is no longer on the list. Reload the page to see the current list."
            )
        if chosen is known[0]:
            return False
        self._require_supervisor()

        database = chosen.data_dir / DATABASE_FILENAME
        report = await asyncio.to_thread(inspect_database, database)
        if report.verdict == VERDICT_EMPTY:
            raise NotALibrary(
                "Sift can't find that library any more. If the library is on another drive or a "
                "share, check that the drive or share is connected."
            )
        if report.verdict == VERDICT_NEWER:
            raise NotALibrary(NEWER_REFUSAL)
        if report.verdict not in (VERDICT_CURRENT, VERDICT_OLDER):
            raise NotALibrary(
                report.detail
                or "There's no library in that folder that this copy of Sift can read."
            )
        if not await asyncio.to_thread(is_writable, chosen.data_dir):
            raise NotALibrary(
                "Sift can't write to that library's folder, so Sift can't open the library."
            )
        if report.verdict == VERDICT_OLDER:
            if not upgrade:
                raise NeedsUpgrade(
                    "That library was last opened by an older Sift. Opening the library here "
                    "upgrades it in one direction, and Sift saves a backup copy first."
                )
            # A backup copy that could not be made is a refusal: the screen promises a way back.
            try:
                copy = await asyncio.to_thread(copy_database_aside, database)
            except (OSError, DatabaseError) as failed:
                raise NotALibrary(
                    "Sift couldn't save a backup copy of that library, so the library wasn't "
                    "opened."
                ) from failed
            log.info("libraries.backed_up", copy=str(copy))

        await self._switch(chosen)
        return True

    async def create(
        self, name: str, actor: Viewer, *, seed: Seed | None = None, place: str | None = None
    ) -> Library:
        """Make an empty library and switch to it, refused while other library work runs. `place`
        is the folder to keep it in; none is the libraries folder."""
        async with self._backup.exclusively(SWITCHING):
            return await self._create(name, actor, seed=seed, place=place)

    async def _create(
        self, name: str, actor: Viewer, *, seed: Seed | None = None, place: str | None = None
    ) -> Library:
        """Make an empty library with its maker as its admin, so nobody else claims it first."""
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
            # A seed fills the new library before it opens; one that fails takes it with it.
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
        """Make a library from an uploaded file and switch to it; `chosen` is the file's name."""
        async with self._backup.exclusively(SWITCHING):
            return await self._import_file(source, name, chosen)

    async def _import_file(self, source: Path, name: str, chosen: str | None = None) -> Library:
        """Make a library from an uploaded backup or database, signed out with nothing waiting."""
        self._require_supervisor()
        # Judged first: a refused file leaves nothing behind.
        archive = await asyncio.to_thread(is_backup_archive, source)
        if not archive:
            report = await asyncio.to_thread(inspect_database, source)
            if report.verdict == VERDICT_NEWER:
                raise NotALibrary(NEWER_REFUSAL)
            if report.verdict not in (VERDICT_CURRENT, VERDICT_OLDER):
                # The reading's own sentence: one too old to bring forward is still Sift's.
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
        """The folders a duplicate copies: what a backup carries, and remade pictures if asked."""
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
        """The folders a duplicate copies, by where they are. Blocking: it lists the cache."""
        copied = self._copied_folders(self.folder / "measure", pictures=pictures)
        return [Folder(str(one.source), one.source) for one in copied]

    async def duplicate_plan(self) -> dict[str, Any]:
        """What the Duplicate form says first. Never walks: a size is None until the walk has it."""
        self._listed = await asyncio.to_thread(self._sized)
        self._sizes.ask()
        # Before the figures: a walk that ends while they are read is still said, so the form
        # asks once more instead of resting on sizes it never got.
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
        """Queue a duplicate, having refused whatever can be without a walk. The job measures the
        room afresh before it copies; here only sizes already known and complete can refuse."""
        root = await self._free_root(name)
        refusal = self._backup.refusal_while_busy()
        if refusal is not None:
            raise Busy(refusal)
        for state in (JobState.QUEUED, JobState.RUNNING):
            waiting = await queue.list(job_type=LIBRARY_DUPLICATE, state=state, limit=1)
            if waiting.total:
                raise Busy(
                    "This library is already being duplicated. Try again when the copy has "
                    "finished."
                )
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
        """The job: copy the running library into a new one; you stay on this one."""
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
            # A consistent snapshot, without this library's sign-ins and unfinished work.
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
            # Nothing half-made is left in the list: a library is either whole or not there.
            await asyncio.to_thread(shutil.rmtree, system_path(root), True)
            raise
        await context.set_progress(1.0)
        await context.set_note(f"{root.name} is ready to open from the list whenever you want.")
        log.info("libraries.duplicated", pictures=pictures, files=len(files), size_bytes=done)

    async def choose_opening(self, library: str | None) -> None:
        """Say which library opens when Sift starts, or None for whichever was open last."""
        if library is None:
            chosen = None
        else:
            known = await asyncio.to_thread(self._known)
            found = next((one for one in known if one.id == library), None)
            if found is None:
                raise UnknownLibrary(
                    "That library is no longer on the list. Reload the page to see the "
                    "current list."
                )
            chosen = {"data_dir": str(found.data_dir), "cache_dir": str(found.cache_dir)}

        def write() -> None:
            self._ensure_folder()
            _mark(self.folder, _read_registry(self.folder), chosen)

        await asyncio.to_thread(write)
        log.info("libraries.opening_chosen", chosen=chosen is not None)

    async def delete(
        self, library: str, typed: str, *, recycle: Callable[[Path], None] = to_recycle_bin
    ) -> None:
        """Move a library in the libraries folder to the Recycle Bin, by its id and typed name."""
        async with self._backup.exclusively(DELETING):
            known = await asyncio.to_thread(self._known)
            chosen = next((one for one in known if one.id == library), None)
            if chosen is None:
                raise UnknownLibrary(
                    "That library is no longer on the list. Reload the page to see the "
                    "current list."
                )
            if chosen is known[0]:
                raise NotDeletable(
                    "Sift can't delete the library it has open. Open another library first."
                )
            if not chosen.in_folder:
                raise NotDeletable(
                    "That library is outside Sift's libraries folder, so Sift won't delete it. "
                    "Remove the library from the list instead."
                )
            if typed.strip() != chosen.name:
                raise NotDeletable(f"Type {chosen.name} exactly to delete it.")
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
        """Take a library kept elsewhere off the list, leaving its folder exactly as it is."""
        known = await asyncio.to_thread(self._known)
        chosen = next((one for one in known if one.id == library), None)
        if chosen is None:
            raise UnknownLibrary(
                "That library is no longer on the list. Reload the page to see the current list."
            )
        if chosen is known[0] or chosen.in_folder:
            raise NotDeletable(
                "You can only remove a library from the list if it's outside Sift's "
                "libraries folder and isn't open."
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
        """The folder a new library takes, proven free. Makes the libraries folder and its mark."""
        root = await (self._free_root(name) if place is None else self._free_place(name, place))
        await asyncio.to_thread(self._ensure_folder)
        return root

    async def _free_place(self, name: str, place: str) -> Path:
        """The folder a library by this name would take inside a chosen folder, proven free."""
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
                "That folder is part of your library, and Sift never keeps its own files there. "
                "Choose a folder outside your libraries."
            )
        if not await asyncio.to_thread(is_writable, folder, making="folder"):
            raise BadPlace(NOT_WRITABLE)
        if any(library.name.lower() == chosen.lower() for library in known):
            raise NameTaken("There's already a library by that name. Choose another.")
        root = folder / chosen
        if await asyncio.to_thread(os.path.exists, system_path(root)):
            raise NameTaken("There's already a folder by that name. Choose another.")
        return root

    def _keep_elsewhere(self, root: Path, data_dir: Path, cache_dir: Path) -> None:
        """List a library made outside the libraries folder, and leave it the way back. Blocking."""
        _write_json(root / LIBRARIES_HOME, {"libraries": str(self.folder)})
        self._remember(data_dir, cache_dir)

    async def _free_root(self, name: str) -> Path:
        """The folder a library by this name would take, proven free. Writes nothing."""
        chosen = check_name(name)
        folder = self.folder
        if any(member.name.lower() == chosen.lower() for member in await self._listing(folder)):
            raise NameTaken("There's already a library by that name. Choose another.")
        root = folder / chosen
        if await asyncio.to_thread(os.path.exists, system_path(root)):
            raise NameTaken("There's already a folder by that name. Choose another.")
        return root

    @staticmethod
    async def _listing(folder: Path) -> list[Path]:
        def read() -> list[Path]:
            if not os.path.isdir(system_path(folder)):
                return []
            return [one for one, _entry in listed(folder)]

        return await asyncio.to_thread(read)

    def _ensure_folder(self) -> None:
        """The libraries folder with its mark, keeping whatever list it already holds. Blocking."""
        folder = self.folder
        if not os.path.isfile(system_path(folder / REGISTRY_FILENAME)):
            _mark(folder, _read_registry(folder))

    def _remember_current(self) -> None:
        """List the running library when kept elsewhere, so the way back is reachable. Blocking."""
        current = self._current()
        if not current.in_folder:
            self._remember(current.data_dir, current.cache_dir)

    def _remember(self, data_dir: Path, cache_dir: Path) -> None:
        """List a library kept elsewhere on the mark, once. Blocking."""
        folder = self.folder
        elsewhere = _read_registry(folder)
        if not any(_same(Path(one["data_dir"]), data_dir) for one in elsewhere):
            elsewhere.append({"data_dir": str(data_dir), "cache_dir": str(cache_dir)})
        _mark(folder, elsewhere)

    async def _switch(self, target: Library) -> None:
        """Leave the note and ask to be started again. The note goes if the ask is refused."""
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
        """Write an imported library's origin as its first History line, then drop the note."""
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
        """Remove a switch note nothing acted on, which the next restart would otherwise follow."""
        note = self._settings.data_dir / HANDOFF_FILENAME
        if await asyncio.to_thread(os.path.exists, system_path(note)):
            await asyncio.to_thread(_let_go, note)
            log.warning("libraries.stale_switch_note_removed")


def _no_room(need: int) -> str:
    """The refusal for a drive without room, with the size in the unit somebody reads."""
    return (
        "There isn't enough free space for the copy, which needs about "
        f"{size_said(need + ROOM_TO_SPARE)} on the drive your libraries are on. Free some space, "
        "or leave out the pictures Sift generated."
    )


def register_library_handlers(libraries: LibrariesService) -> None:
    """Claim the duplicate job type. Called once, at boot, beside the other handlers."""

    async def handle(context: JobContext) -> None:
        await libraries.run_duplicate(context)

    register_handler(LIBRARY_DUPLICATE, handle, name="Duplicating library", alone=True)


#: Making libraries and switching between them.
LIBRARIES: Part[LibrariesService] = Part("libraries")
