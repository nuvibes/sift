# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.content import ContentStore, LibraryStore, Location
from sift.kernel.content.library import FolderMissing
from sift.kernel.content.library import NotAllowed as FolderNotAllowed
from sift.kernel.library_write import (
    DELETE_COST,
    LibraryWriteRefused,
    check_may_change,
    require_root,
    those_kept,
)
from sift.slices.delete.refusals import refused_of

MOST_FOLDERS_ASKED: Final = 64
FOLDERS_AT_ONCE: Final = 8
FILES_ASKED_SECONDS: Final = 10.0


@dataclass(frozen=True, slots=True)
class Reach:
    inside_archives: int
    unwritable: int
    refusal: str
    extra_copies: int


def _folder_of(location: Location) -> tuple[str, str]:
    return location.root_id, location.rel_path.rpartition("/")[0]


async def refused_for_the_folder(
    places: Mapping[str, Sequence[Location]],
    refusals: Callable[[Sequence[Location]], Awaitable[Mapping[str, str]]],
) -> tuple[set[str], str]:
    loose = {
        asset_id: copies
        for asset_id, copies in places.items()
        if not any(one.inside_an_archive for one in copies)
    }
    folders: dict[tuple[str, str], list[Location]] = {}
    for one in (copy for copies in loose.values() for copy in copies):
        folders.setdefault(_folder_of(one), []).append(one)
    room = asyncio.Semaphore(FOLDERS_AT_ONCE)

    async def answer(copies: Sequence[Location]) -> Mapping[str, str]:
        async with room:
            return await refusals(copies)

    asked = list(folders.values())[:MOST_FOLDERS_ASKED]
    kept: dict[str, str] = {}
    for said in await asyncio.gather(*(answer(copies) for copies in asked)):
        kept.update(said)
    stay = {asset_id for asset_id, copies in loose.items() if any(one.id in kept for one in copies)}
    return stay, next(iter(kept.values()), "")


async def kept_in_their_folder(
    library: LibraryStore, content: ContentStore, copies: Sequence[Location]
) -> dict[str, str]:
    try:
        await require_root(library, copies[0].root_id)
        folder = (await content.path_of(copies[0])).parent
        await check_may_change(folder, so=DELETE_COST)
    except LibraryWriteRefused as refusal:
        if isinstance(refusal.__cause__, FolderMissing):
            return {}
        why = str(refused_of(refusal))
        if not isinstance(refusal.__cause__, FolderNotAllowed):
            return {one.id: why for one in copies}
    else:
        return {}
    paths = {one.id: folder / one.filename for one in copies}
    kept = await those_kept(folder, list(paths.values()), seconds=FILES_ASKED_SECONDS)
    return {one: why for one, path in paths.items() if path in kept}
