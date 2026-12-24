# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files that moved: one known by its name, size and age is given its new place without a read."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Iterable, Sequence
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.content import LocationStatus
from sift.kernel.content.identity_places import MovedFile
from sift.kernel.db_writer import PagePacer
from sift.slices.library_roots.sweeping import _folder_for

if TYPE_CHECKING:
    from sift.kernel.content import Location
    from sift.kernel.content.identity_places import MoveRecord
    from sift.kernel.jobs import JobContext
    from sift.slices.library_roots.service import LibraryService
    from sift.slices.library_roots.walking import Walked

_NANOSECONDS_PER_SECOND = 1_000_000_000

#: Files looked at together, ahead of the one whose turn it is, so those that moved share a write.
#: Far under what a restart decides again past its checkpoint (`scan_pass.RECHECKED`).
LOOKED_AT_TOGETHER = 200

#: Moved files placed in the first write; the next ones are sized by `PagePacer`.
FIRST_PAGE = 8


class MovedFiles:
    """The files one pass settles from the rows because they moved: `paths`, none of them opened.

    `expect` says which files the pass will read, in order; `placed` answers for one, and settles
    the files after it in the same go. `record` is the organizer's record of a move, `folders` the
    pass's folder rows, `beat` its heartbeat, `unjudged` the prefixes it leaves alone, read as they
    grow."""

    def __init__(
        self,
        context: JobContext,
        service: LibraryService,
        *,
        root_id: str,
        folders: dict[str, str],
        beat: Callable[[], Awaitable[object]],
        unjudged: Collection[str] = (),
        record: MoveRecord | None = None,
    ) -> None:
        self._context = context
        self._service = service
        self._root_id = root_id
        self._folders = folders
        self._beat = beat
        self._unjudged = unjudged
        self._record = record
        self._ahead: OrderedDict[str, Walked] = OrderedDict()
        self._looking = asyncio.Lock()
        self._pacer = PagePacer(FIRST_PAGE, most=LOOKED_AT_TOGETHER)
        self.paths: set[str] = set()

    def expect(self, files: Iterable[tuple[str, Walked]]) -> None:
        self._ahead.update(files)

    async def placed(self, rel_path: str) -> bool:
        """Whether this file is one Sift holds that left its recorded place, now recorded here instead."""
        async with self._looking:
            while rel_path in self._ahead:
                await self._look_ahead()
        return rel_path in self.paths

    async def _look_ahead(self) -> None:
        """Settle the next files from the rows, those that moved placed in as few writes as the
        writer's pace allows."""
        quiet = tuple(self._unjudged)
        files = [
            self._ahead.popitem(last=False)
            for _ in range(min(LOOKED_AT_TOGETHER, len(self._ahead)))
        ]
        files = [(rel_path, item) for rel_path, item in files if not rel_path.startswith(quiet)]
        recorded = await self._context.content.recorded_like(
            [(PurePosixPath(rel_path).name, item.size, _age(item)) for rel_path, item in files]
        )
        asked = [(*file, places) for file, places in zip(files, recorded, strict=True) if places]
        if not asked:
            return
        moved: list[MovedFile] = []
        # The disk is asked about as many at once as the pass reads.
        width = max(1, lanes.reads_at_once(asked[0][1].path))
        for start in range(0, len(asked), width):
            await self._beat()
            found = await asyncio.gather(
                *(self._moved(*one) for one in asked[start : start + width])
            )
            moved += [one for one in found if one is not None]
        self.paths |= await self._context.content.place_unread(
            moved, pacer=self._pacer, record=self._record
        )

    async def _moved(
        self, rel_path: str, item: Walked, recorded: Sequence[Location]
    ) -> MovedFile | None:
        """This file as one to place, or None for one to read.

        Sure or not at all: one file alone is recorded under this name, size and age, it was read
        whole before, and a place it was at is empty. Anything less is read, and its bytes say."""
        content = self._context.content
        if len({one.asset_id for one in recorded}) != 1:
            return None
        asset = await content.get(recorded[0].asset_id)
        if asset is None or asset.probed_at is None:
            return None
        left = [one for one in recorded if await content.proved_gone(one)]
        if not left:
            return None
        identity = asset.identity

        async def known() -> str:
            return identity

        if await self._service.still_removed(
            root_id=self._root_id,
            rel_path=rel_path,
            size_bytes=item.size,
            mtime_ns=item.mtime_ns,
            identity=known,
            held=content.resolve_by_identity,
        ):
            self.paths.add(rel_path)
            return None
        return MovedFile(
            asset_id=asset.id,
            root_id=self._root_id,
            rel_path=rel_path,
            folder_id=await _folder_for(self._context, self._root_id, rel_path, self._folders),
            size_bytes=item.size,
            mtime=_age(item),
            left=sorted(left, key=_last_seen, reverse=True),
        )


def _age(item: Walked) -> int:
    """A walked file's age as a location records it, in whole seconds."""
    return item.mtime_ns // _NANOSECONDS_PER_SECOND


def _last_seen(one: Location) -> tuple[bool, int, str]:
    """Where a file was last of all the places it left, in order: one not yet marked missing first."""
    return one.status == LocationStatus.PRESENT, one.last_seen_at, one.id
