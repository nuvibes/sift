# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders a rule's move creates on the way to its target, which the move's Undo removes."""

from __future__ import annotations

import os
from collections.abc import Collection
from functools import partial
from pathlib import Path

from sift.kernel.access import ObjectType, Repository
from sift.kernel.content import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.lanes import StoppedAnswering
from sift.kernel.library_write import forget_folder
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.vocabulary import MOVE_QUEUE
from sift.slices.organize import transfer
from sift.slices.organize.asking import ask

log = get_logger(__name__)

#: The payload key of the folders above a moved file that Sift created.
MADE = "made"

_MADE_BY_SIFT = """
SELECT 1 FROM workbench_decisions d
 WHERE d.object_kind = 'folder' AND d.object_id = ? AND d.queue = ?
   AND EXISTS (SELECT 1 FROM json_each(d.payload, '$.made') WHERE value = ?)
 LIMIT 1
"""

_MADE_ON_THE_WAY = """
SELECT made.value AS path
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
  JOIN json_each(d.payload, '$.made') made
 WHERE s.kind = 'asset' AND s.subject_id = ? AND d.queue = ?
   AND EXISTS (SELECT 1 FROM json_each(d.payload, '$.moves') WHERE value = ?)
"""

_RULED = "SELECT folder_id, target_folder_id FROM move_rules"


class MadeFolders:
    """What Sift created at a target, told to each receipt and removed by an Undo."""

    def __init__(self, database: Database, library: LibraryStore, access: Repository) -> None:
        self._db = database
        self._library = library
        self._access = access
        #: Whether Sift created a folder, by its library folder and path, once it was asked.
        self._known: dict[tuple[str, str], bool] = {}

    async def create(self, root: Root, folder: str) -> tuple[str, ...]:
        """Create the folder and those above it that are missing; which of them all are Sift's."""
        base = Path(root.abs_path)
        above = _with_those_above(folder)
        missing = await ask(base, partial(_missing, base, above))
        await ask(base, partial(os.makedirs, system_path(base / folder), exist_ok=True))
        for path in missing:
            self._known[(root.id, path)] = True
        return tuple([path for path in above if await self._is_ours(root, path)])

    async def _is_ours(self, root: Root, path: str) -> bool:
        known = self._known.get((root.id, path))
        if known is None:
            row = await self._library.folder_at(root.id, path)
            known = row is not None and bool(
                await self._db.fetch_one(_MADE_BY_SIFT, (row.id, MOVE_QUEUE, path))
            )
            self._known[(root.id, path)] = known
        return known

    async def on_the_way_of(self, asset_id: str, move_id: str) -> list[str]:
        """The folders of Sift's that a recorded move of this file went into."""
        rows = await self._db.fetch_all(_MADE_ON_THE_WAY, (asset_id, MOVE_QUEUE, move_id))
        return [str(row["path"]) for row in rows]

    async def remove(self, root: Root, paths: Collection[str]) -> int:
        """Remove those the disk says are empty, deepest first; how many went."""
        ruled = {str(one) for row in await self._db.fetch_all(_RULED) for one in tuple(row)}
        gone = 0
        try:
            for path in sorted(paths, key=lambda one: -one.count("/")):
                gone += await self._remove_one(root, path, ruled)
        except StoppedAnswering:
            log.info("organize.made_folders_wait", root_id=root.id)
        return gone

    async def _remove_one(self, root: Root, path: str, ruled: Collection[str]) -> bool:
        """Remove one folder that is empty and has no rule and no sharing of its own."""
        base = Path(root.abs_path)
        row = await self._library.folder_at(root.id, path)
        if row is not None and (
            row.id in ruled or await self._access.grants_on(ObjectType.FOLDER, row.id)
        ):
            return False
        if not await ask(base, partial(transfer.remove_empty, base / path)):
            return False
        self._known.pop((root.id, path), None)
        if row is not None:
            await forget_folder(self._library, self._access, row.id)
        return True


def _with_those_above(folder: str) -> list[str]:
    parts = folder.split("/")
    return ["/".join(parts[: end + 1]) for end in range(len(parts))]


def _missing(base: Path, paths: list[str]) -> list[str]:
    """Blocking."""
    return [one for one in paths if not os.path.isdir(system_path(base / one))]
