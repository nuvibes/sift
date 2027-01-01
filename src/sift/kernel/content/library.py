# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import (
    About,
    announce,
    announce_arrival,
    telling,
    who_may_see_this_thing,
)
from sift.kernel.config import Settings
from sift.kernel.content.files_in_folders import relink_soon
from sift.kernel.content.identity import Location, check_rel_path, location_from_row
from sift.kernel.db import (
    Connection,
    Database,
    Row,
    after_commit,
    point_read,
    register_schema_invariant,
)
from sift.kernel.forgetting import forget_gone_folders
from sift.kernel.ids import is_id, new_id
from sift.kernel.ledger import ACTOR_USER, Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path
from sift.kernel.paths import Making, Writability, is_writable, mount_is_readonly, writability
from sift.kernel.refused import Answered
from sift.kernel.text import clean_stored_text
from sift.kernel.vocabulary import Subject

if TYPE_CHECKING:
    from sift.kernel.content.relocation import NewTimes

log = get_logger(__name__)

ROOT_REL_PATH = ""

MAX_NAME_LENGTH = 100


class RootKind(StrEnum):
    """Where a root's files live: how presence is asked, not how it is watched; a test pins it."""

    LOCAL = "local"
    NAS = "nas"
    OTHER = "other"


class LibraryError(Answered, ValueError):
    status = 400


class RootOverlap(LibraryError):
    pass


class ReservedPath(LibraryError):
    pass


class NotAFolder(LibraryError):
    pass


class FolderNotAnswering(LibraryError):
    status = 409


class NotWritable(LibraryError):
    pass


class NotAllowed(NotWritable):
    pass


class FolderMissing(NotWritable):
    pass


class FolderSilent(NotWritable):
    pass


@dataclass(frozen=True, slots=True)
class Root:
    id: str
    name: str
    abs_path: str
    kind: RootKind
    created_at: int


@dataclass(frozen=True, slots=True)
class Grant:
    id: str
    abs_path: str
    granted_at: int


@dataclass(frozen=True, slots=True)
class FolderRow:
    id: str
    root_id: str
    parent_id: str | None
    rel_path: str
    name: str
    seen_mtime: float | None = None


def root_from_row(row: Row) -> Root:
    return Root(
        id=row["id"],
        name=row["name"],
        abs_path=row["abs_path"],
        kind=RootKind(row["kind"]),
        created_at=row["created_at"],
    )


GrantUser = Callable[[], Awaitable[Sequence[Path]]]


def grant_from_row(row: Row) -> Grant:
    return Grant(id=row["id"], abs_path=row["abs_path"], granted_at=row["granted_at"])


def folder_from_row(row: Row) -> FolderRow:
    return FolderRow(
        id=row["id"],
        root_id=row["root_id"],
        parent_id=row["parent_id"],
        rel_path=row["rel_path"],
        name=row["name"],
        seen_mtime=row["seen_mtime"],
    )


def overlaps(one: Path, other: Path) -> bool:
    return one == other or one in other.parents or other in one.parents


def named_after(path: PurePath) -> str:
    if path.name:
        return path.name
    drive = path.drive
    if drive.startswith(("\\\\", "//")):
        return drive.replace("/", "\\").rpartition("\\")[2] or str(path)
    return drive or str(path)


def check_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise LibraryError("Enter a name for this folder.")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise LibraryError(f"That name is too long. Use {MAX_NAME_LENGTH} characters or fewer.")
    if "\x00" in cleaned or "\n" in cleaned:
        raise LibraryError("A name can't contain line breaks.")
    return cleaned


def resolve_directory(candidate: Path) -> Path:
    if not candidate.is_absolute():
        raise NotAFolder(
            f"'{candidate}' isn't a full path. Enter the full path, starting with its drive or"
            " network share."
        )
    try:
        resolved = real_path(candidate, strict=True)
    except OSError as exc:
        raise _unanswered(candidate, exc) from exc

    if not os.path.isdir(system_path(resolved)):
        raise NotAFolder(
            f"'{candidate}' is a file, not a folder. Choose the folder that contains it."
        )
    try:
        readable = _may_list(resolved)
    except OSError as exc:
        raise _unanswered(candidate, exc) from exc
    if not readable:
        raise _unanswered(candidate, PermissionError())
    return resolved


