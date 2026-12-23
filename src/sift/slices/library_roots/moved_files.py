# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files that moved: one known by its name, size and age is given its new place without a read."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.content.still_there import still_there
from sift.kernel.log import get_logger

if TYPE_CHECKING:
    from sift.kernel.content import Location
    from sift.kernel.jobs import JobContext
    from sift.slices.library_roots.service import LibraryService
    from sift.slices.library_roots.walking import Walked

log = get_logger(__name__)

_NANOSECONDS_PER_SECOND = 1_000_000_000


async def placed_by_its_move(
    context: JobContext,
    item: Walked,
    *,
    rel_path: str,
    root_id: str,
    folder_id: str,
    service: LibraryService,
) -> bool:
    """Whether this file is one Sift holds that left its recorded place, now recorded here too.

    Sure or not at all: one file alone is recorded under this name, size and age, it was read
    whole before, and a place it was at is empty. Anything less is read, and its bytes say."""
    mtime = item.mtime_ns // _NANOSECONDS_PER_SECOND
    recorded = await context.content.recorded_like(
        PurePosixPath(rel_path).name, size_bytes=item.size, mtime=mtime
    )
    if len({one.asset_id for one in recorded}) != 1:
        return False
    asset = await context.content.get(recorded[0].asset_id)
    if asset is None or asset.probed_at is None or not await _left_a_place(context, recorded):
        return False
    identity = asset.identity

    async def known() -> str:
        return identity

    if await service.still_removed(
        root_id=root_id,
        rel_path=rel_path,
        size_bytes=item.size,
        mtime_ns=item.mtime_ns,
        identity=known,
        held=context.content.resolve_by_identity,
    ):
        return True
    placed = await context.content.place_unread(
        asset.id,
        root_id=root_id,
        rel_path=rel_path,
        folder_id=folder_id,
        size_bytes=item.size,
        mtime=mtime,
    )
    return placed is not None


async def _left_a_place(context: JobContext, recorded: Sequence[Location]) -> bool:
    """Whether the disk says the file is gone from one of these places. A place that does not
    answer is not one the file left."""
    for location in recorded:
        root = await context.library.get_root(location.root_id)
        if root is None:
            continue
        try:
            if not await still_there(context.content, location, Path(root.abs_path)):
                return True
        except (lanes.StoppedAnswering, LookupError, OSError, ValueError):
            log.debug("library.old_place_not_answering", root_id=location.root_id)
    return False
