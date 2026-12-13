# SPDX-License-Identifier: AGPL-3.0-or-later
"""Behind a shut vault's placeholders, with the viewer hiding things of the dimension asked
absent and of the columns', the panel under its absence is still read as the stored column less
the carrying files, its Has rows corrected by the concealed files whose every name is hidden: the
same answers the files' own count gives, at a cost that follows the carrying files."""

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

_FACETS = ["media", "tags", "people", "in", "collections", "sites"]

#: Each thing a file may carry: its kind as hidden, and how a file is put under it.
_THINGS = ("tag_a", "tag_b", "person_a", "person_b", "coll_a", "coll_b", "site_a", "site_b")


async def _library(temp_db: Database, plain: int, tag: str = "") -> dict[str, str]:
    """`plain` files with nothing on them, and twelve that carry two of each kind of name or one,
    so a hidden name leaves some files with every name of its kind hidden and some with another."""
    ids = {name: new_id() for name in ("root", "f1", *_THINGS, "user_a", "user_b")}
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', ?, 0)",
            (ids["root"], f"/r{plain}{tag}"),
        )
        await c.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL,"
            " 'Harbour', 'Harbour')",
            (ids["f1"], ids["root"]),
        )
        for one, name in (("tag_a", "Quay"), ("tag_b", "anchor")):
            await c.execute(
                "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)",
                (ids[one], f"{name} {plain}{tag}"),
            )
        for one, name in (("person_a", "Marlo Venn"), ("person_b", "Ines Dray")):
            await c.execute(
                "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (ids[one], name)
            )
        for one, name in (("coll_a", "Shore"), ("coll_b", "Pier")):
            await c.execute(
                "INSERT INTO collections (id, name, created_at) VALUES (?, ?, 0)",
                (ids[one], f"{name} {plain}{tag}"),
            )
        for one, user, name in (("site_a", "user_a", "Tidewater"), ("site_b", "user_b", "Gull")):
            await c.execute(
                "INSERT INTO sites (id, name) VALUES (?, ?)", (ids[one], f"{name} {plain}{tag}")
            )
            await c.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (ids[user], ids[one], f"{name.lower()}{plain}{tag}"),
            )
        links = {
            "tag": ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", "tag"),
            "person": ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", "person"),
            "coll": (
                "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (?, ?, 0)",
                "coll",
            ),
            "user": ("INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", "user"),
        }
        for index in range(plain + 12):
            asset_id = new_id()
            ids[f"file{index}"] = asset_id
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at,"
                " size_bytes) VALUES (?, ?, ?, 'f', ?, 9)",
                (asset_id, f"digest-{plain}{tag}-{index}", ("video", "image")[index % 2], index),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'f', 0, 0)",
                (new_id(), asset_id, ids["root"], ids["f1"], f"{index}.mp4"),
            )
            if index >= 12:
                continue
            for kind, (statement, prefix) in links.items():
                # Index 0 to 3: the first name alone; 4 to 7: both; 8 to 11: the second alone,
                # and each kind leaves a different few out, so the kinds cross.
                if (index + len(kind)) % 5 == 0:
                    continue
                names = ("_a",) if index < 4 else ("_a", "_b") if index < 8 else ("_b",)
                for name in names:
                    thing = ids[prefix + name]
                    params = (thing, asset_id) if kind == "coll" else (asset_id, thing)
                    await c.execute(statement, params)
    return ids


def _locked(actors: Actors) -> Viewer:
    return replace(actors.admin, concealment=Concealment.PLACEHOLDER)


async def _columns(access: Repository, viewer: Viewer, dimension: str) -> dict[str, Any]:
    asked = AssetFilter(where=Not(Where("has_" + dimension)))
    return await access.facet_columns(viewer, _FACETS, asset_filter=asked, limit=50)


@pytest.mark.parametrize("dimension", ["tags", "collections", "sites", "people"])
async def test_locked_tiles_with_names_hidden_read_the_stored_column_less_the_carrying(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    dimension: str,
) -> None:
    ids = await _library(temp_db, plain=20)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    used = {"calls": 0}
    absent = read_file_facets.FileFacets._absent

    async def counted(*args: Any, **kwargs: Any) -> Any:
        found = await absent(*args, **kwargs)
        used["calls"] += found is not None
        return found

    async def never(*_: Any, **__: Any) -> None:
        return None

    hiding = (
        ("tag", "tag_a"),
        ("person", "person_b"),
        ("collection", "coll_a"),
        ("site", "site_b"),
        ("asset", "file30"),
    )
    viewer = _locked(actors)
    for kind, thing in hiding:
        await hide(temp_db, kind, ids[thing], actors.admin.id)
        with monkeypatch.context() as patched:
            patched.setattr(read_file_facets.FileFacets, "_absent", counted)
            subtracted = await _columns(access, viewer, dimension)
        with monkeypatch.context() as walked:
            walked.setattr(read_file_facets.FileFacets, "_absent", never)
            assert subtracted == await _columns(access, viewer, dimension), (kind, thing)
    assert used["calls"] >= len(hiding)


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


def _panel_steps(path: Path, viewer: Viewer, dimension: str) -> int:
    stepped = _Stepped(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer,
                ["media", "tags", "in", "collections", "sites"],
                asset_filter=AssetFilter(where=Not(Where("has_" + dimension))),
                limit=50,
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("dimension", ["tags", "collections", "sites"])
async def test_the_locked_panel_with_a_name_hidden_costs_the_carrying_files(
    access: Repository, actors: Actors, temp_db: Database, tmp_path: Path, dimension: str
) -> None:
    """Four times the files lacking the dimension cost the panel almost nothing more."""
    ids = await _library(temp_db, plain=100)
    await hide(temp_db, "tag", ids["tag_a"], actors.admin.id)
    await hide(temp_db, "site", ids["site_b"], actors.admin.id)
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_panel_steps, path, _locked(actors), dimension)
    await _library(temp_db, plain=400, tag="more")
    large = await asyncio.to_thread(_panel_steps, path, _locked(actors), dimension)
    assert large < 1.5 * small, f"{small} steps with 112 files, {large} with 524"
