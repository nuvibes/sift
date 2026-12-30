# SPDX-License-Identifier: AGPL-3.0-or-later
"""A tag card's Loops cell: the Loops that carry the tag themselves, counted as the tag's own Loops
wall lists them, at the cost of the Loops of the tags on the page."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.repository.read_counts import CountReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

_NO_STORE: Any = None


async def _tag(db: Database) -> str:
    one = new_id()
    await db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        (one, one, sort_key(one), _EPOCH),
    )
    return one


async def _loops(db: Database, asset_id: str, tag_id: str, many: int) -> None:
    for _ in range(many):
        loop = new_id()
        await db.execute(
            "INSERT INTO loops (id, asset_id, start_ms, end_ms, name, created_by, created_at)"
            " VALUES (?, ?, 0, 4000, 'x', NULL, 0)",
            (loop, asset_id),
        )
        await db.execute("INSERT INTO loop_tags (loop_id, tag_id) VALUES (?, ?)", (loop, tag_id))


async def test_the_cell_is_what_the_tags_loops_wall_lists_for_everybody(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    own, busy = await _tag(temp_db), await _tag(temp_db)
    # `world.tag` is on the file and on its Loops: reached both ways, each counted once.
    for tag, asset_id, many in (
        (own, world.solo, 2),
        (own, world.twin, 3),
        (busy, world.loose, 9),
        (world.tag, world.solo, 4),
    ):
        await _loops(temp_db, asset_id, tag, many)
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await temp_db.execute("ANALYZE")

    tags = [own, busy, world.tag]
    said = {}
    for who, viewer in (
        ("shut", actors.admin),
        ("open", replace(actors.admin, show_hidden=True)),
        ("guest", actors.guest),
    ):
        cells = await access.card_counts(viewer, "tag", tags)
        said[who] = [cells[tag]["loops"] for tag in tags]
        walls = [(await access.list_loops(viewer, limit=1, tag=tag)).total for tag in tags]
        assert said[who] == walls, who
    assert said == {"shut": [2, 9, 6], "open": [5, 9, 6], "guest": [2, 0, 6]}


async def _steps(db: Database, viewer: Viewer, tags: list[str]) -> int:
    counted: Any = Counted(db.path)
    try:
        await CountReads(counted, _NO_STORE).card_counts(viewer, "tag", tags)
        return int(counted.steps)
    finally:
        counted.connection.close()


async def test_a_card_costs_nothing_for_loops_under_a_tag_that_is_not_on_the_page(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Nearly every Loop under one tag is what leads the planner to read all of them a card."""
    busy, page = await _tag(temp_db), [await _tag(temp_db) for _ in range(20)]
    await _loops(temp_db, world.solo, page[0], 1)
    await _loops(temp_db, world.solo, busy, 40)
    await temp_db.execute("ANALYZE")
    few = await _steps(temp_db, actors.admin, page)
    await _loops(temp_db, world.solo, busy, 90)
    await temp_db.execute("ANALYZE")
    many = await _steps(temp_db, actors.admin, page)
    assert many - few < 90, "a step a Loop would be more"
    assert await _steps(temp_db, actors.admin, [*page, busy]) - many > 90, "the count sees Loops"
