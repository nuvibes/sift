# SPDX-License-Identifier: AGPL-3.0-or-later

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

MAX_FILENAME_LENGTH = filenames.MAX_FILENAME_LENGTH


class OrganizeRefused(LibraryWriteRefused):
    status = 409


class HeldOpen(OrganizeRefused):
    pass


class NameTaken(OrganizeRefused, JobFailedPermanently):
    pass


class NotFound(OrganizeRefused):
    status = 404


class NotAllowed(OrganizeRefused):
    status = 403


class VaultLocked(NotFound, ConcealedByVault):
    status = 423
    says = VAULT_LOCKED


@dataclass(frozen=True, slots=True)
class Organized:
    asset_id: str
    location_id: str
    filename: str
    folder_id: str | None
    move_id: str
    act_id: str = ""
    left_by_rules: bool = False


@dataclass(frozen=True, slots=True)
class Place:
    location: Location
    directory: Path
    remote: bool


@dataclass(frozen=True, slots=True)
class LeftAlone:
    reason: str
    filename: str = ""


@dataclass(frozen=True, slots=True)
class Organizability:
    can_organize: bool
    reason: str | None = None


def check_filename(name: str) -> str:
    try:
        return filenames.check_filename(name)
    except filenames.InvalidFilename as refused:
        raise OrganizeRefused(str(refused)) from refused


def _choose_another(name: str) -> str:
    return (
        f'A file or folder named "{name}" already exists in that folder. Choose a different name.'
    )


