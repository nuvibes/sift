# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders a rule leaves empty go too: off the disk, and out of the library.

A folder goes only once files of the rule have left it and the disk says nothing is in it, so one
holding a file Sift has no row for stays. The ruled folder itself always stays, since new files come
in there, and so do a folder with a rule of its own and one shared or kept private by itself: made
again under the same name, it would have lost that. The folders one run removes are one receipt,
whose Undo moves that run's files back, each making its folder again."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath

from sift.kernel.access import ObjectType, Repository
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content import FolderRow, LibraryStore
from sift.kernel.db import Database
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.ledger import Actor, Reversal, record_event
from sift.kernel.library_write import forget_folder
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.vocabulary import MOVE_QUEUE, VIA_FOLDER, Subject
from sift.kernel.workbench import DOER, Named, Recorded, Worded
from sift.slices.organize import transfer
from sift.slices.organize.asking import ask
from sift.slices.organize.rules import Placed

log = get_logger(__name__)

#: The payload keys of a run's removed folders, and of the folder their files went to.
FOLDERS = "folders"
MOVED_TO = "to"

# Files left these folders by a rule in an earlier run, one that left others behind or stopped.
_LEFT_BY_A_RULE = """
SELECT DISTINCT from_folder_id FROM file_moves
 WHERE moved_by_sift = 1 AND kind = 'move' AND undone_at IS NULL
   AND from_folder_id IN (SELECT value FROM json_each(?))
"""


@dataclass(frozen=True, slots=True)
class Out:
    """One file a run moved out: the path it left, and its move, none for an archive."""

    rel_path: str
    move_id: str | None


class Emptied:
    """The folders a rule's run leaves empty, removed."""

    def __init__(self, database: Database, library: LibraryStore, access: Repository) -> None:
        self._db = database
        self._library = library
        self._access = access

    async def remove(self, placed: Placed, ruled: set[str], out: Sequence[Out]) -> int:
        """Remove every folder under the rule's own that its files left empty, deepest first;
        how many went. `ruled` are the folders with a rule. A disk that stops answering ends it,
        and the rule's next run finds what is left."""
        root = await self._library.get_root(placed.source.root_id)
        if root is None:
            return 0
        base = Path(root.abs_path)
        gone: list[FolderRow] = []
        try:
            # A drive that has gone away answers as an empty one would.
            if await ask(base, partial(os.path.isdir, system_path(base))):
                for folder in await self._left(placed, out):
                    if folder.id in ruled or await self._access.grants_on(
                        ObjectType.FOLDER, folder.id
                    ):
                        continue
                    if await ask(base, partial(transfer.remove_empty, base / folder.rel_path)):
                        await forget_folder(self._library, self._access, folder.id)
                        gone.append(folder)
        except StoppedAnswering:
            log.info("organize.emptied_folders_wait", rule_id=placed.rule.id)
        if gone:
            await self._record(placed, gone, out)
            log.info("organize.emptied_folders_removed", folders=len(gone))
        return len(gone)

    async def _left(self, placed: Placed, out: Sequence[Out]) -> list[FolderRow]:
        """The folders under the rule's own that its files left, and those above them, deepest
        first."""
        source = placed.source
        below = {
            one.rel_path: one
            for one in await self._library.folders_in_subtree(source.root_id, source.rel_path)
            if one.rel_path != source.rel_path
        }
        ids = json.dumps([one.id for one in below.values()])
        earlier = {
            str(row["from_folder_id"]) for row in await self._db.fetch_all(_LEFT_BY_A_RULE, (ids,))
        }
        left = {_parent(one.rel_path) for one in out}
        left.update(path for path, one in below.items() if one.id in earlier)
        found: set[str] = set()
        for path in left:
            while path in below and path not in found:
                found.add(path)
                path = _parent(path)
        deepest = sorted(found, key=lambda path: (-path.count("/"), path))
        return [below[path] for path in deepest]

    async def _record(self, placed: Placed, gone: list[FolderRow], out: Sequence[Out]) -> None:
        """One line for the run's folders, with an Undo where files left them that can go back."""
        paths = {one.rel_path for one in gone}
        moves = [one.move_id for one in out if one.move_id and _parent(one.rel_path) in paths]
        one = len(gone) == 1
        # App History counts runs of one title as one line, so one folder is named in it.
        name = PurePosixPath(gone[0].rel_path).name
        title = (
            f"Removed the empty folder {name}" if one else f"Removed {len(gone):,} empty folders"
        )
        back = f"Undo moves the files back and creates the {'folder' if one else 'folders'} again."
        target = await self._library.get_folder(placed.rule.target_folder_id)
        payload = {
            "moves": moves,
            FOLDERS: sorted(placed.source.below(path) for path in paths),
            MOVED_TO: None if target is None else {"id": target.id, "name": target.name},
        }
        folders = [Subject(kind="folder", id=each.id, name=each.rel_path) for each in gone]
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await record_event(
                connection,
                actor=Actor.sift(VIA_FOLDER),
                verb="decided",
                subject=folders,
                payload=json.dumps(payload),
                receipt=Reversal(MOVE_QUEUE, title, back if moves else ""),
            )


def worded(recorded: Recorded) -> Worded | None:
    """ "Sift removed the empty folder Trips after moving the files to the folder Kept", or None for
    a receipt that names no folder."""
    held = recorded.held()
    folders = held.get(FOLDERS)
    if not isinstance(folders, list) or not folders:
        return None
    target = held.get(MOVED_TO)
    to: tuple[str | Named, ...] = ()
    if isinstance(target, dict):
        kept = Named(
            kind="folder", id=str(target["id"]), recorded=str(target["name"]), kind_said=True
        )
        to = (" to ", kept)
    if len(folders) == 1:
        name = PurePosixPath(str(folders[0])).name
        return Worded(said=(DOER, f" removed the empty folder {name} after moving the files", *to))
    count = f"{len(folders):,} empty folders"
    return Worded(
        said=(DOER, f" removed {count} after moving the files", *to),
        listed=(count, tuple(str(one) for one in folders)),
    )


def _parent(rel_path: str) -> str:
    return rel_path.rpartition("/")[0]
