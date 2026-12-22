# SPDX-License-Identifier: AGPL-3.0-or-later
"""The columns a file has a value in only through a link (the people's own words, Usernames,
Artists) list the linked files first where those are few, and Asked a stash-box groups only the
files kept local or asked: the same answers the walk of every file gives, for every viewer, at a
cost that follows the links, not the library."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

# Imported for its tables, which Asked a stash-box reads.
import sift.slices.stash_boxes.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.repository import facet_column, read_file_facets
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_LINKED = ["gender", "hair", "age", "career", "usernames", "artists"]
_FACETS = [*_LINKED, "enrichment", "media"]


async def _library(temp_db: Database, actors: Actors, plain: int, run: str = "") -> dict[str, str]:
    """`plain` files with no link, and twelve with people, usernames, songs and asks in turn."""
    ids = {name: new_id() for name in ("root", "folder", "site", "song", "box")}
    people = [new_id() for _ in range(3)]
    async with temp_db.write() as c:
        await c.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'r', ?, 0)",
            (ids["root"], f"/r{plain}{run}"),
        )
        await c.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL,"
            " 'Quay', 'Quay')",
            (ids["folder"], ids["root"]),
        )
        for n, person in enumerate(people):
            await c.execute(
                "INSERT INTO people (id, name, created_at, gender, hair_color, birth_date,"
                " career_start_year) VALUES (?, ?, 0, ?, ?, ?, ?)",
                (
                    person,
                    f"Wren Halloway {plain}{run}{n}",
                    ("female", "male", None)[n],
                    ("blonde", None, "red")[n],
                    ("1990-04-02", None, "2001-09-30")[n],
                    (2012, 2015, None)[n],
                ),
            )
        await c.execute(
            "INSERT INTO sites (id, name) VALUES (?, ?)", (ids["site"], f"Pier {plain}{run}")
        )
        names = [new_id() for _ in range(2)]
        for n, username in enumerate(names):
            await c.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (username, ids["site"], f"tidewalker{n}"),
            )
        await c.execute(
            "INSERT INTO songs (id, name, created_at) VALUES (?, ?, 0)",
            (ids["song"], f"Low Tide {plain}{run}"),
        )
        await c.execute(
            "INSERT INTO artists (id, name, created_at) VALUES (?, ?, 0) ON CONFLICT DO NOTHING",
            (new_id(), "Orrin Vale"),
        )
        await c.execute(
            "INSERT INTO song_artists (song_id, artist_id, position)"
            " SELECT ?, id, 0 FROM artists WHERE name = 'Orrin Vale'",
            (ids["song"],),
        )
        await c.execute(
            "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, 'b', ?, 0)",
            (ids["box"], f"https://box.invalid/{plain}{run}"),
        )
        for index in range(plain + 12):
            asset_id = new_id()
            ids[f"file{index}"] = asset_id
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at,"
                " size_bytes, duration_ms) VALUES (?, ?, ?, 'f', ?, 9, 600000)",
                (asset_id, f"digest-{plain}{run}-{index}", ("video", "image")[index % 2], index),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'f', 0, 0)",
                (new_id(), asset_id, ids["root"], ids["folder"], f"{index}.mp4"),
            )
            if index >= 12:
                continue
            await c.execute(
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (asset_id, people[index % 3]),
            )
            if index % 2 == 0:
                await c.execute(
                    "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                    (asset_id, names[index % 4 // 2]),
                )
            if index % 3 == 1:
                await c.execute(
                    "INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)",
                    (asset_id, ids["song"]),
                )
            if index % 4 == 3:
                await c.execute(
                    "INSERT INTO stash_box_scans (id, asset_id, box_id, scanned_at)"
                    " VALUES (?, ?, ?, 0)",
                    (new_id(), asset_id, ids["box"]),
                )
            if index == 5:
                await c.execute("UPDATE assets SET keep_local = 1 WHERE id = ?", (asset_id,))
    ids["person"] = people[0]
    return ids


async def _columns(access: Repository, viewer: Viewer, asked: AssetFilter, hidden: bool) -> Any:
    return await access.facet_columns(
        viewer, _FACETS, asset_filter=asked, hidden_only=hidden, limit=50
    )


async def test_the_linked_columns_answer_as_the_walk_for_every_viewer(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _library(temp_db, actors, plain=20)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "person", ids["person"], actors.admin.id)
    await hide(temp_db, "site", ids["site"], actors.admin.id)
    await hide(temp_db, "song", ids["song"], actors.admin.id)
    await hide(temp_db, "asset", ids["file4"], actors.admin.id)
    listed = {"first": 0}
    linked_first = read_file_facets.FileFacets._linked_first

    async def counted(*args: Any, **kwargs: Any) -> AssetFilter:
        first = await linked_first(*args, **kwargs)
        listed["first"] += int(first is not args[3])
        return first

    viewers = {
        "shut": actors.admin,
        "locked": replace(actors.admin, concealment=Concealment.PLACEHOLDER),
        "open": replace(actors.admin, show_hidden=True),
        "guest": actors.guest,
    }
    filters = {
        "none": NO_FILTER,
        "videos": AssetFilter(where=Where("media_type", ("video",))),
        "resuming": AssetFilter(resume_min_ms=1000),
    }
    rest = {k: v for k, v in facet_column._MARKED_REST.items() if k != "enrichment"}
    for (label, viewer), (named, asked), hidden in (
        (pair, kind, hidden)
        for pair in viewers.items()
        for kind in filters.items()
        for hidden in (False, True)
    ):
        with monkeypatch.context() as patched:
            patched.setattr(read_file_facets.FileFacets, "_linked_first", counted)
            linked = await _columns(access, viewer, asked, hidden)
        with monkeypatch.context() as walked:
            walked.setattr(read_file_facets, "_ONLY_LINKED", {})
            walked.setattr(read_file_facets, "_MARKED_REST", rest)
            walked.setattr(facet_column, "_MARKED_REST", rest)
            assert linked == await _columns(access, viewer, asked, hidden), (label, named, hidden)
    # Listed first wherever the wall's total is stored: not one of these went to the walk alone.
    assert listed["first"] >= len(_LINKED) * 2 * 2
    # Behind a shut vault a hidden Site's usernames and a hidden song's artists go unnamed.
    locked = await _columns(access, viewers["locked"], NO_FILTER, False)
    assert locked["media"] and not locked["usernames"] and not locked["artists"]
    shown = await _columns(access, replace(actors.admin, show_hidden=True), NO_FILTER, False)
    assert {one.value for one in shown["usernames"]} == {"tidewalker0", "tidewalker1"}
    assert {one.value for one in shown["artists"]} == {"Orrin Vale"}
    assert {one.value: one.count for one in shown["career"]} == {"2012": 4, "2015": 4}
    assert {one.value: one.count for one in shown["enrichment"]}["never"] == 28


def _panel_steps(path: Path, viewer: Viewer) -> int:
    stepped = Counted(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer, [*_LINKED, "enrichment"], asset_filter=NO_FILTER, limit=50
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


async def test_the_linked_columns_cost_the_links_not_the_library(
    actors: Actors, temp_db: Database, tmp_path: Path
) -> None:
    """Each file added with no link costs these columns a few steps, not a read of it."""
    await _library(temp_db, actors, plain=100)
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_panel_steps, path, actors.admin)
    await _library(temp_db, actors, plain=400, run="more")
    large = await asyncio.to_thread(_panel_steps, path, actors.admin)
    # Counted without the schema read, which once padded both sides of a ratio here.
    assert (large - small) / 412 < 15, f"{small} steps with 112 files, {large} with 524"
