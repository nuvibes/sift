# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who sees a file after a rule or a Move takes it to another folder: whoever the folder it lands in
is shared with, read through the real visibility read. Nothing of the folder it left goes with it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.slices.organize.service import Organizer

from .conftest import Library

pytestmark = pytest.mark.anyio


async def _sees(access: Repository, guest: Viewer, asset_id: str) -> bool:
    viewer = await access.load_viewer(guest.id)
    assert viewer is not None
    return asset_id in await access.visible_of(viewer, [asset_id])


@pytest.mark.parametrize("shared_there", [False, True])
async def test_a_moved_file_is_seen_by_whoever_the_folder_it_lands_in_is_shared_with(
    shared_there: bool,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    organizer: Organizer,
    library_store: LibraryStore,
    access: Repository,
    admin: Viewer,
    guest: Viewer,
) -> None:
    ingested = await add_file(managed, "shared/clip.mp4")
    asset_id = ingested.asset.id
    here = await library_store.upsert_folder(managed.root.id, "shared")
    await access.grant(ObjectType.FOLDER, here.id, guest.id, Effect.SHARE)
    there = await library_store.upsert_folder(second_managed.root.id, "kept")
    (second_managed.path / "kept").mkdir()
    if shared_there:
        await access.grant(ObjectType.FOLDER, there.id, guest.id, Effect.SHARE)
    assert await _sees(access, guest, asset_id)

    await organizer.move(asset_id, folder_id=there.id, actor=admin)

    assert await _sees(access, guest, asset_id) is shared_there


_JOINS = {
    ObjectType.PERSON: (
        "INSERT INTO people (id, name, created_at) VALUES ('x1', 'Rowan Vale', 1)",
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, 'x1')",
    ),
    ObjectType.TAG: (
        "INSERT INTO tags (id, name, created_at) VALUES ('x1', 'dunes', 1)",
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, 'x1')",
    ),
    ObjectType.COLLECTION: (
        "INSERT INTO collections (id, name, created_at) VALUES ('x1', 'Summer', 1)",
        "INSERT INTO collection_items (collection_id, asset_id) VALUES ('x1', ?)",
    ),
}


@pytest.mark.parametrize("kind", list(_JOINS))
@pytest.mark.parametrize("there_is", ["unshared", "restricted"])
async def test_a_person_tag_or_collection_share_follows_the_file_to_any_folder_but_a_restricted_one(
    kind: ObjectType,
    there_is: str,
    managed: Library,
    second_managed: Library,
    add_file: Callable[..., Any],
    organizer: Organizer,
    library_store: LibraryStore,
    access: Repository,
    temp_db: Database,
    admin: Viewer,
    guest: Viewer,
) -> None:
    ingested = await add_file(managed, "shared/clip.mp4")
    asset_id = ingested.asset.id
    made, joined = _JOINS[kind]
    async with temp_db.write() as connection:
        await connection.execute(made)
        await connection.execute(joined, (asset_id,))
    here = await library_store.upsert_folder(managed.root.id, "shared")
    await access.grant(ObjectType.FOLDER, here.id, guest.id, Effect.SHARE)
    await access.grant(kind, "x1", guest.id, Effect.SHARE)
    there = await library_store.upsert_folder(second_managed.root.id, "kept")
    (second_managed.path / "kept").mkdir()
    if there_is == "restricted":
        await access.grant(ObjectType.FOLDER, there.id, guest.id, Effect.RESTRICT)
    assert await _sees(access, guest, asset_id)

    await organizer.move(asset_id, folder_id=there.id, actor=admin)

    assert await _sees(access, guest, asset_id) is (there_is == "unshared")
