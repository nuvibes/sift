# SPDX-License-Identifier: AGPL-3.0-or-later
"""A wall of files, a Photo Set's page, a pinned wall and the folder names under a kind cost
anybody but an admin the same, and answer the same, however many files they are not shown the
library comes to hold."""

from __future__ import annotations

import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository.assets import DRIVE_LIBRARY, DRIVE_VERDICT, drive_for
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors

_SHOWN, _KEPT, _PAGE = 80, 20, 10
#: Enough kept files that the side a walk starts from, were it chosen by the library's size,
#: would change for a viewer shown `_SHOWN`.
_GAINED = 400

_SORTS = ("newest", "largest", "name_az", "rating", "o_count")
_VIDEOS = AssetFilter(where=AllOf((Where("media_type", ("video",)),)))
_FILTERS: dict[str, AssetFilter] = {
    "nothing": AssetFilter(),
    "a kind": _VIDEOS,
    "a file's own row": AssetFilter(where=AllOf((Where("container", ("mp4",)),))),
}

#: How many of the guest's files are videos, sit in the first folder and carry the tag: enough
#: that a walk weighed against the library's size would be chosen before the gain and not after.
_TAGGED = 60

_FILE = (
    "INSERT INTO assets (id, identity, media_type, container, added_at, filename_sort,"
    " duration_ms, size_bytes) VALUES (?, ?, ?, 'mp4', ?, ?, ?, ?)"
)
_PLACE = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, ?, ?, ?, 'f.mp4', ?, ?)"
)
_FOLDER = "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)"
_SET = "INSERT INTO photo_sets (id, name, name_sort, origin, created_at) VALUES (?, ?, ?, ?, ?)"
_IN_SET = (
    "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at) VALUES (?, ?, ?, ?)"
)
_MARKED = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, o_count, last_viewed_at,"
    " view_count, pinned, updated_at) VALUES (?, ?, 0, ?, ?, ?, 1, ?, 0)"
)
_TAG = "INSERT INTO tags (id, name, name_sort, created_at, keep_local) VALUES (?, ?, ?, ?, 0)"
_TAGGED_FILE = "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
_HELD = (
    "INSERT INTO jobs (id, type, state, payload, created_at, updated_at)"
    " VALUES (?, 'delete_files', 'queued', ?, 0, 0)"
)


async def _file(db: Database, library: dict[str, Any], n: int) -> str:
    """One more file, three in four a video and three in four in the first folder."""
    asset_id = new_id()
    kind = "image" if n % 4 == 1 else "video"
    keys = (_EPOCH + n * 7, f"name {n:06d}", 1000 + n * 13, 5000 + (n * 31) % 977)
    await db.execute(_FILE, (asset_id, f"digest-{asset_id}", kind, *keys))
    folder = library["folders"][0 if n % 4 else 1]
    await db.execute(
        _PLACE, (new_id(), asset_id, library["root"], folder, asset_id, _EPOCH, _EPOCH)
    )
    return asset_id


@pytest.fixture
async def library(access: Repository, actors: Actors, temp_db: Database) -> dict[str, Any]:
    """Eighty files shared with the guest one by one in two folders, sixty of them tagged and
    thirty in a Photo Set, some marked and four pinned by the guest, beside twenty kept files."""
    root, left, right, photo_set, tag = new_id(), new_id(), new_id(), new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, "root", "/library", _EPOCH),
    )
    await temp_db.execute(_FOLDER, (left, root, "left", "left"))
    await temp_db.execute(_FOLDER, (right, root, "right", "right"))
    made: dict[str, Any] = {"root": root, "folders": [left, right], "set": photo_set, "tag": tag}
    shown = [await _file(temp_db, made, n) for n in range(_SHOWN)]
    kept = [await _file(temp_db, made, _SHOWN + n) for n in range(_KEPT)]
    await temp_db.execute(_SET, (photo_set, "set", "set", "manual", _EPOCH))
    for position, asset_id in enumerate([*shown[:30], *kept[:5]]):
        await temp_db.execute(_IN_SET, (photo_set, asset_id, position, _EPOCH))
    await temp_db.execute(_TAG, (tag, "tag", "tag", _EPOCH))
    for asset_id in shown[:_TAGGED]:
        await temp_db.execute(_TAGGED_FILE, (asset_id, tag))
    for n, asset_id in enumerate(shown):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        if n % 4 == 0:
            marks = (1 + n % 5, n % 3, _EPOCH + n, 1 if n % 20 == 0 else 0)
            await temp_db.execute(_MARKED, (asset_id, actors.guest.id, *marks))
    return made | {"shown": shown, "kept": kept, "next": _SHOWN + _KEPT}


async def _gain(db: Database, library: dict[str, Any], how_many: int) -> None:
    """The library gains kept files, every tenth of them in the Photo Set."""
    for n in range(library["next"], library["next"] + how_many):
        asset_id = await _file(db, library, n)
        if n % 10 == 0:
            await db.execute(_IN_SET, (library["set"], asset_id, 1000 + n, _EPOCH))
    library["next"] += how_many


