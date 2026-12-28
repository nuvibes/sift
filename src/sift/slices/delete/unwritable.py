# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many files a delete from disk would refuse for the folder each is in, for its sheet."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.content import Location

#: How many folders a delete's sheet asks the disk about, and how many of them together.
MOST_FOLDERS_ASKED: Final = 64
FOLDERS_AT_ONCE: Final = 8


@dataclass(frozen=True, slots=True)
class Reach:
    """What a delete from disk of some files would leave and take, for its sheet."""

    #: How many sit inside an archive, which stay.
    inside_archives: int
    #: How many it refuses for the folder they are in, and that refusal's first words.
    unwritable: int
    refusal: str
    #: How many copies it takes beyond the first of each file it takes.
    extra_copies: int


def _folder_of(location: Location) -> tuple[str, str]:
    return location.root_id, location.rel_path.rpartition("/")[0]


async def refused_for_the_folder(
    places: Mapping[str, Sequence[Location]], refusal: Callable[[Location], Awaitable[str | None]]
) -> tuple[set[str], str]:
    """Which of these files have a copy in a folder `refusal` answers for, and its first words.
    Each folder is asked once, up to `MOST_FOLDERS_ASKED`; a file in one not asked is not counted,
    nor is a picture inside an archive."""
    # A picture inside an archive is refused for the archive, whatever its folder.
    loose = {
        asset_id: copies
        for asset_id, copies in places.items()
        if not any(one.inside_an_archive for one in copies)
    }
    folders: dict[tuple[str, str], Location] = {}
    for one in (copy for copies in loose.values() for copy in copies):
        folders.setdefault(_folder_of(one), one)
    asked = list(folders.items())[:MOST_FOLDERS_ASKED]
    room = asyncio.Semaphore(FOLDERS_AT_ONCE)

    async def answer(location: Location) -> str | None:
        async with room:
            return await refusal(location)

    said = await asyncio.gather(*(answer(location) for _, location in asked))
    refused = {key: why for (key, _), why in zip(asked, said, strict=True) if why}
    stay = {
        asset_id
        for asset_id, copies in loose.items()
        if any(_folder_of(one) in refused for one in copies)
    }
    return stay, next(iter(refused.values()), "")
