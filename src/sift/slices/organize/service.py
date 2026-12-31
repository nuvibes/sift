# SPDX-License-Identifier: AGPL-3.0-or-later
"""The only code in Sift that renames or moves something in a library.

Both are admin-only and refused before anything is touched where Sift may not write. A rename claims
the new name exclusively first, since `os.replace` would silently overwrite; a move keeps the asset
row and changes only its location's path.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from sift.kernel import filenames, places
from sift.kernel.access import Repository, Viewer
from sift.kernel.archives import ArchiveRefused
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import (
    ContentStore,
    LibraryStore,
    Location,
    LocationStatus,
    Root,
    check_rel_path,
    subtree_prefix,
)
from sift.kernel.content.mounts import is_remote, on_a_fixed_disk
from sift.kernel.db import Database, Row
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.jobs.file_gone import being_moved
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.library_write import (
    LibraryWriteRefused,
    Placed,
    Staged,
    because,
    check_folder_may_change,
    held_open,
    require_root,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import name_too_long, system_path, too_long
from sift.kernel.paths import PathEscape, confine, same_filesystem
from sift.kernel.reach import OUT_OF_REACH, VAULT_LOCKED, ConcealedByVault, conceals
from sift.kernel.storage_waits import NOT_ANSWERING, HeardPath, heard
from sift.kernel.wiring import Part
from sift.slices.organize.asking import answered, ask, clear
from sift.slices.organize.asking import rename as rename_file
from sift.slices.organize.held import OPEN, once_free
from sift.slices.organize.made_folders import MadeFolders
from sift.slices.organize.move_rows import LATEST_FOR_ASSET, MARK_UNDONE, MOVE_ROW, move_row
from sift.slices.organize.receipts import MoveKind, record_act, take_back
from sift.slices.organize.receipts import rename_receipt as rename_receipt
from sift.slices.organize.transfer import (
    GONE,
    GONE_MANY,
    SAME_NAME,
    Carried,
    Transferer,
    TransferRefused,
    check_length,
    name_taken,
    nothing_carried,
)
from sift.slices.organize.transfer import WORKING_SUFFIX as WORKING_SUFFIX
from sift.slices.organize.transfer import working_name as working_name

log = get_logger(__name__)

#: Re-exported: what a filename may be is the kernel's rule, shared with the editor.
MAX_FILENAME_LENGTH = filenames.MAX_FILENAME_LENGTH


class OrganizeRefused(LibraryWriteRefused):
    """A rename or move will not be carried out, and the message says why, for whoever pressed it.

    It extends the kernel's refusal, so a feature reaching this through the write seam can catch it.
    """


class HeldOpen(OrganizeRefused):
    """A program has the file open, so it can't be moved or renamed for now (`held`)."""


class NameTaken(OrganizeRefused, JobFailedPermanently):
    """Something else holds the name: a task that meets it fails once, as no retry frees a name."""


class NotFound(OrganizeRefused):
    """There is nothing here to organize: no such asset and an unseen one answer alike, deliberately."""


class NotAllowed(OrganizeRefused):
    """The user may see the file but may not do this to it."""


class VaultLocked(NotFound, ConcealedByVault):
    """The one refusal a person is owed the truth about: their own vault is concealing it."""


@dataclass(frozen=True, slots=True)
class Organized:
    """What a rename or a move turned out to be: the new name and the undo record's id, never a path."""

    asset_id: str
    location_id: str
    filename: str
    folder_id: str | None
    move_id: str
    #: Its line on App History; empty where it has none.
    act_id: str = ""
    #: After an Undo: whether a rule had moved the file, which now leaves it (`move_rows.put_back`).
    left_by_rules: bool = False


@dataclass(frozen=True, slots=True)
class Place:
    """Where one file of a batch sits, for the batch's own planning; no path leaves the server."""

    location: Location
    directory: Path
    remote: bool


@dataclass(frozen=True, slots=True)
class LeftAlone:
    """Why a batch leaves one file as it is; `filename` is empty for one this user cannot see."""

    reason: str
    filename: str = ""


@dataclass(frozen=True, slots=True)
class Organizability:
    """Whether this asset's files can be renamed or moved, and if not, why not, asked before the menu."""

    can_organize: bool
    reason: str | None = None


def check_filename(name: str) -> str:
    """A file's new name, and nothing else; the rule is the kernel's."""
    try:
        return filenames.check_filename(name)
    except filenames.InvalidFilename as refused:
        raise OrganizeRefused(str(refused)) from refused


def _choose_another(name: str) -> str:
    """Why a name somebody chose is refused."""
    return f'A file or folder named "{name}" is already in that folder, so choose a different name.'


