# SPDX-License-Identifier: AGPL-3.0-or-later
"""Adding, changing and removing a library root, and remembering a refusal.
Removing drops the grants first: a grant left after the delete names an id that can be reused."""

from __future__ import annotations

import os
import time
from collections.abc import Awaitable, Callable, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.content import (
    ROOT_REL_PATH,
    FolderRow,
    LibraryError,
    LibraryStore,
    Root,
    RootKind,
)
from sift.kernel.content.library import ask_folder, named_after
from sift.kernel.content.mounts import is_remote
from sift.kernel.db import Database, IntegrityError, Params, in_clause
from sift.kernel.filenames import InvalidFilename, check_folder_name
from sift.kernel.forgetting import RemovedFile
from sift.kernel.ids import new_id
from sift.kernel.ingress import IngressRejected
from sift.kernel.jobs.file_gone import being_moved
from sift.kernel.ledger import Actor
from sift.kernel.library_write import (
    LibraryWriteRefused,
    ask_or_refuse,
    check_may_change,
    create_directory,
    forget_folder,
    move_directory,
    require_root,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paths import confine
from sift.kernel.wiring import Part
from sift.slices.library_roots import quarantine
from sift.slices.library_roots.quarantine import REMOVED_FROM_SIFT as REMOVED_FROM_SIFT
from sift.slices.library_roots.walking import FolderMoving

if TYPE_CHECKING:
    from sift.slices.library_roots.relocating import Relocations

log = get_logger(__name__)


def _inside(base: Path, rel_path: str) -> Path:
    """Where a folder really is, proved inside its library. Blocking: `confine` follows links."""
    return confine(base, base / rel_path) if rel_path else confine(base, base)


def _folder_on_disk(base: Path, rel_path: str) -> Path | None:
    """The directory at `rel_path`, or None where nothing is there; a non-directory is refused.
    Blocking."""
    at = base / rel_path
    if not os.path.lexists(system_path(at)):
        return None
    if not os.path.isdir(system_path(at)):
        raise LibraryWriteRefused(
            f'A file named "{at.name}" is already in that folder, so a folder there needs a '
            "different name."
        )
    return _inside(base, rel_path)


async def _put_back(source: Path, destination: Path) -> str:
    """A move the rows refused, undone on the disk so the two still agree, and said either way."""
    try:
        await move_directory(destination, source)
    except LibraryWriteRefused:
        return (
            "Sift moved the folder but couldn't record its new location. Scan this library "
            "folder again."
        )
    return (
        "Sift couldn't record the move, so the folder is back in its old location. Scan this "
        "library folder again."
    )


# One row per path; a changed file overwrites its own row.
_REMEMBER_REJECTION = """
INSERT INTO scan_rejections
  (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(root_id, rel_path) DO UPDATE SET
  size_bytes    = excluded.size_bytes,
  mtime_ns      = excluded.mtime_ns,
  reason        = excluded.reason,
  detected      = excluded.detected,
  identity      = NULL,
  asset_id      = NULL,
  on_disk       = 1,
  last_seen_at  = excluded.last_seen_at
"""

_REJECTION_AT = """
SELECT size_bytes, mtime_ns FROM scan_rejections WHERE root_id = ? AND rel_path = ?
"""

FOLDER_STILL_MOVING = (
    "Sift is still moving a folder in this library folder. Remove the library folder once that "
    "move has finished."
)

# The refusal is about the bytes at the path, so it goes when they do. A file removed from Sift is
# remembered by what it is until somebody brings it back: its row stays, marked as not on disk.
_FORGET_REJECTION = (
    "DELETE FROM scan_rejections WHERE root_id = ? AND rel_path = ? AND identity IS NULL"
)
_NOT_ON_DISK = """
UPDATE scan_rejections SET on_disk = 0
 WHERE root_id = ? AND rel_path = ? AND identity IS NOT NULL AND on_disk = 1
"""

# A walked file of this size may be a removed one: what those removed files were, by identity.
_REMOVED_OF_SIZE = """
SELECT root_id, rel_path, identity, asset_id FROM scan_rejections
 WHERE size_bytes = ? AND identity IS NOT NULL
"""

# Removed, or found again at a path with the walked size and age, so the next pass walks past.
_REMEMBER_REMOVED = """
INSERT INTO scan_rejections
  (id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, identity, asset_id,
   first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
ON CONFLICT(root_id, rel_path) DO UPDATE SET
  size_bytes    = excluded.size_bytes,
  mtime_ns      = excluded.mtime_ns,
  reason        = excluded.reason,
  detected      = NULL,
  identity      = excluded.identity,
  asset_id      = excluded.asset_id,
  on_disk       = 1,
  last_seen_at  = excluded.last_seen_at
"""

# Brought back: every copy of the same bytes with it, or a copy left behind keeps the file out.
_FORGET_WITH_COPIES = """
DELETE FROM scan_rejections
 WHERE (root_id = :root AND rel_path = :path)
    OR identity = (SELECT identity FROM scan_rejections WHERE root_id = :root AND rel_path = :path)
"""

_REASON_AT = "SELECT reason FROM scan_rejections WHERE root_id = ? AND rel_path = ?"

# Every file removed from Sift, in every folder, brought back in one write.
_FIRST_REMOVED = (
    "SELECT root_id, rel_path FROM scan_rejections WHERE reason = ? ORDER BY root_id, rel_path"
    " LIMIT ?"
)
_FORGET_EVERY_REMOVED = "DELETE FROM scan_rejections WHERE reason = ?"

#: How many files Skipped lists, read from their own index.
SKIPPED_COUNT = "SELECT COUNT(*) AS total FROM scan_rejections WHERE on_disk = 1"

# Per folder, how many of the files Skipped lists were removed from Sift.
_REMOVED_COUNTS = """
SELECT root_id, COUNT(*) AS n FROM scan_rejections
 WHERE root_id IN (?*) AND reason = ? AND on_disk = 1 GROUP BY root_id
"""

_REMOVED_INSIDE = """
SELECT rel_path, size_bytes, on_disk FROM scan_rejections
 WHERE root_id = ? AND reason = ? AND substr(rel_path, 1, ?) = ?
"""

# Its archive is back, so its removed pictures are listed under Skipped again.
_MEMBERS_ON_DISK = """
UPDATE scan_rejections SET on_disk = 1
 WHERE root_id = ? AND reason = ? AND substr(rel_path, 1, ?) = ? AND on_disk = 0
   AND instr(rel_path, char(10)) = 0
"""

# Another file is written down at this path: a removed file remembered there before keeps its
# memory under a path of its own, out of the way, so a copy found later is still left out.
_SET_ASIDE = """
UPDATE scan_rejections SET rel_path = rel_path || char(10) || id, on_disk = 0
 WHERE root_id = ? AND rel_path = ? AND identity IS NOT NULL AND identity IS NOT ?
"""

# Read once per pass: refusals are few, files are many.
_REJECTIONS_OF_ROOT = """
SELECT rel_path, size_bytes, mtime_ns FROM scan_rejections WHERE root_id = ? AND on_disk = 1
"""

# A moved folder takes its refusals with it, or every refused file is gated again.
_MOVE_REJECTIONS = """
UPDATE scan_rejections
   SET rel_path = :new || substr(rel_path, :cut)
 WHERE root_id = :root
   AND (rel_path = :old OR substr(rel_path, 1, :prefix_length) = :prefix)
"""


_ARCHIVES_OF_ROOT = """
SELECT rel_path, size_bytes, mtime_ns, pictures FROM scan_archives WHERE root_id = ?
"""

_REMEMBER_ARCHIVE = """
INSERT INTO scan_archives (root_id, rel_path, size_bytes, mtime_ns, pictures, taken_at)
VALUES (?, ?, ?, ?, ?, ?)
ON CONFLICT(root_id, rel_path) DO UPDATE SET
  size_bytes = excluded.size_bytes,
  mtime_ns   = excluded.mtime_ns,
  pictures   = excluded.pictures,
  taken_at   = excluded.taken_at
"""

_FORGET_ARCHIVE = "DELETE FROM scan_archives WHERE root_id = ? AND rel_path = ?"

# A moved folder takes its archives' memory with it, as it does their pictures' rows.
_MOVE_ARCHIVES = """
UPDATE scan_archives
   SET rel_path = :new || substr(rel_path, :cut)
 WHERE root_id = :root
   AND (rel_path = :old OR substr(rel_path, 1, :prefix_length) = :prefix)
"""

# An archive moved to another library folder: the pictures removed from Sift inside it stay out,
# and a pass finding it as it was still opens nothing. Run again after a stop, it finds nothing.
_CARRY_REJECTIONS = """
UPDATE OR REPLACE scan_rejections
   SET root_id = :to_root, rel_path = :to || substr(rel_path, :cut)
 WHERE root_id = :root AND substr(rel_path, 1, :prefix_length) = :prefix
"""

_CARRY_ARCHIVE = """
UPDATE OR REPLACE scan_archives
   SET root_id = :to_root, rel_path = :to
 WHERE root_id = :root AND rel_path = :old
"""


class TakenWhole(NamedTuple):
    """An archive as it was when every picture in it was last taken in (`scan_archives`)."""

    size_bytes: int
    mtime_ns: int
    #: How many of its pictures that take-in left recorded.
    pictures: int


class LibraryService:
    """What the library screens and the scanner do to roots. One per application."""

    def __init__(
        self,
        database: Database,
        library: LibraryStore,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._library = library
        self._access = access
        self._clock = clock
        # Change location, made when first asked for: nothing at start needs it.
        self._relocations: Relocations | None = None

    @property
    def relocations(self) -> Relocations:
        """Change location: the checks in hand, and the change made from one."""
        if self._relocations is None:
            from sift.slices.library_roots.relocating import Relocations

            self._relocations = Relocations(self._db, self._library, clock=self._clock)
        return self._relocations

    async def pay_what_a_move_owes(self, root_id: str) -> None:
        """Before a scan or catch-up of a folder: the times a Change location found at its new
        place, written onto its rows first, so no file is judged by its old place's time."""
        from sift.slices.library_roots import relocation_owed

        await relocation_owed.settle(self._db, self._library, [root_id])

    async def ready_to_read(self, root_id: str) -> None:
        """Before a scan or catch-up: what a Change location owes paid, and held while a folder of
        it changes location, so no scan reads a folder half moved."""
        await self.pay_what_a_move_owes(root_id)
        if await self._library.folder_moving(root_id):
            raise FolderMoving()

    async def stop_checks(self) -> None:
        """Sift is stopping: end every check of a new place still listing it."""
        if self._relocations is not None:
            await self._relocations.close()

    def _now(self) -> int:
        return int(self._clock())

    async def add_root(
        self,
        *,
        abs_path: Path,
    ) -> Root:
        """Point Sift at a directory, or refuse with a `LibraryError` written for the person
        choosing it."""
        remote = await ask_folder(abs_path, partial(is_remote, abs_path))
        root = await self._library.create_root(
            name=named_after(abs_path),
            abs_path=abs_path,
            kind=RootKind.NAS if remote else RootKind.LOCAL,
        )
        # Moves every admin's library list without touching a permission, so it is announced here.
        announce_now(EVERY_ADMIN, About.LIBRARY)
        return root

    async def repoint_root(self, root_id: str, abs_path: Path) -> Root | None:
        """Tell Sift where a library folder is now. None when there is no such root."""
        root = await self._library.repoint_root(root_id, abs_path)
        if root is not None:
            announce_now(EVERY_ADMIN, About.LIBRARY)
        return root

    async def set_root_hidden(self, viewer: Viewer, root_id: str, *, hidden: bool) -> None:
        """Hide a library, or bring it back, for this user only."""
        await self._library.set_root_hidden(viewer.id, root_id, hidden=hidden)

    async def remove_root(self, root_id: str, *, actor: Actor) -> bool:
        """Forget a root, its folders, and every permission that named them. Touches no file.

        What kept a file out of somebody's sight through one of them is first given to the file,
        so it holds when the folder is added again. The grants go after the rows: once those are
        gone no file under them has a place, so nobody is shown one a grant kept from them."""
        root = await self._library.get_root(root_id)
        if root is None:
            return False
        if await self._library.folder_moving(root_id):
            raise LibraryError(FOLDER_STILL_MOVING)

        folder_ids = await self._library.folder_ids_in_root(root_id)
        await self._access.keep_what_folders_held(folder_ids, root_id=root_id)
        removed = await self._library.delete_root(root_id, actor=actor)
        for folder_id in folder_ids:
            await self._access.forget_object(ObjectType.FOLDER, folder_id)
        await self._access.forget_object(ObjectType.ROOT, root_id)
        return removed

    async def create_folder(self, *, parent_id: str, name: str) -> FolderRow:
        """Create a folder inside a library, on the disk first, then in the tree."""
        parent = await self._library.get_folder(parent_id)
        if parent is None:
            raise LibraryWriteRefused("That folder isn't there any more.")
        root = await require_root(self._library, parent.root_id)

        base = Path(root.abs_path)
        directory = await ask_or_refuse(base, partial(_inside, base, parent.rel_path))
        made = await create_directory(directory, name)

        rel_path = f"{parent.rel_path}/{made.name}" if parent.rel_path else made.name
        folder = await self._library.upsert_folder(root.id, rel_path)
        log.info("library.folder_created", root_id=root.id, folder_id=folder.id)
        # See `add_root`.
        announce_now(EVERY_ADMIN, About.LIBRARY)
        return folder

    async def place_folder(self, *, parent_id: str, name: str) -> FolderRow:
        """The folder called `name` inside another: recorded if already on the disk, created if not."""
        parent = await self._library.get_folder(parent_id)
        if parent is None:
            raise LibraryWriteRefused("That folder isn't there any more.")
        root = await require_root(self._library, parent.root_id)
        try:
            wanted = check_folder_name(name)
        except InvalidFilename as refusal:
            raise LibraryWriteRefused(str(refusal)) from refusal
        rel_path = f"{parent.rel_path}/{wanted}" if parent.rel_path else wanted
        base = Path(root.abs_path)
        there = await ask_or_refuse(base, partial(_folder_on_disk, base, rel_path))
        if there is None:
            return await self.create_folder(parent_id=parent_id, name=wanted)
        await check_may_change(there)
        folder = await self._library.upsert_folder(root.id, rel_path)
        log.info("library.folder_recorded", root_id=root.id, folder_id=folder.id)
        announce_now(EVERY_ADMIN, About.LIBRARY)
        return folder

    async def move_folder(
        self, *, folder_id: str, parent_id: str | None, name: str | None, actor: Actor
    ) -> FolderRow:
        """Rename a folder, move it, or both: one act on the disk and one rewrite of the rows."""
        folder = await self._library.get_folder(folder_id)
        if folder is None:
            raise LibraryWriteRefused("That folder isn't there any more.")
        if folder.rel_path == ROOT_REL_PATH:
            raise LibraryWriteRefused(
                "This is a whole library folder, so Sift can't move it. Copy its "
                "files yourself, then use Change location on its row in Settings > Folders."
            )
        root = await require_root(self._library, folder.root_id)

        holder = folder.rel_path.rsplit("/", 1)[0] if "/" in folder.rel_path else ROOT_REL_PATH
        if parent_id is not None:
            wanted = await self._library.get_folder(parent_id)
            if wanted is None or wanted.root_id != folder.root_id:
                raise LibraryWriteRefused(
                    "You can only move a folder to another folder in the same library folder."
                )
            holder = wanted.rel_path

        # This feature's own refusal, so the route answers with the sentence rather than a 500.
        try:
            called = check_folder_name(name) if name is not None else folder.name
        except InvalidFilename as refusal:
            raise LibraryWriteRefused(str(refusal)) from refusal
        rel_path = f"{holder}/{called}" if holder else called
        if rel_path == folder.rel_path:
            return folder

        base = Path(root.abs_path)
        source = await ask_or_refuse(base, partial(_inside, base, folder.rel_path))
        destination = await ask_or_refuse(base, partial(_inside, base, rel_path))
        with being_moved(root.id, folder.rel_path) as let_go:
            await move_directory(source, destination, let_go)
            try:
                moved = await self._library.move_folder(folder, rel_path, actor=actor)
            except IntegrityError:
                moved = None
            except Exception:
                await _put_back(source, destination)
                raise
            if moved is None:
                raise LibraryWriteRefused(await _put_back(source, destination))
        await self.move_rejections(
            root_id=root.id, old_rel_path=folder.rel_path, new_rel_path=rel_path
        )
        log.info("library.folder_rearranged", root_id=root.id, folder_id=moved.id)
        # Announced here, not left to `move_rejections`. See `add_root`.
        announce_now(EVERY_ADMIN, About.LIBRARY)
        return moved

    async def remove_folder(self, *, root_id: str, rel_path: str) -> bool:
        """Forget one folder that a walk saw is gone, by path, and every permission that named it."""
        folder = await self._library.folder_at(root_id, rel_path)
        if folder is None:
            # Already gone by cascade.
            return False
        return await forget_folder(self._library, self._access, folder.id)

    async def _say(self, sql: str, params: Params) -> None:
        """Write, and tell every admin's screens on commit, only when a row actually moved."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(sql, params)

    async def remember_rejection(
        self,
        *,
        root_id: str,
        rel_path: str,
        size_bytes: int,
        mtime_ns: int,
        rejection: IngressRejected,
    ) -> None:
        """Write down that this file was refused, so the next scan does not say so again."""
        now = self._now()
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(_SET_ASIDE, (root_id, rel_path, None))
            await connection.execute(
                _REMEMBER_REJECTION,
                (
                    new_id(),
                    root_id,
                    rel_path,
                    size_bytes,
                    mtime_ns,
                    rejection.reason.value,
                    rejection.detected,
                    now,
                    now,
                ),
            )
        log.info(
            "library.file_refused",
            root_id=root_id,
            reason=rejection.reason.value,
            detected=rejection.detected,
        )

    async def remember_removed(self, removed: Sequence[RemovedFile]) -> None:
        """Files removed from Sift, written down in one write as Skipped refusals, each place with
        its own size and age and the identity of its bytes, so a scan leaves them out."""
        if not removed:
            return
        now = self._now()
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            for one in removed:
                await connection.execute(_SET_ASIDE, (one.root_id, one.rel_path, one.identity))
                await connection.execute(
                    _REMEMBER_REMOVED,
                    (
                        new_id(),
                        one.root_id,
                        one.rel_path,
                        one.size_bytes,
                        one.mtime_ns,
                        REMOVED_FROM_SIFT,
                        one.identity,
                        one.asset_id,
                        now,
                        now,
                    ),
                )
        log.info("library.files_removed", files=len(removed))

    async def still_removed(
        self,
        *,
        root_id: str,
        rel_path: str,
        size_bytes: int,
        mtime_ns: int,
        identity: Callable[[], Awaitable[str]],
        held: Callable[[str], Awaitable[object]],
    ) -> bool:
        """Whether a walked file the rows do not know is one somebody removed from Sift.

        One seek by size; `identity` is read only where a removed file had this size. The same
        bytes at the path it was removed from stay out, and so does a copy anywhere else unless
        `held` says Sift still holds that file (a copy removed while others stayed). A match is
        written down at this path with its walked size and age, so later passes walk past it.
        """
        rows = await self._db.fetch_all(_REMOVED_OF_SIZE, (size_bytes,))
        if not rows:
            return False
        digest = await identity()
        matching = [row for row in rows if row["identity"] == digest]
        if not matching:
            return False
        here = any(
            str(row["root_id"]) == root_id and str(row["rel_path"]) == rel_path for row in matching
        )
        if not here and await held(digest) is not None:
            return False
        # The file whose removal keeps this copy out, or none where any of them kept none.
        files = [row["asset_id"] for row in matching]
        was = None if None in files else str(files[0])
        await self.remember_removed(
            [RemovedFile(root_id, rel_path, size_bytes, mtime_ns, digest, was)]
        )
        log.info("library.removed_file_left_out", root_id=root_id, moved=not here)
        return True

    async def bring_back(self, *, root_id: str, rel_path: str) -> str | None:
        """Forget a refusal and, for a file removed from Sift, every copy of it, so the next scan
        takes them in. The reason it was skipped for, or None where nothing was."""
        (reasons,) = await self.bring_back_many([(root_id, rel_path)])
        return reasons

    async def bring_back_many(self, files: Sequence[tuple[str, str]]) -> list[str | None]:
        """`bring_back` for a page of files, in one write; each file's reason, in order."""
        reasons: list[str | None] = []
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            for root_id, rel_path in files:
                cursor = await connection.execute(_REASON_AT, (root_id, rel_path))
                row = await cursor.fetchone()
                reasons.append(None if row is None else str(row[0]))
                await connection.execute(_FORGET_WITH_COPIES, {"root": root_id, "path": rel_path})
        return reasons

    async def bring_back_every_removed(self, *, name: int) -> tuple[int, list[tuple[str, str]]]:
        """Every file removed from Sift, in every folder, back in front of the next scan: how many,
        and the first `name` of them by folder and path."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = await connection.execute_fetchall(_FIRST_REMOVED, (REMOVED_FROM_SIFT, name))
            cursor = await connection.execute(_FORGET_EVERY_REMOVED, (REMOVED_FROM_SIFT,))
            return int(cursor.rowcount), [
                (str(row["root_id"]), str(row["rel_path"])) for row in rows
            ]

    async def removed_inside(self, *, root_id: str, archive_rel_path: str) -> dict[str, int]:
        """The pictures of one archive somebody removed from Sift: each path, with its size."""
        prefix = archive_rel_path + "/"
        said = (root_id, REMOVED_FROM_SIFT, len(prefix), prefix)
        rows = await self._db.fetch_all(_REMOVED_INSIDE, said)
        if any(not row["on_disk"] for row in rows):
            await self._say(_MEMBERS_ON_DISK, said)
        return {str(row["rel_path"]): int(row["size_bytes"]) for row in rows}

    async def was_already_refused(
        self, *, root_id: str, rel_path: str, size_bytes: int, mtime_ns: int
    ) -> bool:
        """Whether this exact file was refused before and has not changed size or mtime since."""
        row = await self._db.fetch_one(_REJECTION_AT, (root_id, rel_path))
        if row is None:
            return False
        return int(row["size_bytes"]) == size_bytes and int(row["mtime_ns"]) == mtime_ns

    async def rejections_of_root(self, root_id: str) -> dict[str, tuple[int, int]]:
        """Every refusal under a root, by path, with the size and mtime the refused bytes had."""
        rows = await self._db.fetch_all(_REJECTIONS_OF_ROOT, (root_id,))
        return {
            str(row["rel_path"]): (int(row["size_bytes"]), int(row["mtime_ns"])) for row in rows
        }

    async def forget_rejection(self, *, root_id: str, rel_path: str) -> None:
        """The file at this path is readable now, or is gone. Either way the refusal is stale; a
        removed file's row is only marked as not on disk, so its copies stay out."""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(_FORGET_REJECTION, (root_id, rel_path))
            await connection.execute(_NOT_ON_DISK, (root_id, rel_path))

    async def move_rejections(self, *, root_id: str, old_rel_path: str, new_rel_path: str) -> None:
        """A folder moved, so what it was refusing moved with it. See `_MOVE_REJECTIONS`."""
        prefix = old_rel_path + "/"
        said = {
            "root": root_id,
            "old": old_rel_path,
            "prefix": prefix,
            "prefix_length": len(prefix),
            "cut": len(old_rel_path) + 1,
            "new": new_rel_path,
        }
        await self._say(_MOVE_REJECTIONS, said)
        # After: a removed picture arriving inside a remembered archive forgets it
        # (`scan_archives_removed_moved`), and moving with it changes nothing.
        async with self._db.write() as connection:
            await connection.execute(_MOVE_ARCHIVES, said)

    async def archive_moved(
        self, from_root_id: str, from_rel_path: str, to_root_id: str, to_rel_path: str
    ) -> None:
        """An archive Sift moved, perhaps to another library folder: what a scan remembers of it
        follows it, the refusals inside it first, since moving one forgets the archive's memory."""
        prefix = from_rel_path + "/"
        said = {
            "root": from_root_id,
            "old": from_rel_path,
            "prefix": prefix,
            "prefix_length": len(prefix),
            "cut": len(from_rel_path) + 1,
            "to_root": to_root_id,
            "to": to_rel_path,
        }
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(_CARRY_REJECTIONS, said)
            await connection.execute(_CARRY_ARCHIVE, said)

    async def archives_taken_whole(self, root_id: str) -> dict[str, TakenWhole]:
        """Every archive under a root whose last take-in was whole, by path; read once per pass."""
        rows = await self._db.fetch_all(_ARCHIVES_OF_ROOT, (root_id,))
        return {
            str(row["rel_path"]): TakenWhole(
                int(row["size_bytes"]), int(row["mtime_ns"]), int(row["pictures"])
            )
            for row in rows
        }

    async def remember_taken_whole(
        self, *, root_id: str, rel_path: str, size_bytes: int, mtime_ns: int, pictures: int
    ) -> None:
        """Every picture of this archive is taken in: a pass finding it as it is now opens nothing.
        Nothing on screen shows it, so nothing is announced."""
        async with self._db.write() as connection:
            await connection.execute(
                _REMEMBER_ARCHIVE,
                (root_id, rel_path, size_bytes, mtime_ns, pictures, self._now()),
            )

    async def forget_taken_whole(self, *, root_id: str, rel_path: str) -> None:
        """This archive is being opened again: until it is whole, no pass may walk past it."""
        async with self._db.write() as connection:
            await connection.execute(_FORGET_ARCHIVE, (root_id, rel_path))

    async def rejection_count(self, viewer: Viewer | None = None) -> int:
        """How many files the scanner is walking past, across every folder, in one `COUNT`; for a
        viewer whose Hidden is locked, how many of them the list tells them of."""
        if viewer is not None and not viewer.show_hidden:
            return await quarantine.told_count(self._db, viewer)
        (row,) = await self._db.fetch_all(SKIPPED_COUNT, ())
        return int(row["total"])

    async def removed_counts(self, root_ids: Sequence[str]) -> dict[str, int]:
        """Per folder, how many of the files Skipped lists were removed from Sift."""
        if not root_ids:
            return {}
        sql, params = in_clause(_REMOVED_COUNTS, list(root_ids))
        rows = await self._db.fetch_all(sql, [*params, REMOVED_FROM_SIFT])
        return {str(row["root_id"]): int(row["n"]) for row in rows}


SERVICE: Part[LibraryService] = Part("library_service")
