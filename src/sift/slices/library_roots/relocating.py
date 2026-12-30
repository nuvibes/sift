# SPDX-License-Identifier: AGPL-3.0-or-later
"""Change location: library folders whose files were copied to other storage, pointed there
together, keeping everything Sift knows about every file. Sift copies, moves and deletes nothing.

The check (`relocation_check`) lists the new place first; the change writes down the sizes and
modified times it found and the switch points the folders there; the times then follow a page per
write (`relocation_owed`), so the scan after it finds every file unchanged even where the copy did
not keep the dates, and nothing is read again."""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath

from sift.kernel.content.library import (
    FolderNotAnswering,
    LibraryError,
    LibraryStore,
    Root,
    RootKind,
)
from sift.kernel.content.mounts import is_remote
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage
from sift.slices.library_roots import relocation_owed as owed
from sift.slices.library_roots.relocation_check import (
    Check,
    FolderCheck,
    new_check,
    run_check,
)
from sift.slices.library_roots.relocation_owed import under as under

log = get_logger(__name__)

#: How many finished checks are kept for a change to be made from.
_CHECKS_KEPT = 4

_SCANS_RUNNING = (
    "SELECT payload FROM jobs WHERE type IN ('scan', 'scan_count', 'library_reconcile') "
    "AND state = 'running'"
)

_RECORD_MOVE = """
INSERT INTO library_root_moves
  (id, root_id, from_path, to_path, from_start, to_start, moved_by, moved_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""
_LAST_CHANGE = """
SELECT m.id, m.root_id, m.from_path, m.to_path, m.from_start, m.to_start, m.moved_at
  FROM library_root_moves m
 WHERE m.id = (SELECT id FROM library_root_moves ORDER BY moved_at DESC, rowid DESC LIMIT 1)