def claim_and_move(
    source: Path, destination: Path, *, taken: Callable[[str], str] = _choose_another
) -> None:
    """Move a file to a name nothing else holds, or refuse. Never overwrites.

    The name is claimed with an exclusive create first, so nothing arriving meanwhile is destroyed;
    a failed move clears the placeholder. Blocking, called from a thread; one filesystem, so a
    rename. `taken` is what a name already there is told as.
    """
    try:
        handle = os.open(system_path(destination), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exists:
        raise NameTaken(taken(destination.name), counted=SAME_NAME) from exists
    except OSError as failure:
        raise OrganizeRefused(
            f"Sift couldn't move the file to that folder{because(failure)}. Check that Sift is allowed "
            "to write to this folder."
        ) from failure
    os.close(handle)

    try:
        os.replace(system_path(source), system_path(destination))
    except OSError as failure:
        # Ours to remove: only this function ever held this path.
        with contextlib.suppress(OSError):
            os.unlink(system_path(destination))
        if held_open(failure):
            raise HeldOpen(OPEN[0], counted=OPEN[1]) from failure
        if isinstance(failure, FileNotFoundError):
            # The new name was claimed a moment ago, so it is the file that is not there.
            raise OrganizeRefused(GONE, counted=GONE_MANY) from failure
        raise OrganizeRefused(
            f"Sift couldn't move that file{because(failure)}. Check that Sift is allowed to write "
            "to this folder."
        ) from failure


class Organizer:
    """The write seam, reached at `app.state.organizer`; nothing else in Sift renames or moves a file."""

    def __init__(
        self,
        database: Database,
        content: ContentStore,
        library: LibraryStore,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
        carried: Carried | None = None,
    ) -> None:
        self._db = database
        self._content = content
        self._library = library
        self._access = access
        self._clock = clock
        self._carried: Carried = carried or nothing_carried
        self._transfers = Transferer(
            database, content, library, now=self.now, carried=self._carried
        )

        self._made = MadeFolders(database, library, access)

    def now(self) -> int:
        return int(self._clock())

    async def rename(
        self,
        asset_id: str,
        *,
        new_name: str,
        actor: Viewer,
        location_id: str | None = None,
        batched: bool = False,
    ) -> Organized:
        """Give a file a different name in the folder it is already in: a move within its own folder.
        `batched` is one of several, which their own receipt names together."""
        location, root = await self._target(asset_id, location_id, actor)
        filename = check_filename(new_name)
        # A name typed without an extension keeps the file's own, which the folder walk reads.
        kept = Path(location.filename).suffix
        if kept and not Path(filename).suffix:
            filename += kept
        if too_long(Path(root.abs_path) / Path(location.rel_path).with_name(filename)):
            raise OrganizeRefused(NAME_TOO_LONG)
        if filename == location.filename:
            # Otherwise this would collide with itself.
            raise OrganizeRefused("The file is already called that.")
        folder = subtree_prefix(_parent_rel_path(location.rel_path))
        return await self._relocate(
            location,
            root,
            to_rel_path=folder + filename,
            to_folder_id=location.folder_id,
            kind="rename",
            mover=actor.id,
            batched=batched,
        )

    async def move(
        self,
        asset_id: str,
        *,
        folder_id: str,
        actor: Viewer,
        location_id: str | None = None,
    ) -> Organized:
        """Put a file in a different folder, under the name it already has."""
        location, root, to_rel_path, folder = await self._planned_move(
            asset_id, folder_id, actor, location_id
        )
        return await self._relocate(
            location,
            root,
            to_rel_path=to_rel_path,
            to_folder_id=folder,
            kind="move",
            mover=actor.id,
        )

    async def across_disks(
        self,
        asset_id: str,
        *,
        folder_id: str,
        actor: Viewer,
        location_id: str | None = None,
    ) -> bool:
        """Whether this Move would copy the file to another disk, refused as `move` refuses: a move
        that copies runs as a task rather than holding the request open."""
        location, root, to_rel_path, _folder = await self._planned_move(
            asset_id, folder_id, actor, location_id
        )
        root_path = Path(root.abs_path)
        source = await self._path_of(location)
        destination = await self._confined(root_path, root_path / to_rel_path)
        return not await self._same_disk(source, destination)

    async def _planned_move(
        self, asset_id: str, folder_id: str, actor: Viewer, location_id: str | None
    ) -> tuple[Location, Root, str, str]:
        """The file a Move is about, the library folder and path it goes to, and the folder row."""
        location, root = await self._target(asset_id, location_id, actor)
        # No folder named is an incomplete request, not a missing folder.
        if not folder_id:
            raise OrganizeRefused("Choose a folder to move the file to.")
        folder = await self._library.get_folder(folder_id)
        if folder is None:
            raise NotFound("Sift can't find that folder.")

        # Into another library folder, on this disk or another (`_relocate`).
        if folder.root_id != location.root_id:
            root = await self._writable_root(folder.root_id)

        to_rel_path = subtree_prefix(folder.rel_path) + location.filename
        if root.id == location.root_id and to_rel_path == location.rel_path:
            raise OrganizeRefused(ALREADY_THERE)
        _check_length(root, to_rel_path)
        return location, root, to_rel_path, folder.id

    async def move_to(
        self, location_id: str, *, root_id: str, rel_path: str, record: bool = True
    ) -> Organized:
        """Sift's own move of one file to a path of a library folder, the folders on the way made
        first: what a folder's rule does once the file is finished. Refused as a Move is. Without
        `record`, no history line: a folder changing location is one change, not one per file."""
        location = await self._content.location(location_id)
        if location is None:
            raise NotFound(OUT_OF_REACH)
        root = await self._writable_root(root_id)
        try:
            rel_path = check_rel_path(rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Sift can't use that name for a file. Choose a different name."
            ) from refusal
        if (root.id, rel_path) == (location.root_id, location.rel_path):
            raise OrganizeRefused(ALREADY_THERE)
        _check_length(root, rel_path)
        _destination, folder, made = await self._made_way(root, rel_path)
        return await self._relocate(
            location,
            root,
            to_rel_path=rel_path,
            to_folder_id=folder,
            kind="move",
            mover=None,
            record=record,
            made=made,
        )

    async def _made_way(
        self, root: Root, rel_path: str
    ) -> tuple[Path, str | None, tuple[str, ...]]:
        """Where a path of a library folder is, the folders on the way made, its folder row, and
        which of those folders are of Sift's making."""
        root_path = Path(root.abs_path)
        destination = await self._confined(root_path, root_path / rel_path)
        parent = _parent_rel_path(rel_path)
        if parent:
            await self._check_writable(root_path)
            made = await self._made.create(root, parent)
            return destination, (await self._library.upsert_folder(root.id, parent)).id, made
        top = await self._library.root_folder(root.id)
        return destination, None if top is None else top.id, ()

    async def move_archive_to(
        self, from_root_id: str, archive_rel_path: str, *, root_id: str, rel_path: str
    ) -> list[str]:
        """Sift's own move of an archive, every picture indexed from it going with it and keeping
        its id: what a folder's rule does once every one of them is finished. The pictures moved."""
        members = await self._content.archive_members(from_root_id, archive_rel_path)
        if not members:
            raise NotFound(OUT_OF_REACH)
        root = await self._writable_root(root_id)
        try:
            rel_path = check_rel_path(rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Sift can't use that name for a file. Choose a different name."
            ) from refusal
        if (root.id, rel_path) == (from_root_id, archive_rel_path):
            raise OrganizeRefused(ALREADY_THERE)
        _check_length(root, rel_path)
        source = await self._path_of_archive(members[0])
        destination, folder, _made = await self._made_way(root, rel_path)
        await self._check_writable(source.parent)
        await self._check_writable(destination.parent)
        if await self._same_disk(source, destination):
            with being_moved(from_root_id, archive_rel_path) as let_go:
                move = partial(claim_and_move, taken=name_taken)
                await once_free(move, source, destination, HeldOpen, let_go)
                await self._content.relocate_archive(
                    from_root_id,
                    archive_rel_path,
                    to_root_id=root.id,
                    to_rel_path=rel_path,
                    folder_id=folder,
                )
            await self._carried(from_root_id, archive_rel_path, root.id, rel_path)
        else:
            await self._archive_across_disks(
                members, source, destination, root.id, rel_path, folder
            )
        log.info("organize.archive_moved", pictures=len(members))
        return [one.asset_id for one in members]

    async def _archive_across_disks(
        self,
        members: Sequence[Location],
        source: Path,
        destination: Path,
        root_id: str,
        rel_path: str,
        folder: str | None,
    ) -> None:
        if await ask(destination.parent, partial(os.path.lexists, system_path(destination))):
            raise OrganizeRefused(name_taken(destination.name), counted=SAME_NAME)
        try:
            await self._transfers.move_archive(
                members,
                source=source,
                destination=destination,
                to_root_id=root_id,
                to_rel_path=rel_path,
                to_folder_id=folder,
            )
        except TransferRefused as refused:
            raise OrganizeRefused(str(refused), counted=refused.counted) from refused

    async def _path_of_archive(self, member: Location) -> Path:
        """The archive file itself, never a picture pulled out of it."""
        try:
            return await self._in_its_root(member, partial(self._content.container_path_of, member))
        except (LookupError, ValueError) as failure:
            raise OrganizeRefused(NOT_WHERE_LAST_SEEN) from failure

    async def undo(self, move_id: str, *, actor: Viewer) -> Organized:
        """Put a file back where it was before a rename or a move, through the same path, so it cannot
        overwrite anything.
        """
        if not actor.is_admin:
            raise NotAllowed("Only an admin can undo a move.")

        row = await self._db.fetch_one(MOVE_ROW, (move_id,))
        if row is None:
            raise NotFound("There's nothing here to undo.")
        if row["undone_at"] is not None:
            raise OrganizeRefused("That move has already been undone.")

        location = await self._content.location(str(row["location_id"]))
        if location is None:
            raise OrganizeRefused(
                "That file is no longer in your library, so there's nothing to undo."
            )

        # The file must still be where this move left it: only the last move of a file is undone.
        if str(row["to_rel_path"]) != location.rel_path or str(row["root_id"]) != location.root_id:
            raise OrganizeRefused(
                "That file has moved since, so this move can't be undone by itself. Undo the most "
                "recent move first."
            )

        if row["asset_id"] is not None and str(row["asset_id"]) != location.asset_id:
            raise OrganizeRefused(
                "That file has changed since it was moved, so Sift won't move it back."
            )

        # Back into the library folder it came from, which a move between two of them changed.
        root = await self._writable_root(await self._source_root_id(row))
        back = str(row["from_rel_path"])
        # A rule's move takes the folder it empties with it, so its Undo brings the folder back too.
        await self._check_way_back(root, back, remake=bool(row["moved_by_sift"]))
        undone = await self._relocate(
            location,
            root,
            to_rel_path=back,
            to_folder_id=await self._folder_back(root, back, row["from_folder_id"]),
            kind=str(row["kind"]),  # type: ignore[arg-type]
            mover=actor.id,
            record=False,
        )
        # Marked only once the file is really back.
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(MARK_UNDONE, (self.now(), move_id))
            await take_back(connection, row, self.now())
        log.info("organize.undone", move_id=move_id, asset_id=undone.asset_id)
        return await self._after_a_rules_undo(row, undone)

    async def _after_a_rules_undo(self, row: Row, undone: Organized) -> Organized:
        """Remove what a rule's move created at its target; a person's move created nothing."""
        if not row["moved_by_sift"] or row["kind"] != "move":
            return undone
        if (left := await self._library.get_root(str(row["root_id"]))) is not None:
            made = await self._made.on_the_way_of(undone.asset_id, str(row["id"]))
            await self._made.remove(left, made)
        return replace(undone, left_by_rules=True)

    async def _source_root_id(self, row: Row) -> str:
        """The library folder a recorded move left. A row from before that was written down is read
        as the root of the folder it left, while that folder is known, else as its destination's."""
        if row["from_root_id"] is not None:
            return str(row["from_root_id"])
        if row["from_folder_id"] is not None:
            folder = await self._library.get_folder(str(row["from_folder_id"]))
            if folder is not None:
                return folder.root_id
        return str(row["root_id"])

    async def _check_way_back(self, root: Root, rel_path: str, *, remake: bool = False) -> None:
        """Refuse in a sentence that is true when the file's old place cannot take it back now;
        with `remake`, a folder that is gone is made again.

        Asked first for the sentence; the move itself still claims the name, so nothing is
        overwritten if it is taken meanwhile.
        """
        root_path = Path(root.abs_path)
        if not await self._reachable(root_path):
            raise OrganizeRefused(
                f"Sift can't reach the library folder '{root.name}' right now, so it can't move "
                "the file back. Check that the drive is connected."
            )
        try:
            back = check_rel_path(rel_path)
        except ValueError as refusal:  # pragma: no cover - the column only holds checked paths
            raise OrganizeRefused(
                "Sift can't use that name for a file. Choose a different name."
            ) from refusal
        destination = await self._confined(root_path, root_path / back)
        if remake:
            await self._made_way(root, back)
        if not await ask(root_path, partial(os.path.isdir, system_path(destination.parent))):
            raise OrganizeRefused(
                "The folder the file came from is no longer there, so Sift can't move it back."
            )
        if await ask(destination.parent, partial(os.path.lexists, system_path(destination))):
            raise OrganizeRefused(
                f'A file or folder named "{destination.name}" is where the file was, so move or '
                "rename that one first."
            )

    async def _folder_back(self, root: Root, rel_path: str, recorded: object) -> str | None:
        """The folder row the file goes back under: the one recorded while it is still that folder,
        else the one at that path now, as a scan would make it."""
        parent = _parent_rel_path(rel_path)
        if recorded is not None:
            folder = await self._library.get_folder(str(recorded))
            if folder is not None and (folder.root_id, folder.rel_path) == (root.id, parent):
                return folder.id
        if parent:
            return (await self._library.upsert_folder(root.id, parent)).id
        top = await self._library.root_folder(root.id)
        return None if top is None else top.id

    async def undoable(self, asset_id: str) -> tuple[str, MoveKind] | None:
        """The most recent rename or move of this asset not taken back, and which of the two it was."""
        row = await self._db.fetch_one(LATEST_FOR_ASSET, (asset_id,))
        if row is None:
            return None
        return str(row["id"]), "rename" if row["kind"] == "rename" else "move"

    async def naming_facts(self, asset_ids: Sequence[str]) -> dict[str, dict[str, object]]:
        """What a naming template can read about each file, by id: the kernel's own read."""
        return await self._content.naming_facts(asset_ids)

    async def places(
        self, asset_ids: Sequence[str], *, actor: Viewer, location_id: str | None = None
    ) -> dict[str, Place | LeftAlone]:
        """Where each of these files sits, or why it cannot be renamed.

        `location_id` names which copy, for one file stored more than once. Planned for a batch in
        a handful of reads; each rename still asks again when it is carried out.
        """
        wanted = list(dict.fromkeys(asset_ids))
        if not actor.is_admin:
            return dict.fromkeys(wanted, LeftAlone("Only an admin can rename or move files."))
        visible = await self._access.visible_of(actor, wanted)
        located = await self._content.locations_of([one for one in wanted if one in visible])
        roots: dict[str, Root | str] = {}
        folders: dict[tuple[str, str], tuple[Path, bool] | str] = {}
        answers: dict[str, Place | LeftAlone] = {}
        for asset_id in wanted:
            locations = located.get(asset_id, []) if asset_id in visible else []
            if location_id is not None:
                locations = [one for one in locations if one.id == location_id]
            refusal = _not_for_a_batch(locations)
            if refusal is not None:
                named = locations[0].filename if locations else ""
                answers[asset_id] = LeftAlone(refusal, named)
                continue
            location = locations[0]
            if location.root_id not in roots:
                try:
                    roots[location.root_id] = await self._writable_root(location.root_id)
                except OrganizeRefused as refused:
                    roots[location.root_id] = str(refused)
            root = roots[location.root_id]
            if isinstance(root, str):
                answers[asset_id] = LeftAlone(root, location.filename)
                continue
            parent = _parent_rel_path(location.rel_path)
            key = (root.id, parent)
            if key not in folders:
                folders[key] = await self._folder_of(Path(root.abs_path), parent)
            folder = folders[key]
            if isinstance(folder, str):
                answers[asset_id] = LeftAlone(folder, location.filename)
                continue
            answers[asset_id] = Place(location=location, directory=folder[0], remote=folder[1])
        return answers

    async def _folder_of(self, root_path: Path, parent: str) -> tuple[Path, bool] | str:
        """One folder of a batch on disk, whether Sift may write in it, and whether it is remote."""
        try:
            directory = await self._confined(root_path, root_path / parent)
            await self._check_writable(directory)
            return directory, await ask(directory, partial(is_remote, directory))
        except OrganizeRefused as refused:
            return str(refused)
        except StoppedAnswering:
            return NOT_ANSWERING

    async def last_move(self, asset_id: str) -> str | None:
        """The id of the most recent move of this asset that has not been taken back."""
        latest = await self.undoable(asset_id)
        return None if latest is None else latest[0]

    async def copies(self, asset_id: str, *, actor: Viewer) -> list[tuple[Location, str | None]]:
        """Every place this file is stored, with why that copy cannot be renamed or moved (None
        when it can), for an admin who can see it; none for anyone else."""
        if not actor.is_admin or await self._access.open_asset(actor, asset_id) is None:
            return []
        answers = []
        for location in await self._content.locations(asset_id):
            answer = await self.organizability(asset_id, actor=actor, location_id=location.id)
            answers.append((location, answer.reason))
        return answers

    async def organizability(
        self, asset_id: str, *, actor: Viewer, location_id: str | None = None
    ) -> Organizability:
        """Whether this user can rename or move this asset's file, asking what the operations ask."""
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)
        if not actor.is_admin:
            return Organizability(False, "Only an admin can rename or move files.")
        try:
            location, _root = await self._target(asset_id, location_id, actor)
            await self._check_writable((await self._path_of(location)).parent)
        except OrganizeRefused as refusal:
            return Organizability(False, str(refusal))
        except StoppedAnswering:
            return Organizability(False, NOT_ANSWERING)
        return Organizability(True)

    # --- producing a new file beside an existing one ------------------------------------------
    #
    # A produced file is a write into a library, so it goes through the same refusals and the same
    # claim-then-move as a rename, in three calls around the encode.

    async def writable_beside(
        self, asset_id: str, *, actor: Viewer, location_id: str | None = None
    ) -> str | None:
        """Whether a produced file could be written beside this one; the reason it could not, or None."""
        answer = await self.organizability(asset_id, actor=actor, location_id=location_id)
        return (
            None
            if answer.can_organize
            else (answer.reason or "Sift can't write to this file's folder.")
        )

    async def name_taken_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> bool:
        """Whether something is already called this beside that file: shown early, settled by `keep`."""
        destination = await self._beside(asset_id, filename, actor, location_id)
        return await ask(destination.parent, partial(os.path.exists, system_path(destination)))

    async def _beside(
        self, asset_id: str, filename: str, actor: Viewer, location_id: str | None
    ) -> Path:
        """Where a produced file called `filename` would land beside `asset_id`."""
        location, root = await self._target(asset_id, location_id, actor)
        name = check_filename(filename)
        root_path = Path(root.abs_path)
        folder = subtree_prefix(_parent_rel_path(location.rel_path))
        try:
            rel_path = check_rel_path(folder + name)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Sift can't use that name for a file. Choose a different name."
            ) from refusal
        wanted = root_path / rel_path
        if too_long(wanted) and not await self._written_past_the_limit(wanted):
            raise OrganizeRefused(NAME_TOO_LONG)
        return await self._confined(root_path, wanted)

    async def _written_past_the_limit(self, wanted: Path) -> bool:
        """Whether Sift writes a file whose path is over the limit there: on a fixed disk of this
        PC. A share or any other disk has not been tried, so a copy there is still refused."""
        fixed = partial(on_a_fixed_disk, wanted.parent)
        return not name_too_long(wanted) and await ask(wanted.parent, fixed)

    async def stage_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> Staged:
        """Settle whether a produced file may be written beside this one, and say where to build it.

        The same checks as a rename, in the same order; the free name is checked now as a courtesy.
        """
        location, root = await self._target(asset_id, location_id, actor)
        name = check_filename(filename)
        root_path = Path(root.abs_path)
        destination = await self._beside(asset_id, filename, actor, location_id)
        rel_path = str(destination.relative_to(root_path).as_posix())
        await self._check_writable(destination.parent)

        if await ask(destination.parent, partial(os.path.exists, system_path(destination))):
            raise NameTaken(_choose_another(name))

        working = await self._confined(root_path, destination.parent / working_name(new_id()))
        return Staged(
            asset_id=location.asset_id,
            location_id=location.id,
            root_id=root.id,
            folder_id=location.folder_id,
            rel_path=rel_path,
            filename=name,
            working=working,
        )

    async def keep(self, staged: Staged) -> Placed:
        """Give the finished file its real name, or refuse. Never overwrites; nothing is recorded as a
        move.
        """
        root = await self._writable_root(staged.root_id)
        root_path = Path(root.abs_path)
        destination = await self._confined(root_path, root_path / staged.rel_path)
        await self._check_writable(destination.parent)
        # A produced file keeps no place tag; `working` is the scratch file, never a library file.
        await heard(
            staged.working,
            lambda waited: places.remove_places_from_own(HeardPath(staged.working, waited)),
        )
        await rename_file(
            claim_and_move,
            staged.working,
            destination,
            undo=partial(_unlink_quietly, destination),
        )
        log.info("organize.produced", asset_id=staged.asset_id, root_id=staged.root_id)
        return Placed(
            root_id=staged.root_id,
            folder_id=staged.folder_id,
            rel_path=staged.rel_path,
            filename=staged.filename,
            path=destination,
        )

    async def discard(self, staged: Staged) -> None:
        """Clear up a scratch file whose work did not finish; silent when there is nothing there."""
        await clear(staged.working, _unlink_quietly)

    async def _relocate(
        self,
        location: Location,
        root: Root,
        *,
        to_rel_path: str,
        to_folder_id: str | None,
        kind: MoveKind,
        mover: str | None,
        record: bool = True,
        reason: str | None = None,
        batched: bool = False,
        made: Sequence[str] = (),
    ) -> Organized:
        """Move one file and repoint its index entry. The single path every operation takes.

        Both ends are confined by their real, symlink-followed paths. The disk moves first: a failed
        index write after it leaves a file the next scan reconnects.
        """
        if location.inside_an_archive:
            raise OrganizeRefused(INSIDE_AN_ARCHIVE)
        # Before anything moves: the path must be one the column will store.
        try:
            to_rel_path = check_rel_path(to_rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Sift can't use that name for a file. Choose a different name."
            ) from refusal

        root_path = Path(root.abs_path)
        source = await self._path_of(location)
        destination = await self._confined(root_path, root_path / to_rel_path)

        # Both ends, which can differ in whether Sift may write.
        await self._check_writable(source.parent)
        await self._check_writable(destination.parent)

        if await self._same_disk(source, destination):
            # A move keeps the name the file has, so there is no other name to choose.
            taken = _choose_another if kind == "rename" else name_taken
            move = partial(claim_and_move, taken=taken)
            with being_moved(location.root_id, location.rel_path) as let_go:
                await once_free(move, source, destination, HeldOpen, let_go)
                moved = await self._content.relocate(
                    location.id, root_id=root.id, rel_path=to_rel_path, folder_id=to_folder_id
                )
        else:
            moved = await self._across_disks(
                location, source, destination, root.id, to_rel_path, to_folder_id
            )
        if moved is None:  # pragma: no cover - the row was read moments ago in the same request
            raise OrganizeRefused("That file is no longer in your library.")

        move_id = act_id = ""
        if record:
            move_id, act_id = await self._record(
                location,
                moved,
                kind=kind,
                mover=mover,
                reason=reason,
                batched=batched,
                made=made,
            )

        log.info(
            "organize.moved",
            asset_id=moved.asset_id,
            location_id=moved.id,
            kind=kind,
            recorded=record,
        )
        return Organized(
            asset_id=moved.asset_id,
            location_id=moved.id,
            filename=moved.filename,
            folder_id=moved.folder_id,
            move_id=move_id,
            act_id=act_id,
        )

    async def _across_disks(
        self,
        location: Location,
        source: Path,
        destination: Path,
        root_id: str,
        rel_path: str,
        folder: str | None,
    ) -> Location:
        """A move a rename cannot make: copied, checked, named, repointed, then removed."""
        if await ask(destination.parent, partial(os.path.lexists, system_path(destination))):
            raise OrganizeRefused(name_taken(destination.name), counted=SAME_NAME)
        try:
            return await self._transfers.move(
                location,
                source=source,
                destination=destination,
                to_root_id=root_id,
                to_rel_path=rel_path,
                to_folder_id=folder,
            )
        except TransferRefused as refused:
            raise OrganizeRefused(str(refused), counted=refused.counted) from refused

    async def settle_moves(self) -> int:
        """Finish or take back the moves between disks a stop interrupted; how many are left."""
        return await self._transfers.recover()

    async def keep_settling(self, stop: asyncio.Event) -> None:
        """`settle_moves` at the start and while any is left waiting for a disk."""
        await self._transfers.keep_settling(stop)

    async def _record(
        self,
        before: Location,
        after: Location,
        *,
        kind: MoveKind,
        mover: str | None,
        reason: str | None = None,
        batched: bool = False,
        made: Sequence[str] = (),
    ) -> tuple[str, str]:
        """Write the history line for a move, which can take it back; `mover` None is Sift's own.
        The move's id, and its App History line's or none."""
        move_id, act_id = new_id(), ""
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(
                *move_row(
                    move_id,
                    before,
                    after,
                    self.now(),
                    kind=kind,
                    mover=mover,
                    by_sift=mover is None,
                    reason=reason,
                )
            )
            if not batched:
                act_id = await record_act(
                    connection, move_id, before, after, kind=kind, by=mover, made=made
                )
        return move_id, act_id

    async def _unreachable(self, actor: Viewer, asset_id: str) -> OrganizeRefused:
        """Why this file could not be reached, asked only on refusal; the asker's own vault is told so."""
        if await conceals(self._access, actor, asset_id):
            return VaultLocked(VAULT_LOCKED)
        return NotFound(OUT_OF_REACH)

    async def _target(
        self, asset_id: str, location_id: str | None, actor: Viewer
    ) -> tuple[Location, Root]:
        """The file this operation is about, visibility settled before permission. See `_unreachable`."""
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)
        if not actor.is_admin:
            raise NotAllowed("Only an admin can rename or move files.")

        locations = await self._content.locations(asset_id)
        if location_id is not None:
            locations = [each for each in locations if each.id == location_id]
        if not locations:
            raise NotFound(OUT_OF_REACH)
        if len(locations) > 1:
            # The same bytes in two folders: which one is meant is not to be guessed.
            raise OrganizeRefused(
                "This file is in more than one folder. Choose which copy to rename or move."
            )

        location = locations[0]
        # Its path is a copy pulled out of the archive: a rename, a move or a file made beside it
        # would act on that copy.
        if location.inside_an_archive:
            raise OrganizeRefused(INSIDE_AN_ARCHIVE)
        return location, await self._writable_root(location.root_id)

    async def _writable_root(self, root_id: str) -> Root:
        """The root this file sits in, refused as a sentence when it has left the library."""
        try:
            return await require_root(self._library, root_id)
        except LibraryWriteRefused as refusal:
            raise OrganizeRefused(str(refusal)) from refusal

    async def _check_writable(self, directory: Path) -> None:
        """That the filesystem allows Sift to write in this folder, asked per folder."""
        try:
            await check_folder_may_change(directory)
        except LibraryWriteRefused as refusal:
            raise OrganizeRefused(str(refusal)) from refusal

    async def _confined(self, root: Path, candidate: Path) -> Path:
        try:
            return await ask(root, partial(confine, root, candidate))
        except PathEscape as escape:
            raise OrganizeRefused("Sift can't move this file to that location.") from escape

    async def _path_of(self, location: Location) -> Path:
        try:
            return await self._in_its_root(location, partial(self._content.path_of, location))
        except (LookupError, ValueError, ArchiveRefused) as failure:
            raise OrganizeRefused(NOT_WHERE_LAST_SEEN) from failure

    async def _in_its_root(self, location: Location, start: Callable[[], Awaitable[Path]]) -> Path:
        """Where a file is, asked of the library folder it is in."""
        return await answered(Path((await self._writable_root(location.root_id)).abs_path), start)

    async def _same_disk(self, source: Path, destination: Path) -> bool:
        """Both folders have answered a moment before, so the question is put to the target's."""
        return await ask(
            destination.parent, partial(same_filesystem, source.parent, destination.parent)
        )

    async def _reachable(self, root_path: Path) -> bool:
        try:
            return await ask(root_path, partial(os.path.isdir, system_path(root_path)))
        except StoppedAnswering:
            return False


