# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag or a network takes in its branch, and for anybody but an admin the branch costs the same
whatever is filed under it that they may not see."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import AllOf, AssetFilter, Effect, ObjectType, Repository, Viewer, Where
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors

_KEPT = 30


class _Counted:
    """A plain connection that counts the statement steps every read takes."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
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


async def _steps(db: Database, viewer: Viewer, key: str, value: str) -> tuple[int, object]:
    """The page, its total and a Filter column, as one count of steps and one answer."""
    asked = AssetFilter(where=AllOf((Where(key, (value,)),)))
    counted = _Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        page = await reads.visible_assets(viewer, limit=50, asset_filter=asked)
        column = await reads.facet_counts(viewer, "media", asset_filter=asked)
        found = (page.total, sorted(i.asset.id for i in page.items), [c.count for c in column])
        return counted.steps, found
    finally:
        counted.connection.close()


async def _file(db: Database, root: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
        (asset_id, f"digest-{asset_id}", _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root, asset_id, "f.mp4", _EPOCH, _EPOCH),
    )
    return asset_id


async def _tag(db: Database, parent: str | None, *on: str) -> str:
    tag = new_id()
    await db.execute(
        "INSERT INTO tags (id, name, parent_id, created_at) VALUES (?, ?, ?, ?)",
        (tag, f"tag {tag}", parent, _EPOCH),
    )
    for asset_id in on:
        await db.execute(
            "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 0)",
            (asset_id, tag),
        )
    return tag


async def _site(db: Database, parent: str | None, *on: str) -> str:
    site, username = new_id(), new_id()
    await db.execute(
        "INSERT INTO sites (id, name, parent_id, created_at) VALUES (?, ?, ?, ?)",
        (site, f"site {site}", parent, _EPOCH),
    )
    await db.execute(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, ?)",
        (username, site, f"name {username}", _EPOCH),
    )
    for asset_id in on:
        await db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 0)",
            (asset_id, username),
        )
    return site


@pytest.fixture
async def branches(access: Repository, actors: Actors, temp_db: Database) -> dict[str, Any]:
    """Two tags and two networks on files the guest is shown; one of each also has a branch of
    things on kept files under it, and one tag a shown tag beneath a kept one."""
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, "root", "/library", _EPOCH),
    )
    shown = [await _file(temp_db, root) for _ in range(3)]
    kept = [await _file(temp_db, root) for _ in range(_KEPT)]
    made: dict[str, Any] = {"shown": shown}
    made["tag"] = await _tag(temp_db, None, shown[0])
    made["twin_tag"] = await _tag(temp_db, None, shown[0])
    made["network"] = await _site(temp_db, None, shown[1])
    made["twin_network"] = await _site(temp_db, None, shown[1])
    for asset_id in kept:
        await _tag(temp_db, made["tag"], asset_id)
        await _site(temp_db, made["network"], asset_id)
    between = await _tag(temp_db, made["twin_tag"], kept[0])
    await _tag(temp_db, between, shown[2])
    for asset_id in shown:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    return made


@pytest.mark.parametrize(
    ("key", "branched", "twin"), [("tags", "tag", "twin_tag"), ("sites", "network", "twin_network")]
)
async def test_a_branch_of_kept_things_costs_a_guest_nothing(
    actors: Actors, branches: dict[str, Any], temp_db: Database, key: str, branched: str, twin: str
) -> None:
    if key == "tags":
        # The twin's own branch holds a tag the guest is shown, so both answers are one file.
        await temp_db.execute("DELETE FROM asset_tags WHERE asset_id = ?", (branches["shown"][2],))
    hidden = await _steps(temp_db, actors.guest, key, branches[branched])
    none = await _steps(temp_db, actors.guest, key, branches[twin])
    assert hidden == none
    admin = await _steps(temp_db, actors.admin, key, branches[branched])
    assert admin[0] != (await _steps(temp_db, actors.admin, key, branches[twin]))[0]


async def test_a_guest_finds_a_shown_tag_under_a_kept_one(
    actors: Actors, branches: dict[str, Any], temp_db: Database
) -> None:
    shown = branches["shown"]
    guest = await _steps(temp_db, actors.guest, "tags", branches["twin_tag"])
    admin = await _steps(temp_db, actors.admin, "tags", branches["twin_tag"])
    assert cast(Any, guest[1])[1] == sorted([shown[0], shown[2]])
    assert set(cast(Any, guest[1])[1]) <= set(cast(Any, admin[1])[1])
