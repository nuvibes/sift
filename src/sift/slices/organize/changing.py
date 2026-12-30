# SPDX-License-Identifier: AGPL-3.0-or-later
"""Move folder, for a folder inside a library folder: it becomes a library folder of its own at
the new place, and nothing changes but where its files are.

The change is a task of the move queue, one at a time with every other move. Its intent is written
first; then, in one write, the new library folder is registered, the folder rows become its own
keeping their ids, and what reached the folder from above (sharing, Hidden, import answers, a rule)
is given to it (`kernel.content.rehoming`). Its files then move by the engine a Move between disks
uses, small ones several at once (`flight`), each keeping its id. A stop before the registration
takes the change back; a stop after it finishes the change at the next start. Scans of both library
folders wait until it has finished, so neither sees a missing or a doubled file.

The way back is the same change: move the folder back, or Move folder again."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    FolderRow,
    LibraryError,
    LibraryStore,
    Location,
    LocationStatus,
    Root,
    RootKind,
    check_name,
    check_not_reserved,
    rehoming,
)
from sift.kernel.content.mounts import is_remote
from sift.kernel.content.transfers import FolderChange, FolderChanges, FolderStep
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import Ended, JobContext, JobHeld, JobQueue
from sift.kernel.library_write import LibraryWriteRefused, check_folder_may_change
from sift.kernel.log import get_logger
from sift.kernel.long_paths import real_path, system_path
from sift.slices.organize import transfer
from sift.slices.organize.asking import answered, ask
from sift.slices.organize.flight import Flight, Held
from sift.slices.organize.moving import (
    FOLDER_CHANGE,
    MOVE_FILES,
    TURN,
    _between,
    _Tally,
    cannot_take,
    held_by_the_target,
    pace_of,
    waited,
)
from sift.slices.organize.rules import RuleStore
from sift.slices.organize.service import NotFound, Organizer, OrganizeRefused

log = get_logger(__name__)

NO_FOLDER = "Sift can't find that folder."
WHOLE_LIBRARY_FOLDER = (
    "Sift can't move a whole library folder. Copy its files yourself, then use Change location on "
    "its row in Settings > Folders."
)
NOT_A_FULL_PATH = "Enter the whole path, starting with its drive or share."
INSIDE_ITSELF = "That's inside the folder itself. Choose a location outside the folder."
NOT_EMPTY = "There's already something there. Choose an empty folder, or a new one."
ALREADY_CHANGING = (
    "Sift is already moving a folder out of this library folder. Wait for that move to finish."
)
SCAN_RUNNING = (
    "A scan of this library folder is running. The move starts once the scan has finished."
)
STILL_THERE = "Sift will try again by itself."

#: Whether a scan of a library folder is running now, asked of the feature that runs scans.
Scanning = Callable[[str], Awaitable[bool]]

#: Told once a library folder is registered or has every file, and who asked for it: the watcher
#: and a scan follow it.
Arrived = Callable[[str, bool, str | None], Awaitable[None]]


async def _never_scanning(root_id: str) -> bool:
    del root_id
    return False


async def _nobody_told(root_id: str, finished: bool, asked_by: str | None) -> None:
    del root_id, finished, asked_by


@dataclass(frozen=True, slots=True)
class Asked:
    """A folder, the library folder it is in, and the place it would become a library folder."""

    folder: FolderRow
    root: Root
    target: Path

    @property
    def name(self) -> str:
        return check_name(self.target.name or str(self.target))


async def _asked_resolved(typed: str) -> Path:
    path = Path(typed.strip())
    if not typed.strip() or not path.is_absolute():
        raise OrganizeRefused(NOT_A_FULL_PATH)
    return Path(await ask(path, partial(real_path, path)))


def _empty_or_absent(target: Path) -> bool:
    if not os.path.lexists(system_path(target)):
        return True
    return os.path.isdir(system_path(target)) and not os.listdir(system_path(target))


class FolderChanger:
    """Folders becoming library folders of their own at another place, as tasks of the move queue."""

    def __init__(
        self,
        database: Database,
        organizer: Organizer,
        content: ContentStore,
        library: LibraryStore,
        queue: JobQueue,
        rules: RuleStore,
        settings: Settings,
        *,
        inherit: Sequence[rehoming.Inherit] = (),
        scanning: Scanning = _never_scanning,
        arrived: Arrived = _nobody_told,
    ) -> None:
        self._db = database
        self._organizer = organizer
        self._content = content
        self._library = library
        self._queue = queue
        self._rules = rules
        self._settings = settings
        self._inherit = tuple(inherit)
        self._scanning = scanning
        self._arrived = arrived
        self._changes = FolderChanges(database)
        #: The changes this process is carrying out now, which settling leaves alone.
        self._active: set[str] = set()
        #: Waits in a row per change, for a target that cannot take files.
        self._waits: dict[str, int] = {}

    # --- asking -------------------------------------------------------------------------------

    async def plan(self, folder_id: str, typed: str) -> Asked:
        """The folder and where it would go, or a refusal in one plain sentence. Reads the disk."""
        folder = await self._library.get_folder(folder_id)
        root = None if folder is None else await self._library.get_root(folder.root_id)
        if folder is None or root is None:
            raise NotFound(NO_FOLDER)
        if not folder.rel_path:
            raise OrganizeRefused(WHOLE_LIBRARY_FOLDER)
        target = await _asked_resolved(typed)
        base = Path(root.abs_path)
        source = await ask(base, partial(real_path, base / folder.rel_path))
        if target == Path(source) or Path(source) in target.parents:
            raise OrganizeRefused(INSIDE_ITSELF)
        roots = [(one.name, one.abs_path) for one in await self._library.roots()]
        refused = rehoming.overlap_refusal(target, roots)
        if refused is not None:
            raise OrganizeRefused(refused)
        try:
            await ask(target, partial(check_not_reserved, target, self._settings))
        except LibraryError as reserved:
            raise OrganizeRefused(str(reserved)) from reserved
        if not await ask(target, partial(_empty_or_absent, target)):
            raise OrganizeRefused(NOT_EMPTY)
        if await ask(base, partial(os.path.isdir, system_path(source))):
            try:
                await answered(base, partial(check_folder_may_change, Path(source)))
            except LibraryWriteRefused as refusal:
                raise OrganizeRefused(str(refusal)) from refusal
        return Asked(folder, root, target)

    async def start(self, folder_id: str, typed: str, *, by: str | None) -> str:
        """Write the intent and queue the change, after the checks it makes again when it runs;
        the task's id. From the intent on, scans of the library folder wait for the change."""
        asked = await self.plan(folder_id, typed)
        if await self._library.folder_moving(asked.root.id):
            raise OrganizeRefused(ALREADY_CHANGING)
        change = FolderChange(
            id=new_id(),
            folder_id=asked.folder.id,
            from_root_id=asked.root.id,
            from_rel_path=asked.folder.rel_path,
            to_root_id=new_id(),
            to_abs_path=str(asked.target),
            step=FolderStep.INTENT,
            made_target=False,
            requested_by=by,
        )
        await self._changes.begin(change, now=self._organizer.now())
        return await self._queue.enqueue(MOVE_FILES, _payload(change), requested_by=by)

    # --- the task -----------------------------------------------------------------------------

    async def run(self, context: JobContext) -> Ended | None:
        """Register the change if it is not yet, then move every file of the folder."""
        change_id = context.require_str(FOLDER_CHANGE, "This task needs the change it carries out.")
        self._active.add(change_id)
        try:
            change = await self._changes.get(change_id)
            if change is not None and change.step is FolderStep.INTENT:
                change = await self._register(context, change)
            return None if change is None else await self._carry(context, change)
        finally:
            self._active.discard(change_id)

    async def _register(self, context: JobContext, change: FolderChange) -> FolderChange | None:
        """The new place made, and the registration in one write; None, the change taken back
        and the task's note saying why, where it can no longer be made."""
        try:
            asked = await self.plan(change.folder_id, change.to_abs_path)
        except OrganizeRefused as refused:
            await self._take_back(change)
            await context.set_note(str(refused))
            return None
        if await self._scanning(change.from_root_id):
            raise JobHeld(SCAN_RUNNING, retry_in=waited(1))
        if not await ask(asked.target, partial(os.path.lexists, system_path(asked.target))):
            await self._changes.made_target(change.id, now=self._organizer.now())
            change = replace(change, made_target=True)
        await ask(asked.target, partial(os.makedirs, system_path(asked.target), exist_ok=True))
        remote = await ask(asked.target, partial(is_remote, asked.target))
        try:
            await self._write_registration(change, asked, remote)
        except LibraryError as refused:
            await self._take_back(change)
            await context.set_note(str(refused))
            return None
        await self._arrived(change.to_root_id, False, change.requested_by)
        log.info("organize.folder_registered", change_id=change.id, root_id=change.to_root_id)
        return replace(change, step=FolderStep.REGISTERED)

    async def _write_registration(self, change: FolderChange, asked: Asked, remote: bool) -> None:
        now = self._organizer.now()
        rule = await self._rules.reaching(change.folder_id, now=now)
        inherit = list(self._inherit)
        if rule is not None:
            statement, params = rule

            async def given(connection: Connection, _change: FolderChange) -> None:
                await connection.execute(statement, params)

            inherit.append(given)
        await rehoming.register(
            self._db,
            change,
            name=asked.name,
            kind=RootKind.NAS if remote else RootKind.LOCAL,
            now=now,
            inherit=inherit,
            then=FolderChanges.registered(change.id, now=now),
        )

    async def _take_back(self, change: FolderChange) -> None:
        """Forget a change that never registered; a new place Sift made is removed while empty."""
        if change.made_target:
            with contextlib.suppress(OSError):
                target = Path(change.to_abs_path)
                await ask(target, partial(os.rmdir, system_path(target)))
        await self._changes.finish(change.id)
        log.info("organize.folder_change_taken_back", change_id=change.id)

    # --- the files ----------------------------------------------------------------------------

    async def _carry(self, context: JobContext, change: FolderChange) -> Ended | None:
        """Every file of the folder to the new library folder, oldest first; then whatever is left
        in it that the library has no row for; then the empty folders it leaves."""
        target = await self._library.get_root(change.to_root_id)
        source = await self._library.get_root(change.from_root_id)
        if target is None or source is None:  # pragma: no cover - neither is removed while open
            raise JobHeld(transfer.NO_ROOM, retry_in=waited(1))
        prefix = change.from_rel_path + "/"
        located = await self._content.locations_under(change.from_root_id, change.from_rel_path)
        work = _work(located)
        tally = _Tally(context, total=sum(size or 0 for _one, size in work))
        await context.set_units(len(work))
        started = self._organizer.now()
        pace = await pace_of(target)
        try:
            async with Flight(pace) as flight:
                for one, size in work:
                    if await self._turn_over(context, started):
                        tally.gave_way = True
                        break
                    await _between(context)
                    to_rel_path = (one.archive_rel_path or one.rel_path)[len(prefix) :]
                    await flight.start(
                        partial(
                            held_by_the_target,
                            target,
                            partial(self._one, change, target, one, to_rel_path, size or 0, tally),
                        ),
                        size=size,
                        key=to_rel_path.casefold(),
                        room=partial(cannot_take, target, to_rel_path),
                    )
        except Held as held:
            self._held(change)
            raise JobHeld(str(held), retry_in=waited(self._waits[change.id])) from held
        if not tally.gave_way:
            await self._finish(change, source, tally)
        return tally.ended()

    async def _one(
        self,
        change: FolderChange,
        target: Root,
        one: Location,
        to_rel_path: str,
        size: int,
        tally: _Tally,
    ) -> None:
        """One file, or one archive with every picture in it, moved or left with the reason."""
        path = one.archive_rel_path or one.rel_path
        try:
            if one.archive_rel_path is not None:
                await self._organizer.move_archive_to(
                    change.from_root_id, path, root_id=target.id, rel_path=to_rel_path
                )
            elif one.status is LocationStatus.PRESENT and await self._there(one):
                await self._organizer.move_to(
                    one.id, root_id=target.id, rel_path=to_rel_path, record=False
                )
            else:
                await self._repoint_only(one, target, to_rel_path)
        except OrganizeRefused as refused:
            tally.stayed.add(refused.counted, str(refused))
            return
        await tally.moved([one.asset_id], size)

    async def _there(self, one: Location) -> bool:
        """Whether the file is on the disk: a file already missing moves as a row only."""
        source = await self._library.get_root(one.root_id)
        if source is None:  # pragma: no cover - its library folder is not removed while open
            return False
        base = Path(source.abs_path)
        return await ask(base, partial(os.path.lexists, system_path(base / one.rel_path)))

    async def _repoint_only(self, one: Location, target: Root, to_rel_path: str) -> None:
        parent = to_rel_path.rpartition("/")[0]
        folder = await self._library.folder_at(target.id, parent)
        await self._content.relocate(
            one.id,
            root_id=target.id,
            rel_path=to_rel_path,
            folder_id=None if folder is None else folder.id,
        )

    def _held(self, change: FolderChange) -> None:
        self._waits[change.id] = self._waits.get(change.id, 0) + 1

    async def _turn_over(self, context: JobContext, started: int) -> bool:
        """Whether the change has had its turn while another move waits: it goes again behind it."""
        if self._organizer.now() - started < TURN:
            return False
        if not any(one != context.payload for one in await self._queue.queued_payloads(MOVE_FILES)):
            return False
        await self._queue.enqueue(
            MOVE_FILES, dict(context.payload), dedupe=True, requested_by=context.job.requested_by
        )
        return True

    async def _carry_the_rest(
        self, old: Path, change: FolderChange, kept: set[str], tally: _Tally
    ) -> bool:
        """Move what has no row and remove the folders left empty, where Sift may write in the
        folder; whether it is gone."""
        try:
            await answered(old, partial(check_folder_may_change, old))
        except LibraryWriteRefused as refusal:
            tally.stayed.add(refusal.counted, str(refusal))
            return False
        _moved, stayed = await transfer.carry_the_loose(
            old, Path(change.to_abs_path), change.id, kept
        )
        tally.stayed.add_all(stayed)
        return await transfer.prune(old)

    async def _finish(self, change: FolderChange, source: Root, tally: _Tally) -> None:
        """What has no row moves too, the folders left empty go, and the change is done; while
        anything stays, the task waits and tries again."""
        old = Path(source.abs_path) / change.from_rel_path
        kept = {
            (one.archive_rel_path or one.rel_path)[len(change.from_rel_path) + 1 :]
            for one in await self._content.locations_under(
                change.from_root_id, change.from_rel_path
            )
        }
        if await ask(Path(source.abs_path), partial(os.path.isdir, system_path(old))):
            gone = await self._carry_the_rest(old, change, kept, tally)
        else:
            gone = True
        if kept or not gone:
            self._held(change)
            said = tally.stayed.words() or STILL_THERE
            raise JobHeld(f"{said} {STILL_THERE}", retry_in=waited(self._waits[change.id]))
        await self._changes.finish(change.id)
        self._waits.pop(change.id, None)
        await self._arrived(change.to_root_id, True, change.requested_by)
        log.info("organize.folder_changed", change_id=change.id)

    # --- settling -----------------------------------------------------------------------------

    async def settle(self) -> int:
        """Queue again every open change a stop left without its task, to finish it; how many
        are still open. A change that can no longer be made is taken back when its task runs."""
        left = 0
        for change in await self._changes.open():
            left += 1
            payload = _payload(change)
            if change.id in self._active or await self._queue.is_live(MOVE_FILES, payload):
                continue
            await self._queue.enqueue(MOVE_FILES, payload, requested_by=change.requested_by)
            log.info("organize.folder_change_resumed", change_id=change.id)
        return left


def _payload(change: FolderChange) -> dict[str, object]:
    """The task's payload: the change, whose row says everything else."""
    return {FOLDER_CHANGE: change.id}


def _work(located: Sequence[Location]) -> list[tuple[Location, int | None]]:
    """What moves, oldest first: each file, and each archive once by its first picture, its size
    not known here, so it goes alone."""
    work: list[tuple[Location, int | None]] = []
    archives: set[str] = set()
    for one in located:
        if one.archive_rel_path is None:
            work.append((one, one.size_bytes or 0))
        elif one.archive_rel_path not in archives:
            archives.add(one.archive_rel_path)
            work.append((one, None))
    return work
