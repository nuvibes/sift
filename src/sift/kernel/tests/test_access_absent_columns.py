# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel under the absence of a dimension (`tags:none`): a column read as the stored one less
the files carrying it is the column counted from the files the filter keeps, for every viewer,
and it costs those files, not the library."""

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.constraints import AssetFilter, Not, Where
from sift.kernel.access.repository import read_file_facets
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide

pytestmark = pytest.mark.integration

_FACETS = ["media", "tags", "people", "in", "rating", "collections"]


async def _library(temp_db: Database, actors: Actors, plain: int) -> dict[str, str]:
    """`plain` files with nothing on them, and six that carry tags, a person, a collection, over
    two folders of one root; the admin rates and hides some, the guest is shown the root."""
    ids = {name: new_id() for name in ("root", "f1", "f2", "tag_a", "tag_b", "person", "coll")}
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', ?, 0)",
            (ids["root"], f"/r{plain}"),
        )
        for folder, name in (("f1", "Harbour"), ("f2", "lantern")):
            await c.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL,"
                " ?, ?)",
                (ids[folder], ids["root"], name, name),
            )
        for tag, name in (("tag_a", "Quay"), ("tag_b", "anchor")):
            await c.execute(
                "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)",
                (ids[tag], f"{name} {plain}"),
            )
        await c.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Marlo Venn', 0)",
            (ids["person"],),
        )
        await c.execute(
            "INSERT INTO collections (id, name, created_at) VALUES (?, 'Shore', 0)", (ids["coll"],)
        )
        for index in range(plain + 6):
            asset_id = new_id()
            ids[f"file{index}"] = asset_id
            folder = ids["f1" if index % 2 else "f2"]
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at,"
                " size_bytes) VALUES (?, ?, ?, ?, ?, ?)",
                (asset_id, f"digest-{plain}-{index}", ("video", "image")[index % 2], "f", index, 9),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'f', 0, 0)",
                (new_id(), asset_id, ids["root"], folder, f"{index}.mp4"),
            )
            if index < 6:
                await c.execute(
                    "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                    (asset_id, ids["tag_a" if index < 4 else "tag_b"]),
                )
            if index < 3:
                await c.execute(
                    "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                    (asset_id, ids["person"]),
                )
            if index in (3, 4, 9):
                await c.execute(
                    "INSERT INTO collection_items (collection_id, asset_id, added_at)"
                    " VALUES (?, ?, 0)",
                    (ids["coll"], asset_id),
                )
            if index in (1, 7, 8):
                await c.execute(
                    "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at)"
                    " VALUES (?, ?, ?, 0)",
                    (asset_id, actors.admin.id, index % 5 + 1),
                )
    return ids


def _ways(actors: Actors) -> list[Viewer]:
    admin = actors.admin
    return [
        admin,
        replace(admin, show_hidden=True),
        replace(admin, concealment=Concealment.PLACEHOLDER),
        actors.guest,
    ]


async def _columns(access: Repository, viewer: Viewer, dimension: str) -> dict[str, Any]:
    asked = AssetFilter(where=Not(Where("has_" + dimension)))
    columns = await access.facet_columns(viewer, _FACETS, asset_filter=asked, limit=50)
    one = await access.facet_counts(viewer, "people", asset_filter=asked, limit=50)
    return {"columns": columns, "people alone": one}


@pytest.mark.parametrize("dimension", ["tags", "collections", "people"])
async def test_a_column_under_an_absence_is_the_column_its_files_give(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    dimension: str,
) -> None:
    """Identical answers read as the stored column less the carrying files and counted from the
    files kept, for the admin with the vault shut, open and as locked tiles, and a guest; with a
    tag and a file hidden, and with nothing hidden."""
    ids = await _library(temp_db, actors, plain=30)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    asked = {"calls": 0}
    absent = read_file_facets.FileFacets._absent

    async def counted(*args: Any, **kwargs: Any) -> Any:
        found = await absent(*args, **kwargs)
        asked["calls"] += found is not None
        return found

    for hidden in (False, True):
        if hidden:
            await hide(temp_db, "tag", ids["tag_b"], actors.admin.id)
            await hide(temp_db, "asset", ids["file0"], actors.admin.id)
        for viewer in _ways(actors):
            with monkeypatch.context() as patched:
                patched.setattr(read_file_facets.FileFacets, "_absent", counted)
                subtracted = await _columns(access, viewer, dimension)
            with monkeypatch.context() as walked:

                async def never(*_: Any, **__: Any) -> None:
                    return None

                walked.setattr(read_file_facets.FileFacets, "_absent", never)
                assert subtracted == await _columns(access, viewer, dimension), (viewer, hidden)
    # Fewer files carry each dimension than lack it, so some column was read the stored way.
    assert asked["calls"] > 0


class _Stepped:
    """A plain connection counting the statement steps of every read."""

    def __init__(self, path: Path) -> None:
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


def _panel_steps(path: Path, viewer: Viewer) -> int:
    stepped = _Stepped(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer,
                ["media", "tags", "in", "collections"],
                asset_filter=AssetFilter(where=Not(Where("has_tags"))),
                limit=50,
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


async def test_the_panel_under_no_tags_costs_the_tagged_files_not_the_library(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """Four times the untagged files cost the panel under No tags almost nothing more."""
    await _library(temp_db, actors, plain=100)
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_panel_steps, path, actors.admin)
    await _library(temp_db, actors, plain=300)
    large = await asyncio.to_thread(_panel_steps, path, actors.admin)
    assert large < 1.5 * small, f"{small} steps with 106 files, {large} with 412"