def _unanswered(candidate: Path, exc: OSError) -> NotAFolder:
    if isinstance(exc, PermissionError):
        return NotAFolder(
            f"Sift doesn't have permission to open '{candidate}'. Check the folder's permissions."
        )
    return NotAFolder(f"Sift can't find the folder '{candidate}' ({exc.strerror}).")


def _may_list(folder: Path) -> bool:
    if not os.access(system_path(folder), os.R_OK | os.X_OK):
        return False
    try:
        # quirk: os.access says yes for every folder on Windows
        os.scandir(system_path(folder)).close()
    except PermissionError:
        return False
    return True


def check_not_reserved(candidate: Path, settings: Settings) -> None:
    for owned in settings.managed_dirs:
        _check_apart(candidate, owned)


def _check_apart(candidate: Path, owned: Path) -> None:
    try:
        resolved = real_path(owned)
    except OSError:
        return
    if overlaps(candidate, resolved):
        raise ReservedPath(
            "Sift stores its own data in that folder. Choose a folder that only contains your"
            " media."
        )


OWN_FOLDER_SILENT = (
    "Sift can't connect to one of its own folders. Check that its drive is connected,"
    " then try again."
)


async def ask_folder[T](folder: Path, question: Callable[[], T], *, silent: str = "") -> T:
    from sift.kernel.storage_waits import NOT_ANSWERING

    if "\x00" in str(folder):
        raise NotAFolder(
            "Sift can't find that folder. Its path contains a character Windows doesn't allow."
        )
    try:
        return await lanes.ask(folder / "any", question)
    except lanes.StoppedAnswering as stopped:
        raise FolderNotAnswering(silent or NOT_ANSWERING) from stopped


async def usable_directory(candidate: Path, settings: Settings) -> Path:
    resolved = await ask_folder(candidate, partial(resolve_directory, candidate))
    for owned in settings.managed_dirs:
        apart = partial(_check_apart, resolved, owned)
        await ask_folder(owned, apart, silent=OWN_FOLDER_SILENT)
    return resolved


LIBRARY_COST = "Sift can't add, rename or move anything in the folder"


def check_folder_writable(
    candidate: Path, *, so: str = LIBRARY_COST, making: Making = "file"
) -> None:
    if mount_is_readonly(candidate):
        _refuse_absent(writability(candidate))
        raise NotWritable(
            "This folder is read-only. To change files in it, change its permissions in"
            " Windows or on your NAS."
        )
    if not is_writable(candidate, making=making):
        _refuse_absent(writability(candidate))
        raise NotAllowed(
            f"Sift doesn't have permission to change files in this folder, so {so}. Check the"
            " folder's permissions."
        )


def _refuse_absent(found: Writability) -> None:
    if found == "missing":
        raise FolderMissing("Sift can't find this folder. If you moved it, scan its new location.")
    if found == "silent":
        raise FolderSilent(
            "Sift can't connect to this folder's drive. Check that it's connected, then try again."
        )


def _folder_chain(rel_path: str) -> list[str]:
    segments = check_rel_path(rel_path).split("/")
    return ["/".join(segments[: index + 1]) for index in range(len(segments))]


_INSERT_ROOT = """
INSERT INTO library_roots
  (id, name, abs_path, kind, created_at)
VALUES (?, ?, ?, ?, ?)
RETURNING *
"""

_INSERT_GRANT = """
INSERT INTO browse_grants (id, abs_path, granted_at)
VALUES (?, ?, ?)
RETURNING *
"""

_GRANTS = "SELECT * FROM browse_grants ORDER BY abs_path"
_DELETE_GRANT = "DELETE FROM browse_grants WHERE id = ? RETURNING *"

_ROOTS = "SELECT * FROM library_roots ORDER BY id"
_ROOTS_READ = point_read("content.roots", _ROOTS)
_ROOT_BY_ID = "SELECT * FROM library_roots WHERE id = ?"
_DELETE_ROOT = "DELETE FROM library_roots WHERE id = ? RETURNING *"

_LOCATED_UNDER_ROOT = "SELECT DISTINCT asset_id FROM asset_locations WHERE root_id = ?"
_STRAND = """
UPDATE assets SET stranded_at = ?
 WHERE id IN (SELECT value FROM json_each(?))
   AND NOT EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = assets.id)
"""