"""


class RelocationRefused(LibraryError):
    """A change of location that cannot be made, in words for the person asking."""


@dataclass(frozen=True, slots=True)
class Planned:
    root: Root
    new_path: Path


@dataclass(frozen=True, slots=True)
class LastChange:
    id: str
    moved_at: int
    from_start: str
    to_start: str
    roots: tuple[str, ...]


def start_of(typed: str) -> Path:
    """A start typed by a person, as a full path, or a refusal."""
    cleaned = typed.strip()
    path = Path(cleaned)
    if not cleaned or not path.is_absolute():
        raise RelocationRefused(
            f"'{cleaned}' isn't a full path. Enter the whole path, starting with its drive or "
            "share."
        )
    return path


def drive_named[P: PurePath](path: P, real: Callable[[str], str], seen: dict[str, P]) -> P:
    """Where a path on a drive letter is on the share the letter points to, or the path itself.
    A share is asked once a drive, and only for a letter: a path naming a share is as it says."""
    anchor = path.anchor
    if anchor[1:2] != ":":
        return path
    if anchor not in seen:
        seen[anchor] = type(path)(real(anchor))
    return seen[anchor] / path.relative_to(anchor)


@waits_on_storage
def plan(
    roots: Sequence[Root],
    old_start: str,
    new_start: str,
    *,
    hidden: set[str],
    real: Callable[[str], str] = os.path.realpath,
) -> list[Planned]:
    """Every library folder under the old start with where it would be under the new one. A
    folder in `hidden` is not offered. Blocking: a drive letter is asked which share it names, so
    `Z:\\Stash` finds folders added as `\\\\NAS\\Stash`, and the other way round."""
    old, new = start_of(old_start), start_of(new_start)
    if under(old, new) == Path() and under(new, old) == Path():
        raise RelocationRefused(
            "The old and the new location are the same. Choose a different new location."
        )
    seen: dict[str, Path] = {}
    olds = (old, drive_named(old, real, seen))
    planned: list[Planned] = []
    for root in roots:
        if root.id in hidden:
            continue
        here = Path(root.abs_path)
        places = (here, drive_named(here, real, seen))
        found = [under(start, place) for start in olds for place in places]
        below = next((one for one in found if one is not None), None)
        if below is not None:
            planned.append(Planned(root=root, new_path=new / below))
    return planned


class Relocations:
    """The checks in hand, and the change made from one. One per application."""

    def __init__(
        self,
        database: Database,
        library: LibraryStore,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._library = library
        self._clock = clock
        self._checks: dict[str, Check] = {}
        #: The times of the last change still being written onto its rows, a page per write.
        self.settling: asyncio.Future[int] | None = None

    async def start(self, planned: Sequence[Planned], *, old_start: str, new_start: str) -> Check:
        """Check the new places in the background; any check still running is stopped."""
        if not planned:
            raise RelocationRefused("There's no library folder in the old location.")
        for running in self._checks.values():
            running.stop.set()
        folders = [
            FolderCheck(
                root_id=one.root.id,
                name=one.root.name,
                old_path=Path(one.root.abs_path),
                new_path=one.new_path,
            )
            for one in planned
        ]
        check = new_check(folders, old_start=old_start, new_start=new_start)
        check.task = asyncio.ensure_future(run_check(self._db, self._library, check))
        self._checks[check.id] = check
        while len(self._checks) > _CHECKS_KEPT:
            oldest = next(iter(self._checks))
            self._checks.pop(oldest).stop.set()
        return check

    def get(self, check_id: str) -> Check | None:
        return self._checks.get(check_id)

    def cancel(self, check_id: str) -> bool:
        check = self._checks.get(check_id)
        if check is None:
            return False
        check.stop.set()
        return True

    async def close(self) -> None:
        """Stop every check and wait for it, so nothing lists a share after Sift stops. Times
        still owed stay owed, and the folder's next scan pays them first."""
        for check in self._checks.values():
            check.stop.set()
        if self.settling is not None:
            self.settling.cancel()
        waited = [check.task for check in self._checks.values() if check.task is not None]
        await asyncio.gather(*waited, *filter(None, [self.settling]), return_exceptions=True)

    async def scans_running(self, root_ids: set[str]) -> bool:
        rows = await self._db.fetch_all(_SCANS_RUNNING)
        return any(json.loads(row["payload"]).get("root_id") in root_ids for row in rows)

    async def _refuse_while_busy(self, chosen: Sequence[FolderCheck]) -> None:
        """Refused while a scan reads one of the folders, or a folder of one changes location."""
        if await self.scans_running({folder.root_id for folder in chosen}):
            raise RelocationRefused(
                "A scan of one of these folders is running. Change the location once the scan "
                "has finished, or cancel the scan in Settings > Tasks and Activity."
            )
        for folder in chosen:
            if await self._library.folder_moving(folder.root_id):
                raise RelocationRefused(
                    f"A folder inside {folder.name} is still moving. Change the "
                    f"location of {folder.name} once that move has finished."
                )

    async def apply(
        self, check_id: str, root_ids: Sequence[str], *, go_on: bool, moved_by: str | None
    ) -> list[Root]:
        """Change the location of the chosen folders of a finished check, together or not at all."""
        check = self._checks.get(check_id)
        if check is None:
            raise RelocationRefused("That check has expired. Check the new location again.")
        if check.state != "done":
            raise RelocationRefused(
                "Wait for the check to finish, or check the new location again."
            )
        by_root = {folder.root_id: folder for folder in check.folders}
        chosen = [by_root[root_id] for root_id in dict.fromkeys(root_ids) if root_id in by_root]
        if not chosen:
            raise RelocationRefused("Choose at least one library folder.")
        refused = [folder.name for folder in chosen if folder.verdict == "refused"]
        if refused:
            raise RelocationRefused(
                f"The new location doesn't hold the files of {refused[0]}. Leave {refused[0]} "
                "out, or finish the copy and check again."
            )
        if not go_on and any(folder.verdict == "some_missing" for folder in chosen):
            raise RelocationRefused(
                "Some files aren't at the new location. Tick Go on without the missing files to "
                "continue."
            )
        await self._refuse_while_busy(chosen)
        moves = {
            folder.root_id: (
                folder.new_path,
                RootKind.NAS if is_remote(folder.new_path) else RootKind.LOCAL,
            )
            for folder in chosen
        }
        now = int(self._clock())
        change_id = new_id()

        async def record(connection: Connection) -> None:
            for folder in chosen:
                await connection.execute(
                    _RECORD_MOVE,
                    (
                        change_id,
                        folder.root_id,
                        str(folder.old_path),
                        str(folder.new_path),
                        check.old_start,
                        check.new_start,
                        moved_by,
                        now,
                    ),
                )

        moved = await self._switch(change_id, chosen, moves, record)
        self._checks.pop(check_id, None)
        self.settling = asyncio.ensure_future(owed.settle(self._db, self._library, list(moves)))
        return moved

    async def _switch(
        self,
        change_id: str,
        chosen: Sequence[FolderCheck],
        moves: dict[str, tuple[Path, RootKind]],
        record: Callable[[Connection], Awaitable[None]],
    ) -> list[Root]:
        """What the change owes written down a page per write, then the switch itself, with the
        folders held against a scan paying what they owe in between."""
        places = [(folder.root_id, folder.old_path, folder.new_path) for folder in chosen]
        async with owed.holding(moves):
            # What an earlier change still owes is paid first: its times are of its own place.
            for root_id in moves:
                await owed.settle_held(self._db, self._library, root_id)
            await owed.write_down(
                self._db,
                [
                    *(row for folder in chosen for row in owed.owed_for(change_id, folder)),
                    *await owed.waiting_owed(self._db, change_id, places),
                ],
            )
            try:
                return await self._library.relocate_roots(moves, inside=record)
            except LibraryError as refusal:
                # Owed rows no change claims: dropped, a page per write.
                for root_id in moves:
                    await owed.settle_held(self._db, self._library, root_id)
                if isinstance(refusal, FolderNotAnswering):
                    raise
                raise RelocationRefused(str(refusal)) from refusal

    async def last(self) -> LastChange | None:
        rows = await self._db.fetch_all(_LAST_CHANGE)
        if not rows:
            return None
        first = rows[0]
        return LastChange(
            id=str(first["id"]),
            moved_at=int(first["moved_at"]),
            from_start=str(first["from_start"]),
            to_start=str(first["to_start"]),
            roots=tuple(str(row["root_id"]) for row in rows),
        )
