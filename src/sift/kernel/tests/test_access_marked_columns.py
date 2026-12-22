# SPDX-License-Identifier: AGPL-3.0-or-later
"""The columns a file leaves its one value only by a mark of the viewer's or a Loop (Favorites, O
count, View status, Loops) are read on a stored total from the marked files alone, the rest under
that value: the same answers the files' own grouping gives, for every viewer, at a cost that
follows the marks, not the library."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER, AllOf, AssetFilter, Where
from sift.kernel.access.repository import facet_column, read_file_facets
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_MARKED = ["fav", "o_count", "viewed", "loops"]
_FACETS = [*_MARKED, "media"]


async def _library(temp_db: Database, actors: Actors, plain: int, tag: str = "") -> dict[str, str]:
    """`plain` files nobody marked, and twelve each marked another way by the admin and the guest:
    hearts, O counts, views, a place held part-way, Loops; one tag on the first four."""
    ids = {name: new_id() for name in ("root", "f1", "tag")}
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
        await c.execute(
            "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)",
            (ids["tag"], f"Quay {plain}{tag}"),
        )
        for index in range(plain + 12):
            asset_id = new_id()
            ids[f"file{index}"] = asset_id
            await c.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at,"
                " size_bytes, duration_ms) VALUES (?, ?, ?, 'f', ?, 9, 600000)",
                (asset_id, f"digest-{plain}{tag}-{index}", ("video", "image")[index % 2], index),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 'f', 0, 0)",
                (new_id(), asset_id, ids["root"], ids["f1"], f"{index}.mp4"),
            )
            if index >= 12:
                continue
            if index < 4:
                await c.execute(
                    "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
                    (asset_id, ids["tag"]),
                )
            if index % 3 == 0:
                await c.execute(
                    "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_at)"
                    " VALUES (?, ?, 0, 5000, 0)",
                    (new_id(), asset_id),
                )
            for user, shift in ((actors.admin.id, 0), (actors.guest.id, 1)):
                at = index + shift
                await c.execute(
                    "INSERT INTO asset_user_state (asset_id, user_id, favorite, o_count,"
                    " last_viewed_at, resume_ms, updated_at) VALUES (?, ?, ?, ?, ?, ?, 0)",
                    (
                        asset_id,
                        user,
                        int(at % 2 == 0),
                        (0, 1, 3, 1)[at % 4],
                        at if at % 3 != 2 else None,
                        200000 if at % 5 == 1 else None,
                    ),
                )
    return ids


async def _both(access: Repository, viewer: Viewer, asked: AssetFilter, hidden: bool) -> Any:
    return await access.facet_columns(
        viewer, _FACETS, asset_filter=asked, hidden_only=hidden, limit=50
    )


async def test_the_marked_columns_answer_as_the_walk_for_every_viewer(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _library(temp_db, actors, plain=20)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "tag", ids["tag"], actors.admin.id)
    await hide(temp_db, "asset", ids["file7"], actors.admin.id)
    read = {"rest": 0}
    with_rest = read_file_facets.FileFacets._with_rest

    async def counted(*args: Any, **kwargs: Any) -> Any:
        read["rest"] += 1
        return await with_rest(*args, **kwargs)

    viewers = {
        "shut": actors.admin,
        "locked": replace(actors.admin, concealment=Concealment.PLACEHOLDER),
        "open": replace(actors.admin, show_hidden=True),
        "guest": actors.guest,
    }
    filters = {
        "none": NO_FILTER,
        "resuming": AssetFilter(resume_min_ms=1000),
        "videos": AssetFilter(where=Where("media_type", ("video",))),
    }
    for (label, viewer), (named, asked), hidden in (
        (pair, kind, hidden)
        for pair in viewers.items()
        for kind in filters.items()
        for hidden in (False, True)
    ):
        before = read["rest"]
        with monkeypatch.context() as patched:
            patched.setattr(read_file_facets.FileFacets, "_with_rest", counted)
            marked = await _both(access, viewer, asked, hidden)
        with monkeypatch.context() as walked:
            walked.setattr(read_file_facets, "_MARKED_REST", {})
            walked.setattr(facet_column, "_MARKED_REST", {})
            assert marked == await _both(access, viewer, asked, hidden), (label, named, hidden)
        # A wall of hidden files alone is empty where nothing is hidden, and reads no column.
        # The files with a Loop are listed from every Loop there is, which only an admin's read
        # does: anybody else's column of Loops is counted over their own files.
        rests = len(_MARKED) - (not viewer.is_admin)
        assert read["rest"] - before == rests or (hidden and not marked["fav"])
    shown = await _both(access, actors.admin, NO_FILTER, False)
    assert {one.value for one in shown["viewed"]} == {"done", "none"}
    resuming = await _both(access, actors.admin, AssetFilter(resume_min_ms=1000), False)
    assert "continue" in {one.value for one in resuming["viewed"]}


async def test_a_question_that_narrows_groups_every_file_it_keeps(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """Where the total is not stored the column is the files' own grouping: no rest is read."""
    ids = await _library(temp_db, actors, plain=4)
    for kind, expected in (("video", {"yes": 2}), ("image", {"no": 2})):
        both = AllOf((Where("tags", (ids["tag"],)), Where("media_type", (kind,))))
        columns = await access.facet_columns(
            actors.admin, ["fav"], asset_filter=AssetFilter(where=both)
        )
        assert {one.value: one.count for one in columns["fav"]} == expected


def _panel_steps(path: Path, viewer: Viewer) -> int:
    stepped = Counted(path)
    try:
        asyncio.run(
            FileReads(cast(Any, stepped), cast(Any, None)).facet_columns(
                viewer, _MARKED, asset_filter=NO_FILTER, limit=50
            )
        )
        return stepped.steps
    finally:
        stepped.connection.close()


@pytest.mark.parametrize("concealment", [Concealment.FULLY_GONE, Concealment.PLACEHOLDER])
async def test_the_marked_columns_cost_the_marks_not_the_library(
    actors: Actors, temp_db: Database, tmp_path: Path, concealment: Concealment
) -> None:
    """Each unmarked file added costs the four columns a few steps, not a read of it."""
    ids = await _library(temp_db, actors, plain=100)
    await hide(temp_db, "tag", ids["tag"], actors.admin.id)
    viewer = replace(actors.admin, concealment=concealment)
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_panel_steps, path, viewer)
    await _library(temp_db, actors, plain=400, tag="more")
    large = await asyncio.to_thread(_panel_steps, path, viewer)
    # Counted without the schema read, which once padded both sides of a ratio here.
    assert (large - small) / 412 < 6, f"{small} steps with 112 files, {large} with 524"
