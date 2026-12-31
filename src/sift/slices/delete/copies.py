# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies of the files a delete takes: how many there are, and which of them it goes for."""

from __future__ import annotations

import os
import stat
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.content import ContentStore, Location, LocationStatus
from sift.kernel.long_paths import system_path
from sift.kernel.paths import PathEscape
from sift.slices.delete.unlinking import Unlinked

#: The copies of one file, each with where it is on the disk.
Placed = list[tuple[Location, Path]]


@dataclass
class Taken:
    """What a page of a selection's delete goes for."""

    #: The copies Sift forgets with nothing asked of the disk.
    forgetting: list[Location] = field(default_factory=list)
    on_disk: dict[str, Placed] = field(default_factory=dict)
    #: The copies whose folder went with them, as the disk would have said it.
    folder_gone: list[Unlinked] = field(default_factory=list)
    #: The copies a scan had already found missing, by id.
    lost: set[str] = field(default_factory=set)


def inside_archives(
    asset_ids: Sequence[str], places: Mapping[str, Sequence[Location]]
) -> list[str]:
    """The files of these that sit inside an archive, in the order given."""
    return [
        asset_id
        for asset_id in asset_ids
        if any(one.inside_an_archive for one in places.get(asset_id, []))
    ]


def copies_there(places: Mapping[str, Sequence[Location]]) -> dict[str, int]:
    """How many copies of each of these files are on the disk, as Sift knows them."""
    return {
        asset_id: sum(one.status == LocationStatus.PRESENT for one in copies)
        for asset_id, copies in places.items()
    }


def extra_copies(places: Mapping[str, Sequence[Location]]) -> dict[str, int]:
    """How many copies there are of each of these files beyond the first, where there is one."""
    there = copies_there(places)
    return {asset_id: copies - 1 for asset_id, copies in there.items() if copies > 1}


def lost_before(copies: Sequence[Location]) -> frozenset[str]:
    """The copies a scan already found missing, where another is still there: what a delete takes
    is the one that is there, and these go from the list with it."""
    if all(one.status != LocationStatus.PRESENT for one in copies):
        return frozenset()
    return frozenset(one.id for one in copies if one.status == LocationStatus.MISSING)


def asked_for(
    found: Sequence[tuple[Location, Path]], only: Mapping[str, Sequence[str]] | None
) -> tuple[dict[str, Placed], dict[str, int]]:
    """The copies a folder's delete takes, by file, and how many of each file it was not asked for
    (`only`), which came later and stay."""
    copies: dict[str, Placed] = {}
    added: Counter[str] = Counter()
    for location, path in found:
        if only is not None and location.id not in only.get(location.asset_id, ()):
            added[location.asset_id] += 1
            continue
        copies.setdefault(location.asset_id, []).append((location, path))
    return copies, added


async def a_copy_is_there(content: ContentStore, asset_id: str) -> bool:
    """Whether a copy of this file is on the disk now, of the size Sift knew."""
    for one in await content.locations(asset_id):
        if one.status != LocationStatus.PRESENT:
            continue
        try:
            path = await content.container_path_of(one)
            found = await lanes.read(path, partial(os.stat, system_path(path)))
        except (PathEscape, LookupError, OSError, lanes.StoppedAnswering):
            continue
        whole = one.inside_an_archive or one.size_bytes in (None, found.st_size)
        if stat.S_ISREG(found.st_mode) and whole:
            return True
    return False
