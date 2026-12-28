# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of a list of files a viewer may see is a membership read of its own, seeking each id, and
answers exactly what the wall's rows for those ids answer, for every way a viewer sees."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.repository import read_listed_files
from sift.kernel.access.repository.read_listed_files import ListedFileReads
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration


async def _file(database: Database, world: World, folder: str | None, *, present: bool) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        (asset_id, f"digest-{asset_id}"),
    )
    await database.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " status, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0)",
        (
            new_id(),
            asset_id,
            world.root,
            folder,
            f"{asset_id}.mp4",
            f"{asset_id}.mp4",
            "present" if present else "missing",
        ),
    )
    return asset_id


async def _same(access: Repository, viewer: Viewer, ids: list[str]) -> set[str]:
    """The membership read's answer, proved equal to the wall's rows for the same ids."""
    seen = await access.visible_of(viewer, ids)
    assert seen == set(await access.assets_of(viewer, ids)), viewer
    return seen


async def test_the_answer_is_the_walls_for_every_way_a_viewer_sees(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    concealed = await _file(temp_db, world, world.mid, present=True)
    unreached = await _file(temp_db, world, world.mid, present=False)
    gone = await _file(temp_db, world, world.mid, present=True)
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (gone,))
    ids = [world.solo, world.twin, world.loose, concealed, unreached, gone, "not-a-file"]
    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    shut, tiles = actors.admin, replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    opened = replace(actors.admin, show_hidden=True)
    for user in (actors.admin, actors.guest):
        await hide(temp_db, "asset", concealed, user.id)

    everyone = (shut, tiles, opened, actors.guest, replace(actors.guest, show_hidden=True))
    seen = {viewer: await _same(access, viewer, ids) for viewer in everyone}
    assert seen[shut] == {world.solo, world.twin, world.loose, unreached}
    assert seen[tiles] == seen[opened] == seen[shut] | {concealed}
    assert seen[actors.guest] == {world.solo, world.twin, unreached}

    # Each thing hidden, then shown again: the vault's answer moves, and the two reads with it.
    for kind, thing in (
        ("person", world.person),
        ("tag", world.tag),
        ("folder", world.leaf),
        ("root", world.root_two),
        ("root", world.root),
    ):
        for user in (actors.admin, actors.guest):
            await hide(temp_db, kind, thing, user.id)
            for viewer in everyone:
                await _same(access, viewer, ids)
            await hide(temp_db, kind, thing, user.id, hidden=False)
        assert {viewer: await _same(access, viewer, ids) for viewer in everyone} == seen
    await hide(temp_db, "person", world.person, actors.admin.id)
    assert world.solo not in await _same(access, shut, ids)
    assert world.solo in await _same(access, opened, ids)
    assert await access.visible_of(shut, []) == set()


async def test_each_id_is_one_seek_and_nothing_is_walked(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("ANALYZE")
    plan = [
        str(row["detail"])
        for row in await temp_db.fetch_all(
            # nosemgrep: sift-no-string-built-sql
            "EXPLAIN QUERY PLAN " + read_listed_files._VISIBLE_OF,
            {"ids": "[]", "viewer": actors.admin.id, "reveal": 0},
        )
    ]
    walked = [step for step in plan if step.startswith("SCAN") and not step.startswith("SCAN j")]
    assert not walked, plan
    assert any(step.startswith("SEARCH a USING") and "(id=?)" in step for step in plan), plan
    assert any(
        step.startswith("SEARCH seen") and "(user_id=? AND asset_id=?)" in step for step in plan
    ), plan


def _steps(path: Path, viewer: Viewer, ids: list[str]) -> int:
    stepped = Counted(path)
    try:
        found = asyncio.run(
            ListedFileReads(cast(Any, stepped), cast(Any, None)).visible_of(viewer, ids)
        )
        assert found == set(ids)
        return stepped.steps
    finally:
        stepped.connection.close()


async def test_its_cost_is_the_list_not_the_library(
    access: Repository, actors: Actors, world: World, temp_db: Database, tmp_path: Path
) -> None:
    """Four times the library costs the same twenty ids nothing more."""
    asked = [await _file(temp_db, world, world.mid, present=True) for _ in range(20)]
    for _ in range(200):
        await _file(temp_db, world, world.leaf, present=True)
    await temp_db.execute("ANALYZE")
    path = tmp_path / "test.sqlite3"
    small = await asyncio.to_thread(_steps, path, actors.admin, asked)
    for _ in range(600):
        await _file(temp_db, world, world.leaf, present=True)
    await temp_db.execute("ANALYZE")
    large = await asyncio.to_thread(_steps, path, actors.admin, asked)
    assert large <= small * 1.1, f"{small} steps among 223 files, {large} among 823"


async def test_asking_which_files_are_seen_costs_less_than_reading_their_rows(
    access: Repository, actors: Actors, world: World, temp_db: Database, tmp_path: Path
) -> None:
    asked = [await _file(temp_db, world, world.mid, present=True) for _ in range(20)]
    path = tmp_path / "test.sqlite3"

    def rows() -> int:
        stepped = Counted(path)
        try:
            reads = ListedFileReads(cast(Any, stepped), cast(Any, None))
            assert set(asyncio.run(reads.assets_of(actors.admin, asked))) == set(asked)
            return stepped.steps
        finally:
            stepped.connection.close()

    seen = await asyncio.to_thread(_steps, path, actors.admin, asked)
    drawn = await asyncio.to_thread(rows)
    assert 2 * seen < drawn, f"{seen} steps to say which are seen, {drawn} to read their rows"
