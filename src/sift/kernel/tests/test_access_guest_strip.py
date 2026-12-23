# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's favorites holding a word cost nothing for the files that guest is not shown."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    index_assets,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

_STRIP = AssetFilter(where=AllOf((Where("favorite"), Where("text_match"))), text="zqxv")


async def _file(db: Database, root_id: str, name: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, ?, 'video', ?, ?)",
        (asset_id, f"digest-{asset_id}", name, _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root_id, name, name, _EPOCH, _EPOCH),
    )
    return asset_id


async def _strip(path: Path, viewer: Viewer) -> tuple[list[str], list[int]]:
    """The strip as Browse asks it, and the steps of each of its statements."""
    counted = Counted(path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        words = await reads.word_matches(viewer, _STRIP)
        page = await reads.visible_assets(
            viewer,
            limit=8,
            asset_filter=_STRIP,
            sort="relevance",
            words=words,
            count_total=False,
        )
        return [one.asset.id for one in page.items], counted.each
    finally:
        counted.connection.close()


async def test_files_a_guest_is_not_shown_add_no_step_to_their_favorites(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    shared = [await _file(temp_db, root_id, f"zqxv shared {n}.mp4") for n in range(3)]
    for asset_id in shared:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, favorite, updated_at)"
        " VALUES (?, ?, 1, 0)",
        (shared[1], actors.guest.id),
    )
    await index_assets(temp_db, asset_ids=shared)
    asked = []
    for more in (10, 60):
        unshared = [
            await _file(temp_db, root_id, f"zqxv unshared {more} {n}.mp4") for n in range(more)
        ]
        await index_assets(temp_db, asset_ids=unshared)
        asked.append(await _strip(temp_db.path, actors.guest))
    assert asked[0][0] == [shared[1]]
    assert asked[0] == asked[1]