_SET_ROOT_HIDDEN = """
INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(root_id, user_id) DO UPDATE SET
    hidden     = excluded.hidden,
    hidden_at  = excluded.hidden_at,
    updated_at = excluded.updated_at
"""

_HIDDEN_ROOTS = "SELECT root_id FROM root_user_state WHERE user_id = ? AND hidden = 1"

_REPOINT_ROOT = "UPDATE library_roots SET name = ?, abs_path = ? WHERE id = ? RETURNING *"

_RENAME_ROOT_FOLDER = "UPDATE folders SET name = ? WHERE root_id = ? AND parent_id IS NULL"
_RENAME_ROOT = "UPDATE library_roots SET name = ? WHERE id = ?"


async def keep_whole_places_named(connection: Connection) -> None:
    for row in await connection.execute_fetchall(_ROOTS):
        place = Path(str(row["abs_path"]))
        if place.name or str(row["name"]) == named_after(place):
            continue
        await connection.execute(_RENAME_ROOT, (named_after(place), row["id"]))
        await connection.execute(_RENAME_ROOT_FOLDER, (named_after(place), row["id"]))


register_schema_invariant("library_whole_places_named", keep_whole_places_named)


_INSERT_FOLDER = """
INSERT INTO folders (id, root_id, parent_id, rel_path, name)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(root_id, rel_path) DO UPDATE SET rel_path = excluded.rel_path
RETURNING *
"""

_FOLDER_BY_ID = "SELECT * FROM folders WHERE id = ?"
_FOLDER_AT = "SELECT * FROM folders WHERE root_id = ? AND rel_path = ?"
_FOLDER_IDS_IN_ROOT = "SELECT id FROM folders WHERE root_id = ? ORDER BY rel_path"
_DELETE_FOLDER = "DELETE FROM folders WHERE id = ? RETURNING *"

_STILL_HERE = """
SELECT id FROM library_roots WHERE id IN (SELECT value FROM json_each(:ids))
UNION ALL
SELECT id FROM folders WHERE id IN (SELECT value FROM json_each(:ids))
"""

_LOCATIONS_IN_FOLDER = """
SELECT * FROM asset_locations
 WHERE folder_id = ? AND status = 'present'
"""

_MOVE_FOLDERS = """
UPDATE folders
   SET rel_path = :new || substr(rel_path, :cut)
 WHERE root_id = :root
   AND (rel_path = :old OR substr(rel_path, 1, :prefix_length) = :prefix)
"""

_RENAME_FOLDER = "UPDATE folders SET name = :name, parent_id = :parent WHERE id = :id"

_MOVE_LOCATIONS = """
UPDATE asset_locations
   SET rel_path = :new || substr(rel_path, :cut)
 WHERE root_id = :root
   AND (rel_path = :old OR substr(rel_path, 1, :prefix_length) = :prefix)
"""

_MOVE_ARCHIVE_LOCATIONS = """
UPDATE asset_locations
   SET archive_rel_path = :new || substr(archive_rel_path, :cut)
 WHERE root_id = :root
   AND archive_rel_path IS NOT NULL
   AND (archive_rel_path = :old OR substr(archive_rel_path, 1, :prefix_length) = :prefix)
"""

_MOVE_PHOTO_SETS = """
UPDATE photo_sets
   SET archive_rel_path = :new || substr(archive_rel_path, :cut)
 WHERE archive_root_id = :root
   AND archive_rel_path IS NOT NULL
   AND (archive_rel_path = :old OR substr(archive_rel_path, 1, :prefix_length) = :prefix)
"""

_SET_FOLDER_SEEN_MTIME = "UPDATE folders SET seen_mtime = ? WHERE id = ?"

_FOLDERS_UNDER = """
SELECT * FROM folders
 WHERE root_id = ?
   AND substr(rel_path, 1, ?) = ?
 ORDER BY rel_path
"""

_LOCATIONS_IN_ROOT_AFTER = """
SELECT * FROM asset_locations
 WHERE root_id = ? AND rel_path > ? AND status = 'present'
 ORDER BY rel_path
 LIMIT ?
"""

