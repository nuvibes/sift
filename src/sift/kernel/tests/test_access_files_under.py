# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files under a folder, as SQL a feature reads its own rows over, hold only what the viewer is
shown, each file once a folder."""

from __future__ import annotations

from dataclasses import replace

import pytest

# Imported for its tables: hiding a file writes the ledger, which the application always has.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.files_under import FILES_UNDER_FOLDERS, under_folders
from sift.kernel.db import Database
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration


async def _library(db: Database) -> None:
    """`top` holds `deep`. `twice` has a copy in each, `inner` is in `deep`, `aside` in neither."""
    async with db.write() as c:
        await c.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('root', 'root', '/library', 0)"
        )
        for folder, parent, path in (
            ("top", None, "top"),
            ("deep", "top", "top/deep"),
            ("beside", None, "beside"),
        ):
            await c.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, 'root', ?, ?, ?)",
                (folder, parent, path, folder),
            )
        for asset_id in ("twice", "inner", "aside"):
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', 0)",
                (asset_id, f"digest-{asset_id}"),
            )
        for asset_id, folder, path in (
            ("twice", "top", "top/twice"),
            ("twice", "deep", "top/deep/twice"),
            ("inner", "deep", "top/deep/inner"),
            ("aside", "beside", "beside/aside"),
        ):
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, 'root', ?, ?, ?, 0, 0)",
                (path, asset_id, folder, path, asset_id),
            )


async def _under(db: Database, viewer: Viewer, *folders: str) -> list[tuple[str, str]]:
    rows = await db.fetch_all(FILES_UNDER_FOLDERS, under_folders(viewer, folders))
    return sorted((str(row["folder"]), str(row["asset_id"])) for row in rows)


async def test_each_folder_has_its_files_at_any_depth_once(
    actors: Actors, temp_db: Database
) -> None:
    await _library(temp_db)

    assert await _under(temp_db, actors.admin, "top", "deep") == [
        ("deep", "inner"),
        ("deep", "twice"),
        ("top", "inner"),
        ("top", "twice"),
    ]
    assert await _under(temp_db, actors.admin) == []


async def test_a_file_in_hidden_is_there_only_while_hidden_is_open(
    actors: Actors, temp_db: Database, access: Repository
) -> None:
    await _library(temp_db)
    await access.set_asset_vault(actors.admin, "inner", vault=True)

    assert await _under(temp_db, actors.admin, "top") == [("top", "twice")]
    assert await _under(temp_db, replace(actors.admin, show_hidden=True), "top") == [
        ("top", "inner"),
        ("top", "twice"),
    ]


async def test_a_guest_has_only_what_is_shared_with_them(
    actors: Actors, temp_db: Database, access: Repository
) -> None:
    await _library(temp_db)

    assert await _under(temp_db, actors.guest, "top") == []
    await access.grant(ObjectType.ITEM, "inner", actors.guest.id, Effect.SHARE)
    assert await _under(temp_db, actors.guest, "top", "beside") == [("top", "inner")]