def claim_and_move(
    source: Path, destination: Path, *, taken: Callable[[str], str] = _choose_another
) -> None:
    # quirk: os.replace overwrites a file that already has the new name, without an error
    try:
        handle = os.open(system_path(destination), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exists:
        raise NameTaken(taken(destination.name), counted=SAME_NAME) from exists
    except OSError as failure:
        raise OrganizeRefused(
            f"Sift couldn't move the file to that folder {because(failure)}. Check the"
            " folder's permissions."
        ) from failure
    os.close(handle)

    try:
        os.replace(system_path(source), system_path(destination))
    except OSError as failure:
        with contextlib.suppress(OSError):
            os.unlink(system_path(destination))
        if held_open(failure):
            raise HeldOpen(OPEN[0], counted=OPEN[1]) from failure
        if isinstance(failure, FileNotFoundError):
            raise OrganizeRefused(GONE, counted=GONE_MANY) from failure
        raise OrganizeRefused(
            f"Sift couldn't move that file {because(failure)}. Check its folder's permissions."
        ) from failure


class Organizer:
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
        location, root = await self._target(asset_id, location_id, actor)
        filename = check_filename(new_name)
        kept = Path(location.filename).suffix
        if kept and not Path(filename).suffix:
            filename += kept
        if too_long(Path(root.abs_path) / Path(location.rel_path).with_name(filename)):
            raise OrganizeRefused(NAME_TOO_LONG)
        if filename == location.filename:
            raise OrganizeRefused("The file already has that name.")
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
        location, root = await self._target(asset_id, location_id, actor)
        if not folder_id:
            raise OrganizeRefused("Choose a destination folder.")
        folder = await self._library.get_folder(folder_id)
        if folder is None:
            raise NotFound("Sift can't find that folder.")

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
        location = await self._content.location(location_id)
        if location is None:
            raise NotFound(OUT_OF_REACH)
        root = await self._writable_root(root_id)
        try:
            rel_path = check_rel_path(rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Windows doesn't allow that filename. Choose a different name."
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
        members = await self._content.archive_members(from_root_id, archive_rel_path)
        if not members:
            raise NotFound(OUT_OF_REACH)
        root = await self._writable_root(root_id)
        try:
            rel_path = check_rel_path(rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Windows doesn't allow that filename. Choose a different name."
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
        try:
            return await self._in_its_root(member, partial(self._content.container_path_of, member))
        except (LookupError, ValueError) as failure:
            raise OrganizeRefused(NOT_WHERE_LAST_SEEN) from failure

    async def undo(self, move_id: str, *, actor: Viewer) -> Organized:
        if not actor.is_admin:
            raise NotAllowed("Only admins can undo a move.")

        row = await self._db.fetch_one(MOVE_ROW, (move_id,))
        if row is None:
            raise NotFound("There's nothing to undo.")
        if row["undone_at"] is not None:
            raise OrganizeRefused("That move was already undone.")

        location = await self._content.location(str(row["location_id"]))
        if location is None:
            raise OrganizeRefused(
                "That file isn't in your library anymore, so you can't undo this."
            )

        if str(row["to_rel_path"]) != location.rel_path or str(row["root_id"]) != location.root_id:
            raise OrganizeRefused(
                "That file has moved again since. Undo the most recent move first."
            )

        if row["asset_id"] is not None and str(row["asset_id"]) != location.asset_id:
            raise OrganizeRefused("That file changed after it moved, so Sift can't move it back.")

        root = await self._writable_root(await self._source_root_id(row))
        back = str(row["from_rel_path"])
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
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(MARK_UNDONE, (self.now(), move_id))
            await take_back(connection, row, self.now())
        log.info("organize.undone", move_id=move_id, asset_id=undone.asset_id)
        return await self._after_a_rules_undo(row, undone)

    async def _after_a_rules_undo(self, row: Row, undone: Organized) -> Organized:
        if not row["moved_by_sift"] or row["kind"] != "move":
            return undone
        if (left := await self._library.get_root(str(row["root_id"]))) is not None:
            made = await self._made.on_the_way_of(undone.asset_id, str(row["id"]))
            await self._made.remove(left, made)
        return replace(undone, left_by_rules=True)

    async def _source_root_id(self, row: Row) -> str:
        if row["from_root_id"] is not None:
            return str(row["from_root_id"])
        if row["from_folder_id"] is not None:
            folder = await self._library.get_folder(str(row["from_folder_id"]))
            if folder is not None:
                return folder.root_id
        return str(row["root_id"])

    async def _check_way_back(self, root: Root, rel_path: str, *, remake: bool = False) -> None:
        root_path = Path(root.abs_path)
        if not await self._reachable(root_path):
            raise OrganizeRefused(
                f"Sift can't connect to the library folder '{root.name}'. Check that its drive is"
                " connected."
            )
        try:
            back = check_rel_path(rel_path)
        except ValueError as refusal:  # pragma: no cover
            raise OrganizeRefused(
                "Windows doesn't allow that filename. Choose a different name."
            ) from refusal
        destination = await self._confined(root_path, root_path / back)
        if remake:
            await self._made_way(root, back)
        if not await ask(root_path, partial(os.path.isdir, system_path(destination.parent))):
            raise OrganizeRefused(
                "The file's original folder doesn't exist anymore, so Sift can't move it back."
            )
        if await ask(destination.parent, partial(os.path.lexists, system_path(destination))):
            raise OrganizeRefused(
                f'A file or folder named "{destination.name}" is in the original location. Move'
                " or rename it first."
            )

    async def _folder_back(self, root: Root, rel_path: str, recorded: object) -> str | None:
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
        row = await self._db.fetch_one(LATEST_FOR_ASSET, (asset_id,))
        if row is None:
            return None
        return str(row["id"]), "rename" if row["kind"] == "rename" else "move"

    async def naming_facts(self, asset_ids: Sequence[str]) -> dict[str, dict[str, object]]:
        return await self._content.naming_facts(asset_ids)

    async def places(
        self, asset_ids: Sequence[str], *, actor: Viewer, location_id: str | None = None
    ) -> dict[str, Place | LeftAlone]:
        wanted = list(dict.fromkeys(asset_ids))
        if not actor.is_admin:
            return dict.fromkeys(wanted, LeftAlone("Only admins can rename or move files."))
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
        try:
            directory = await self._confined(root_path, root_path / parent)
            await self._check_writable(directory)
            return directory, await ask(directory, partial(is_remote, directory))
        except OrganizeRefused as refused:
            return str(refused)
        except StoppedAnswering:
            return NOT_ANSWERING

    async def last_move(self, asset_id: str) -> str | None:
        latest = await self.undoable(asset_id)
        return None if latest is None else latest[0]

    async def copies(self, asset_id: str, *, actor: Viewer) -> list[tuple[Location, str | None]]:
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
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)
        if not actor.is_admin:
            return Organizability(False, "Only admins can rename or move files.")
        try:
            location, _root = await self._target(asset_id, location_id, actor)
            await self._check_writable((await self._path_of(location)).parent)
        except OrganizeRefused as refusal:
            return Organizability(False, str(refusal))
        except StoppedAnswering:
            return Organizability(False, NOT_ANSWERING)
        return Organizability(True)

    async def writable_beside(
        self, asset_id: str, *, actor: Viewer, location_id: str | None = None
    ) -> str | None:
        answer = await self.organizability(asset_id, actor=actor, location_id=location_id)
        return (
            None
            if answer.can_organize
            else (answer.reason or "Sift doesn't have permission to change files in this folder.")
        )

    async def name_taken_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> bool:
        destination = await self._beside(asset_id, filename, actor, location_id)
        return await ask(destination.parent, partial(os.path.exists, system_path(destination)))

    async def _beside(
        self, asset_id: str, filename: str, actor: Viewer, location_id: str | None
    ) -> Path:
        location, root = await self._target(asset_id, location_id, actor)
        name = check_filename(filename)
        root_path = Path(root.abs_path)
        folder = subtree_prefix(_parent_rel_path(location.rel_path))
        try:
            rel_path = check_rel_path(folder + name)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Windows doesn't allow that filename. Choose a different name."
            ) from refusal
        wanted = root_path / rel_path
        if too_long(wanted) and not await self._written_past_the_limit(wanted):
            raise OrganizeRefused(NAME_TOO_LONG)
        return await self._confined(root_path, wanted)

    async def _written_past_the_limit(self, wanted: Path) -> bool:
        fixed = partial(on_a_fixed_disk, wanted.parent)
        return not name_too_long(wanted) and await ask(wanted.parent, fixed)

    async def stage_beside(
        self, asset_id: str, *, filename: str, actor: Viewer, location_id: str | None = None
    ) -> Staged:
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
        root = await self._writable_root(staged.root_id)
        root_path = Path(root.abs_path)
        destination = await self._confined(root_path, root_path / staged.rel_path)
        await self._check_writable(destination.parent)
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
        if location.inside_an_archive:
            raise OrganizeRefused(INSIDE_AN_ARCHIVE)
        try:
            to_rel_path = check_rel_path(to_rel_path)
        except ValueError as refusal:
            raise OrganizeRefused(
                "Windows doesn't allow that filename. Choose a different name."
            ) from refusal

        root_path = Path(root.abs_path)
        source = await self._path_of(location)
        destination = await self._confined(root_path, root_path / to_rel_path)

        await self._check_writable(source.parent)
        await self._check_writable(destination.parent)

        if await self._same_disk(source, destination):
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
        if moved is None:  # pragma: no cover
            raise OrganizeRefused("That file isn't in your library anymore.")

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
        return await self._transfers.recover()

    async def keep_settling(self, stop: asyncio.Event) -> None:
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
        if await conceals(self._access, actor, asset_id):
            return VaultLocked(VAULT_LOCKED)
        return NotFound(OUT_OF_REACH)

    async def _target(
        self, asset_id: str, location_id: str | None, actor: Viewer
    ) -> tuple[Location, Root]:
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)
        if not actor.is_admin:
            raise NotAllowed("Only admins can rename or move files.")

        locations = await self._content.locations(asset_id)
        if location_id is not None:
            locations = [each for each in locations if each.id == location_id]
        if not locations:
            raise NotFound(OUT_OF_REACH)
        if len(locations) > 1:
            raise OrganizeRefused(
                "You have this file in more than one folder. Choose which copy to rename or move."
            )

        location = locations[0]
        if location.inside_an_archive:
            raise OrganizeRefused(INSIDE_AN_ARCHIVE)
        return location, await self._writable_root(location.root_id)

    async def _writable_root(self, root_id: str) -> Root:
        try:
            return await require_root(self._library, root_id)
        except LibraryWriteRefused as refusal:
            raise OrganizeRefused(str(refusal)) from refusal

    async def _check_writable(self, directory: Path) -> None:
        try:
            await check_folder_may_change(directory)
        except LibraryWriteRefused as refusal:
            raise OrganizeRefused(str(refusal)) from refusal

    async def _confined(self, root: Path, candidate: Path) -> Path:
        try:
            return await ask(root, partial(confine, root, candidate))
        except PathEscape as escape:
            raise OrganizeRefused("Sift can't move the file to that location.") from escape

    async def _path_of(self, location: Location) -> Path:
        try:
            return await self._in_its_root(location, partial(self._content.path_of, location))
        except (LookupError, ValueError, ArchiveRefused) as failure:
            raise OrganizeRefused(NOT_WHERE_LAST_SEEN) from failure

    async def _in_its_root(self, location: Location, start: Callable[[], Awaitable[Path]]) -> Path:
        return await answered(Path((await self._writable_root(location.root_id)).abs_path), start)

    async def _same_disk(self, source: Path, destination: Path) -> bool:
        return await ask(
            destination.parent, partial(same_filesystem, source.parent, destination.parent)
        )

    async def _reachable(self, root_path: Path) -> bool:
        try:
            return await ask(root_path, partial(os.path.isdir, system_path(root_path)))
        except StoppedAnswering:
            return False


NAME_TOO_LONG = "The file's full path is too long for Windows. Choose a shorter name."


def _check_length(root: Root, rel_path: str) -> None:
    try:
        check_length(Path(root.abs_path) / rel_path)
    except TransferRefused as refused:
        raise OrganizeRefused(
            str(refused), counted=refused.counted, names=refused.names
        ) from refused


ALREADY_THERE = "The file is already in that folder."

INSIDE_AN_ARCHIVE = "The picture is inside a .zip file, so Sift can't rename the picture."

NOT_WHERE_LAST_SEEN = "Sift couldn't find the file in the folder."

SEVERAL_COPIES = "The file is in more than one folder. Rename the file separately to choose which copy to change."
SEVERAL_COPIES_EACH = (
    "You have each of these files in more than one folder. Rename them one at a time"
    " to choose which copy to change."
)


def _unlink_quietly(path: Path) -> None:
    with contextlib.suppress(OSError):
        os.unlink(system_path(path))


def _not_for_a_batch(locations: Sequence[Location]) -> str | None:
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
    head, separator, _ = rel_path.rpartition("/")
    return head if separator else ""


ORGANIZER: Part[Organizer] = Part("organizer")
