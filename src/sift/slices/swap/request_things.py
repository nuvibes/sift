# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a request can ask for besides a file: a person, a Site, a tag, a folder, a Collection, a
Photo Set or a song, each as one viewer may see it, and the files of it as that viewer may.

A thing is read through the scoped read its own wall draws a card by, so a request never names a
thing its reader could not open, and its count is the card's own. The files are read through the
leaves a swap offers the same kind by (`offer.reach_of`), as the guest who asked.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.access import Repository, Viewer
from sift.slices.swap.models import MAX_OFFER_FILES, Chosen
from sift.slices.swap.offer import files_within, reach_of

#: The kinds a request can hold besides a file, in the order a card lists them.
THING_KINDS: Final = ("person", "site", "tag", "folder", "collection", "photo_set", "song")
FILE: Final = "asset"

#: One thing by its kind and id.
Key = tuple[str, str]


@dataclass(frozen=True, slots=True)
class SeenThing:
    """A thing as one viewer may see it: its name, and how many files of it they may see."""

    name: str
    files: int


class TooManyFiles(Exception):
    """The things asked for hold more files than a swap can offer; `found` is how many were
    counted before the read stopped."""

    def __init__(self, found: int) -> None:
        super().__init__(found)
        self.found = found


async def _people(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, SeenThing]:
    found = await access.visible_people(viewer, ids)
    return {
        key: SeenThing(one.name, one.asset_count) for key, one in found.items() if not one.locked
    }


async def _sites(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, SeenThing]:
    found = await access.visible_sites(viewer, ids)
    return {
        key: SeenThing(one.name, one.asset_count) for key, one in found.items() if not one.locked
    }


async def _tags(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, SeenThing]:
    found = await access.visible_tags(viewer, ids)
    return {
        key: SeenThing(one.name, one.asset_count) for key, one in found.items() if not one.locked
    }


async def _folders(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, SeenThing]:
    found = await access.visible_folders_of(viewer, ids)
    counts = await access.folder_summaries(viewer, list(found))
    return {
        key: SeenThing(one.name, counts.get(key, 0))
        for key, one in found.items()
        if not one.concealed
    }


async def _one_by_one(
    read: Callable[[Viewer, str], Awaitable[object | None]], viewer: Viewer, ids: Sequence[str]
) -> dict[str, SeenThing]:
    seen: dict[str, SeenThing] = {}
    for one in ids:
        view = await read(viewer, one)
        if view is not None and not getattr(view, "locked", False):
            seen[one] = SeenThing(
                str(getattr(view, "name", "")), int(getattr(view, "item_count", 0))
            )
    return seen


async def _collections(
    access: Repository, viewer: Viewer, ids: Sequence[str]
) -> dict[str, SeenThing]:
    return await _one_by_one(access.visible_collection, viewer, ids)


async def _photo_sets(
    access: Repository, viewer: Viewer, ids: Sequence[str]
) -> dict[str, SeenThing]:
    return await _one_by_one(access.visible_photo_set, viewer, ids)


async def _songs(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, SeenThing]:
    return await _one_by_one(access.visible_song, viewer, ids)


_Read = Callable[[Repository, Viewer, Sequence[str]], Awaitable[dict[str, SeenThing]]]

#: The scoped read each kind's own wall draws a card by.
_READS: Final[Mapping[str, _Read]] = {
    "person": _people,
    "site": _sites,
    "tag": _tags,
    "folder": _folders,
    "collection": _collections,
    "photo_set": _photo_sets,
    "song": _songs,
}


async def seen_things(
    access: Repository, viewer: Viewer | None, things: Iterable[Key]
) -> Mapping[Key, SeenThing]:
    """Which of these things this viewer may see, each as its own wall would draw it. Absent is
    not allowed, locked and not there, alike; nobody to read as sees nothing."""
    if viewer is None:
        return {}
    wanted: dict[str, list[str]] = {}
    for kind, thing_id in dict.fromkeys(things):
        wanted.setdefault(kind, []).append(thing_id)
    seen: dict[Key, SeenThing] = {}
    for kind, ids in wanted.items():
        read = _READS.get(kind)
        found = {} if read is None else await read(access, viewer, ids)
        seen.update({(kind, key): one for key, one in found.items()})
    return seen


async def files_asked(access: Repository, guest: Viewer | None, things: Sequence[Key]) -> set[str]:
    """Every file these things and files stand for that this guest may see now, each once: the
    union a swap of the same picks would offer, read as the guest. Raises `TooManyFiles` past
    what a swap can offer."""
    if guest is None:
        return set()
    reach = reach_of([Chosen.model_validate({"kind": kind, "id": one}) for kind, one in things])
    if reach is None:
        return set()
    found: set[str] = set()
    async for asset in files_within(access, guest, reach):
        found.add(asset.id)
        if len(found) > MAX_OFFER_FILES:
            raise TooManyFiles(len(found))
    return found