#: Why a name somebody chose is refused for the length of the whole path it makes.
NAME_TOO_LONG = (
    "The file's full path would be too long for Windows to open, so choose a shorter name."
)


def _check_length(root: Root, rel_path: str) -> None:
    try:
        check_length(Path(root.abs_path) / rel_path)
    except TransferRefused as refused:
        raise OrganizeRefused(
            str(refused), counted=refused.counted, names=refused.names
        ) from refused


#: Why a Move to the folder a file is in does nothing.
ALREADY_THERE = "The file is already in that folder."

#: Why a file stored inside an archive is never renamed, moved or written beside.
INSIDE_AN_ARCHIVE = "The picture is inside an archive, so the name stays the same."

#: Why a file that has gone from its folder is left alone.
NOT_WHERE_LAST_SEEN = "Sift can't find the file in the folder where the file was last seen."

#: Why a batch leaves a file stored more than once alone, for one such file and for several.
SEVERAL_COPIES = (
    "The file is in more than one folder. Rename the file alone to choose which copy gets the new "
    "name."
)
SEVERAL_COPIES_EACH = (
    "Each one is in more than one folder. Rename one by itself to choose which copy gets the new "
    "name."
)


def _unlink_quietly(path: Path) -> None:
    """Remove a scratch file if it is there. Blocking, and called from a thread."""
    with contextlib.suppress(OSError):
        os.unlink(system_path(path))


def _not_for_a_batch(locations: Sequence[Location]) -> str | None:
    """Why a batch leaves a file with these locations alone, or None when it may rename it."""
    if not locations:
        return OUT_OF_REACH
    if len(locations) > 1:
        return SEVERAL_COPIES
    location = locations[0]
    if location.inside_an_archive:
        return INSIDE_AN_ARCHIVE
    if location.status is not LocationStatus.PRESENT:
        return NOT_WHERE_LAST_SEEN
    return None


def _parent_rel_path(rel_path: str) -> str:
    """The folder a path sits in, relative to the root; empty at the top of the root."""
    head, separator, _ = rel_path.rpartition("/")
    return head if separator else ""


#: The one thing in Sift that renames or moves a file somebody else put there.
ORGANIZER: Part[Organizer] = Part("organizer")
