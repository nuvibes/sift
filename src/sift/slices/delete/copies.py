# SPDX-License-Identifier: AGPL-3.0-or-later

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

Placed = list[tuple[Location, Path]]


@dataclass
class Taken:
    forgetting: list[Location] = field(default_factory=list)
    on_disk: dict[str, Placed] = field(default_factory=dict)
    folder_gone: list[Unlinked] = field(default_factory=list)
    lost: set[str] = field(default_factory=set)


def inside_archives(
    asset_ids: Sequence[str], places: Mapping[str, Sequence[Location]]
) -> list[str]:
    return [
        asset_id
        for asset_id in asset_ids
        if any(one.inside_an_archive for one in places.get(asset_id, []))
    ]


def copies_there(places: Mapping[str, Sequence[Location]]) -> dict[str, int]:
    return {
        asset_id: sum(one.status == LocationStatus.PRESENT for one in copies)
        for asset_id, copies in places.items()
    }


def extra_copies(places: Mapping[str, Sequence[Location]]) -> dict[str, int]:
    there = copies_there(places)
    return {asset_id: copies - 1 for asset_id, copies in there.items() if copies > 1}


def lost_before(copies: Sequence[Location]) -> frozenset[str]:
    if all(one.status != LocationStatus.PRESENT for one in copies):
        return frozenset()
    return frozenset(one.id for one in copies if one.status == LocationStatus.MISSING)


def asked_for(
    found: Sequence[tuple[Location, Path]], only: Mapping[str, Sequence[str]] | None
) -> tuple[dict[str, Placed], dict[str, int]]:
    copies: dict[str, Placed] = {}
    added: Counter[str] = Counter()
    for location, path in found:
        if only is not None and location.id not in only.get(location.asset_id, ()):
            added[location.asset_id] += 1
            continue
        copies.setdefault(location.asset_id, []).append((location, path))
    return copies, added


async def a_copy_is_there(content: ContentStore, asset_id: str) -> bool:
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