_LOCATIONS_UNDER_AFTER = """
SELECT * FROM asset_locations
 WHERE root_id = ? AND rel_path > ? AND rel_path < ? AND status = 'present'
 ORDER BY rel_path
 LIMIT ?
"""


_STILL_PLACED = """
SELECT DISTINCT asset_id FROM asset_locations
 WHERE asset_id IN (SELECT value FROM json_each(?))
"""


async def files_still_placed(database: Database, asset_ids: Collection[str]) -> set[str]:
    if not asset_ids:
        return set()
    rows = await database.fetch_all(_STILL_PLACED, (json.dumps(sorted(set(asset_ids))),))
    return {str(row["asset_id"]) for row in rows}


async def folders_still_here(database: Database, ids: Collection[str]) -> set[str]:
    rows = await database.fetch_all(_STILL_HERE, {"ids": json.dumps(sorted(ids))}) if ids else ()
    return {str(row["id"]) for row in rows}


class LibraryStore:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._settings = settings
        self._clock = clock
        self._grant_users: list[tuple[str, GrantUser]] = []

    def _now(self) -> int:
        return int(self._clock())

    async def grants(self) -> list[Grant]:
        rows = await self._db.fetch_all(_GRANTS)
        return [grant_from_row(row) for row in rows]

    async def grant(self, abs_path: Path) -> Grant:
        resolved = await usable_directory(abs_path, self._settings)

        for existing in await self.grants():
            here = Path(existing.abs_path)
            if here == resolved:
                raise LibraryError("Sift already has access to that folder.")
            if overlaps(here, resolved):
                raise RootOverlap(
                    f"Sift already has access to '{existing.abs_path}', and one of these folders is"
                    f" inside the other. Remove '{existing.abs_path}' from Sift first, then add "
                    "this"
                    " one."
                )

        rows = await self._write_shared(_INSERT_GRANT, (new_id(), str(resolved), self._now()))
        return grant_from_row(rows[0])

    async def revoke_grant(self, grant_id: str) -> Grant | None:
        if not is_id(grant_id):
            return None
        held = [g for g in await self.grants() if g.id == grant_id]
        if not held:
            return None
        inside = Path(held[0].abs_path)
        for why, path in await self._grant_uses():
            if overlaps(path, inside):
                raise LibraryError(why)
        rows = await self._write_shared(_DELETE_GRANT, (grant_id,))
        return grant_from_row(rows[0]) if rows else None

    def use_grants_for(self, why: str, user: GrantUser) -> None:
        self._grant_users.append((why, user))

    async def ensure_grant(self, abs_path: Path) -> Grant:
        resolved = await ask_folder(abs_path, partial(resolve_directory, abs_path))
        for existing in await self.grants():
            here = Path(existing.abs_path)
            if here == resolved or here in resolved.parents:
                return existing
        return await self.grant(resolved)

    async def release_unused_grants(self) -> list[Grant]:
        uses = [path for _, path in await self._grant_uses()]
        released: list[Grant] = []
        for grant in await self.grants():
            here = Path(grant.abs_path)
            if any(overlaps(here, path) for path in uses):
                continue
            rows = await self._write_shared(_DELETE_GRANT, (grant.id,))
            released.extend(grant_from_row(row) for row in rows)
        if released:
            log.info("library.grants_released", count=len(released))
        return released

    async def _grant_uses(self) -> list[tuple[str, Path]]:
        uses = [
            (
                f"'{root.name}' is a library folder inside that folder. Remove '{root.name}'"
                " first, then try again.",
                Path(root.abs_path),
            )
            for root in await self.roots()
        ]
        for why, user in self._grant_users:
            uses.extend((why, Path(path)) for path in await user())
        return uses

    async def create_root(
        self,
        *,
        name: str,
        abs_path: Path,
        kind: RootKind = RootKind.LOCAL,
    ) -> Root:
        name = check_name(name)
        resolved = await usable_directory(abs_path, self._settings)

        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            for row in await connection.execute_fetchall(_ROOTS):
                there = Path(str(row["abs_path"]))
                if resolved == there:
                    raise RootOverlap(f"That folder is already in your library as '{row['name']}'.")
                if overlaps(resolved, there):
                    raise RootOverlap(
                        f"That folder is part of '{row['name']}', which is already in your library. "
                        "Choose"
                        f" a folder outside '{row['name']}', or remove '{row['name']}' first."
                    )

            rows = list(
                await connection.execute_fetchall(
                    _INSERT_ROOT,
                    (
                        new_id(),
                        name,
                        str(resolved),
                        kind.value,
                        self._now(),
                    ),
                )
            )
            root = root_from_row(rows[0])
            await self._insert_folder(
                connection, root_id=root.id, parent_id=None, rel_path=ROOT_REL_PATH, name=name
            )

        log.info("library.root_added", root_id=root.id, kind=root.kind.value)
        return root

    async def roots(self) -> list[Root]:
        rows = await self._db.fetch_all(_ROOTS_READ)
        return [root_from_row(row) for row in rows]

    async def get_root(self, root_id: str) -> Root | None:
        if not is_id(root_id):
            return None
        row = await self._db.fetch_one(_ROOT_BY_ID, (root_id,))
        return None if row is None else root_from_row(row)

    async def hidden_roots(self, user_id: str) -> set[str]:
        rows = await self._db.fetch_all(_HIDDEN_ROOTS, (user_id,))
        return {str(row["root_id"]) for row in rows}

    async def set_root_hidden(self, user_id: str, root_id: str, *, hidden: bool) -> None:
        from sift.kernel.access import visibility_hiding

        now = self._now()
        async with visibility_hiding.pressed(
            self._db, user_id, "root", root_id, hidden=hidden
        ) as connection:
            await connection.execute(
                _SET_ROOT_HIDDEN, (root_id, user_id, int(hidden), now if hidden else None, now)
            )
            announce(await bump_cache_stamp(connection, user_id), About.LIBRARY)

    async def repoint_root(self, root_id: str, abs_path: Path) -> Root | None:
        if not is_id(root_id):
            return None
        resolved = await usable_directory(abs_path, self._settings)

        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            existing = list(await connection.execute_fetchall(_ROOT_BY_ID, (root_id,)))
            if not existing:
                return None

            for row in await connection.execute_fetchall(_ROOTS):
                if str(row["id"]) == root_id:
                    continue
                there = Path(str(row["abs_path"]))
                if resolved == there:
                    raise RootOverlap(
                        f"That folder is already in your library as '{row['name']}'. Choose another"
                        " folder."
                    )
                if overlaps(resolved, there):
                    raise RootOverlap(
                        f"That folder is part of '{row['name']}', which is already in your library. "
                        "Choose"
                        f" a folder outside '{row['name']}'."
                    )

            rows = list(
                await connection.execute_fetchall(
                    _REPOINT_ROOT,
                    (check_name(named_after(resolved)), str(resolved), root_id),
                )
            )
            root = root_from_row(rows[0])
            await connection.execute(_RENAME_ROOT_FOLDER, (root.name, root_id))

        log.info("library.root_repointed", root_id=root.id)
        return root

    async def relocate_roots(
        self,
        moves: Mapping[str, tuple[Path, RootKind]],
        *,
        inside: Callable[[Connection], Awaitable[None]] | None = None,
    ) -> list[Root]:
        from sift.kernel.content import relocation

        return await relocation.relocate(self._db, self._settings, moves, inside=inside)

    async def write_times(
        self, page: NewTimes, *, inside: Callable[[Connection], Awaitable[None]]
    ) -> None:
        from sift.kernel.content import relocation

        await relocation.write_times(self._db, page, inside=inside)

    async def known_places(self, root_id: str) -> list[Row]:
        from sift.kernel.content import relocation

        return await relocation.known(self._db, root_id)

    async def delete_root(self, root_id: str, *, actor: Actor) -> bool:
        from sift.kernel.access.visibility_withdrawing import root_taken_first

        if not is_id(root_id):
            return False
        located = [
            str(row["asset_id"])
            for row in await self._db.fetch_all(_LOCATED_UNDER_ROOT, (root_id,))
        ]
        named = await self._db.fetch_one("SELECT name FROM library_roots WHERE id = ?", (root_id,))
        async with root_taken_first(self._db, root_id), self._db.write() as connection:
            rows = list(await connection.execute_fetchall(_DELETE_ROOT, (root_id,)))
            if rows:
                announce_arrival()
                await record_event(
                    connection,
                    actor=actor,
                    verb="removed",
                    subject=Subject(
                        kind="folder",
                        id=root_id,
                        name=None if named is None else str(named["name"]),
                    ),
                    payload=json.dumps({"stranded": len(located)}),
                )
        if not rows:
            return False
        if located:
            await self._write(_STRAND, (int(time.time()), json.dumps(located)))
        log.info("library.root_removed", root_id=root_id, stranded=len(located))
        await forget_gone_folders(self._db)
        try:
            await self.release_unused_grants()
        except Exception:
            log.exception("library.grants_release_failed", root_id=root_id)
        return True

    async def folder_moving_at(self, root_id: str, rel_dir: str) -> bool:
        from sift.kernel.content.transfers import folder_moving_at

        return await folder_moving_at(self._db, root_id, rel_dir)

    async def folder_moving(self, root_id: str) -> bool:
        from sift.kernel.content.transfers import folder_moving

        return await folder_moving(self._db, root_id)

    async def folder_ids_in_root(self, root_id: str) -> list[str]:
        rows = await self._db.fetch_all(_FOLDER_IDS_IN_ROOT, (root_id,))
        return [str(row["id"]) for row in rows]

    async def upsert_folder(self, root_id: str, rel_path: str) -> FolderRow:
        chain = _folder_chain(rel_path)
        async with self._db.write() as connection:
            parent = await self._require_root_folder(connection, root_id)
            for path in chain:
                parent = await self._insert_folder(
                    connection,
                    root_id=root_id,
                    parent_id=parent.id,
                    rel_path=path,
                    name=clean_stored_text(path.rsplit("/", 1)[-1]),
                )
            return parent

    async def root_folder(self, root_id: str) -> FolderRow | None:
        return await self.folder_at(root_id, ROOT_REL_PATH)

    async def folder_at(self, root_id: str, rel_path: str) -> FolderRow | None:
        row = await self._db.fetch_one(_FOLDER_AT, (root_id, rel_path))
        return None if row is None else folder_from_row(row)

    async def get_folder(self, folder_id: str) -> FolderRow | None:
        if not is_id(folder_id):
            return None
        row = await self._db.fetch_one(_FOLDER_BY_ID, (folder_id,))
        return None if row is None else folder_from_row(row)

    async def folders_under(self, folder: FolderRow) -> list[FolderRow]:
        prefix = subtree_prefix(folder.rel_path)
        rows = await self._db.fetch_all(_FOLDERS_UNDER, (folder.root_id, len(prefix), prefix))
        return [folder_from_row(row) for row in rows if row["rel_path"] != folder.rel_path]

    async def folders_in_subtree(self, root_id: str, under: str) -> list[FolderRow]:
        prefix = subtree_prefix(under)
        rows = await self._db.fetch_all(_FOLDERS_UNDER, (root_id, len(prefix), prefix))
        return [folder_from_row(row) for row in rows]

    async def locations_in_folder(self, folder_id: str) -> list[Location]:
        if not is_id(folder_id):
            return []
        rows = await self._db.fetch_all(_LOCATIONS_IN_FOLDER, (folder_id,))
        return [location_from_row(row) for row in rows]

    async def move_folder(
        self, folder: FolderRow, new_rel_path: str, *, actor: Actor
    ) -> FolderRow | None:
        new_rel_path = check_rel_path(new_rel_path)
        old = folder.rel_path
        if old == ROOT_REL_PATH:
            return None

        taken = await self._db.fetch_one(_FOLDER_AT, (folder.root_id, new_rel_path))
        if taken is not None:
            return None

        above = new_rel_path.rsplit("/", 1)[0] if "/" in new_rel_path else ROOT_REL_PATH
        holder = await self._db.fetch_one(_FOLDER_AT, (folder.root_id, above))
        if holder is None:
            return None

        prefix = old + "/"
        moved = {
            "root": folder.root_id,
            "old": old,
            "prefix": prefix,
            "prefix_length": len(prefix),
            "cut": len(old) + 1,
            "new": new_rel_path,
        }
        renamed = {
            "name": clean_stored_text(new_rel_path.rsplit("/", 1)[-1]),
            "parent": str(holder["id"]),
            "id": folder.id,
        }

        from sift.kernel.access.visibility_withdrawing import FOLDER, withdrawn_first

        async with (
            withdrawn_first(self._db, FOLDER, folder.id, str(holder["id"])),
            self._db.write() as connection,
        ):
            await connection.execute(_MOVE_FOLDERS, moved)
            await connection.execute(_RENAME_FOLDER, renamed)
            await connection.execute(_MOVE_LOCATIONS, moved)
            await connection.execute(_MOVE_ARCHIVE_LOCATIONS, moved)
            await connection.execute(_MOVE_PHOTO_SETS, moved)
            announce_arrival(await who_may_see_this_thing(connection, "folder", folder.id))
            renamed_here = actor.kind == ACTOR_USER and above == old.rpartition("/")[0]
            await record_event(
                connection,
                actor=actor,
                verb="renamed" if renamed_here else "moved",
                subject=Subject(kind="folder", id=folder.id, name=new_rel_path),
                payload=json.dumps({"before": old}),
            )

        log.info("library.folder_moved", root_id=folder.root_id, folder_id=folder.id)
        return await self.get_folder(folder.id)

    async def record_folder_mtime(self, folder_id: str, mtime: float | None) -> None:
        if not is_id(folder_id):
            return
        await self._write(_SET_FOLDER_SEEN_MTIME, (mtime, folder_id))

    async def folders_in_root(self, root_id: str) -> list[FolderRow]:
        return await self.folders_in_subtree(root_id, ROOT_REL_PATH)

    async def _waiting_read_first(self) -> None:
        from sift.kernel.access.visibility_withdrawing import waiting_read_first

        await waiting_read_first(self._db)

    async def remove_folder(self, folder_id: str) -> bool:
        if not is_id(folder_id):
            return False
        await self._waiting_read_first()
        async with self._db.write() as connection:
            shown = await who_may_see_this_thing(connection, "folder", folder_id)
            rows = list(await connection.execute_fetchall(_DELETE_FOLDER, (folder_id,)))
            if rows:
                announce_arrival(shown)
        if not rows:
            return False
        log.info("library.folder_removed", folder_id=folder_id)
        await forget_gone_folders(self._db)
        return True

    async def iter_locations_in_root(
        self, root_id: str, *, under: str = ROOT_REL_PATH, batch: int = 500
    ) -> AsyncIterator[Location]:
        cursor = subtree_prefix(under)
        while True:
            if under == ROOT_REL_PATH:
                rows = await self._db.fetch_all(_LOCATIONS_IN_ROOT_AFTER, (root_id, cursor, batch))
            else:
                rows = await self._db.fetch_all(
                    _LOCATIONS_UNDER_AFTER, (root_id, cursor, under + "0", batch)
                )
            if not rows:
                return
            for row in rows:
                yield location_from_row(row)
            cursor = str(rows[-1]["rel_path"])

    async def _require_root_folder(self, connection: Connection, root_id: str) -> FolderRow:
        rows = list(await connection.execute_fetchall(_FOLDER_AT, (root_id, ROOT_REL_PATH)))
        if not rows:
            raise LibraryError(f"library root {root_id} has no folder row")
        return folder_from_row(rows[0])

    async def _insert_folder(
        self,
        connection: Connection,
        *,
        root_id: str,
        parent_id: str | None,
        rel_path: str,
        name: str,
    ) -> FolderRow:
        made = new_id()
        rows = list(
            await connection.execute_fetchall(
                _INSERT_FOLDER, (made, root_id, parent_id, rel_path, name)
            )
        )
        if rows[0]["id"] == made:
            after_commit(lambda: relink_soon(self._db, (root_id, rel_path)))
        return folder_from_row(rows[0])

    async def _write(self, sql: str, params: tuple[object, ...]) -> list[Row]:
        async with self._db.write() as connection:
            return list(await connection.execute_fetchall(sql, params))

    async def _write_shared(self, sql: str, params: tuple[object, ...]) -> list[Row]:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return list(await connection.execute_fetchall(sql, params))


def subtree_prefix(rel_path: str) -> str:
    return "" if rel_path == ROOT_REL_PATH else rel_path + "/"