class _Counted:
    """A read-only connection that counts the engine's steps."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _reads(
    db: Database, viewer: Viewer, library: dict[str, Any], asked: AssetFilter
) -> dict[str, tuple[int, object]]:
    """The steps and the answer of each read of one wall: its pages in each order, with the pins
    first, a Photo Set's own pages, its total, and the two folder names counted."""
    found: dict[str, tuple[int, object]] = {}
    counted = _Counted(db.path)
    names = {"left": [library["folders"][0]], "right": [library["folders"][1]]}
    in_set, on_wall = library["shown"][7], library["shown"][_SHOWN // 2]

    async def page(name: str, **more: Any) -> None:
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        got = await reads.visible_assets(viewer, limit=_PAGE, asset_filter=asked, **more)
        found[name] = (counted.steps - began, ([item.asset.id for item in got.items], got.total))

    async def place(name: str, asset_id: str, **more: Any) -> None:
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        at = await reads.position_of(viewer, asset_id, asset_filter=asked, **more)
        found[name] = (counted.steps - began, at)

    try:
        for sort in _SORTS:
            await page(f"{sort}, a page", sort=sort)
            await page(f"{sort}, far in", sort=sort, offset=3 * _PAGE)
            await place(f"{sort}, a place", on_wall, sort=sort)
            await page(f"{sort}, pins first", sort=sort, pinned_first=True)
            await page(f"{sort}, pins first, far in", sort=sort, pinned_first=True, offset=_PAGE)
            await page(f"{sort}, a set", sort=sort, photo_set_id=library["set"])
            await page(f"{sort}, a set, far in", sort=sort, photo_set_id=library["set"], offset=5)
            await place(f"{sort}, a place in a set", in_set, sort=sort, photo_set_id=library["set"])
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        total = await reads.count_visible(viewer, asked)
        found["the total"] = (counted.steps - began, total)
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        folders = await reads.folder_names_counted(viewer, names, asset_filter=asked)
        found["the folder names"] = (
            counted.steps - began,
            [(one.value, one.count) for one in folders],
        )
    finally:
        counted.connection.close()
    return found


def _asked(library: dict[str, Any], asked: str) -> AssetFilter:
    """The filter a case names: one of `_FILTERS`, the tag, or the first folder and all below it."""
    if asked == "a tag":
        return AssetFilter(where=AllOf((Where("tags", (library["tag"],)),)))
    if asked == "a folder":
        return AssetFilter(
            where=AllOf((Where("folder", (0,)),)), folder_scope=((library["folders"][0],),)
        )
    return _FILTERS[asked]


def _moved(before: dict[str, tuple[int, object]], after: dict[str, tuple[int, object]]) -> Any:
    return {name: (before[name], after[name]) for name in before if before[name] != after[name]}


def test_the_gain_is_enough_to_change_a_side_chosen_by_the_librarys_size() -> None:
    assert drive_for(_SHOWN, _SHOWN + _KEPT) == DRIVE_LIBRARY
    assert drive_for(_SHOWN, _SHOWN + _KEPT + _GAINED) == DRIVE_VERDICT


@pytest.mark.parametrize("asked", [*sorted(_FILTERS), "a tag", "a folder"])
async def test_a_wall_costs_a_guest_the_same_however_many_kept_files_the_library_gains(
    actors: Actors, library: dict[str, Any], temp_db: Database, asked: str
) -> None:
    wanted = _asked(library, asked)
    before = await _reads(temp_db, actors.guest, library, wanted)
    admin = await _reads(temp_db, actors.admin, library, wanted)
    # The pinned walls and the set's pages hold files: an empty read would prove nothing.
    assert before["newest, pins first"][1] != ([], 0)
    assert before["newest, a set"][1] != ([], 0)

    await _gain(temp_db, library, _GAINED)

    assert _moved(before, await _reads(temp_db, actors.guest, library, wanted)) == {}
    # The admin is shown the files gained, so the reads are not simply unmoved by them.
    assert _moved(admin, await _reads(temp_db, actors.admin, library, wanted)) != {}


async def test_a_wall_a_delete_holds_files_of_costs_a_guest_the_same_as_the_library_gains(
    actors: Actors, library: dict[str, Any], temp_db: Database
) -> None:
    held = json.dumps({"asset_ids": library["shown"][2:10:2]})
    await temp_db.execute(_HELD, (new_id(), held))
    before = await _reads(temp_db, actors.guest, library, _VIDEOS)
    # Four of the guest's sixty videos are held, and no wall or total lists them.
    assert before["the total"][1] == _TAGGED - 4

    await _gain(temp_db, library, _GAINED)

    assert _moved(before, await _reads(temp_db, actors.guest, library, _VIDEOS)) == {}
