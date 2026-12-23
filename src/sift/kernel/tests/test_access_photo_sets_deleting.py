# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Photo Set being deleted is read as though it were gone, whoever asks and however, while its
row and its pictures are still there."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from sift.kernel.access import (
    ENTITY_SORT_KEYS,
    Concealment,
    EntityNarrowing,
    Repository,
    Viewer,
    related_filter,
)
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.repository.wall_photo_sets import photo_sets_query
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World, hide
from sift.testing.steps import Counted

_BEGIN = (
    "INSERT INTO photo_set_deleting (photo_set_id, actor_kind, recorded, started_at)"
    " VALUES (?, 'user', 1, 0)"
)
_SET = "INSERT INTO photo_sets (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)"
_IN_SET = "INSERT INTO photo_set_items (asset_id, photo_set_id) VALUES (?, ?)"


def _ways(actors: Actors) -> list[Viewer]:
    return [
        one
        for base in (actors.admin, actors.guest)
        for one in (
            base,
            replace(base, show_hidden=True),
            replace(base, concealment=Concealment.PLACEHOLDER),
        )
    ]


async def _shared(database: Database, world: World, actors: Actors) -> None:
    await database.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'root', ?, ?, 'share', 0)",
        (new_id(), world.root, actors.guest.id),
    )


async def _a_set(database: Database, name: str, *assets: str, tag: str | None = None) -> str:
    made = new_id()
    await database.execute(_SET, (made, name, name))
    for asset in assets:
        await database.execute(_IN_SET, (asset, made))
    if tag is not None:
        await database.execute(
            "INSERT INTO photo_set_tags (photo_set_id, tag_id) VALUES (?, ?)", (made, tag)
        )
    return made


async def _reads(access: Repository, viewer: Viewer, world: World, going: str) -> dict[str, object]:
    """Every read of Photo Sets there is, asked about the one going."""
    added = EntityNarrowing.of("photo_set", {"added": ["..2100-01-01"]})
    reads: dict[str, object] = {
        f"the wall by {sort}": await access.list_photo_sets(viewer, limit=50, sort=sort)
        for sort in ENTITY_SORT_KEYS
    }
    reads["one card a page"] = await access.list_photo_sets(viewer, limit=1)
    reads["typed"] = await access.list_photo_sets(viewer, "going", limit=50)
    reads["on a file"] = await access.list_photo_sets(
        viewer, limit=50, asset_filter=related_filter(asset=world.loose), count_narrowed=True
    )
    reads["on a tag"] = await access.list_photo_sets(
        viewer, limit=50, asset_filter=related_filter(tag=world.tag)
    )
    reads["narrowed"] = await access.list_photo_sets(viewer, limit=50, narrowing=added)
    reads["by id"] = await access.visible_photo_set(viewer, going)
    reads["its place"] = await access.position_of_photo_set(viewer, going)
    reads["its name"] = await access.photo_set_names(viewer, [going])
    for facet in ("created", "cover", "sharing") if viewer.is_admin else ("cover",):
        reads[f"by {facet}"] = await access.photo_set_facets(viewer, facet)
    return reads


@pytest.mark.parametrize("hidden", [False, True])
async def test_a_set_being_deleted_is_read_as_one_that_is_gone(
    access: Repository, actors: Actors, world: World, temp_db: Database, hidden: bool
) -> None:
    await _shared(temp_db, world, actors)
    await _a_set(temp_db, "stays", world.twin)
    await _a_set(temp_db, "stays empty")
    # Hidden, it keeps its pictures from the other sets' counts until each is let go.
    shared = () if hidden else (world.solo, world.twin)
    going = await _a_set(temp_db, "going", world.loose, *shared, tag=world.tag)
    if hidden:
        for one in (actors.admin, actors.guest):
            await hide(temp_db, "photo_set", going, one.id)
    # The control: somebody is shown it everywhere before its delete begins.
    open_eyes = replace(actors.admin, show_hidden=True)
    before = await _reads(access, open_eyes, world, going)
    assert all(going in repr(one) or name in ("its place", "one card a page") or "by " in name
               for name, one in before.items())  # fmt: skip
    assert before["its place"] is not None and before["by id"] is not None

    await temp_db.execute(_BEGIN, (going,))
    begun = [await _reads(access, one, world, going) for one in _ways(actors)]
    assert (await temp_db.fetch_all("SELECT COUNT(*) AS n FROM photo_sets"))[0]["n"] == 4

    await temp_db.execute("DELETE FROM photo_sets WHERE id = ?", (going,))
    gone = [await _reads(access, one, world, going) for one in _ways(actors)]
    for viewer, during, after in zip(_ways(actors), begun, gone, strict=True):
        assert going not in repr(during)
        for name, answer in after.items():
            assert during[name] == answer, (name, viewer.role, viewer.show_hidden)


async def test_an_empty_set_being_deleted_is_off_an_admins_total(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _shared(temp_db, world, actors)
    going = await _a_set(temp_db, "going")
    assert (await access.list_photo_sets(actors.admin)).total == 2
    await temp_db.execute(_BEGIN, (going,))
    page = await access.list_photo_sets(actors.admin)
    assert ([one.id for one in page.items], page.total) == ([world.photo_set], 1)
    # A guest was never shown it, so nothing comes off theirs.
    assert (await access.list_photo_sets(actors.guest)).total == 1


async def test_a_plain_wall_asks_a_few_steps_a_set_about_deletes(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """With nothing being deleted, against the same statement without the rule."""
    many = 200
    async with temp_db.write() as connection:
        for at in range(many):
            await connection.execute(_SET, (new_id(), f"set {at:03}", f"set {at:03}"))
    # The statement and its binds as the wall itself asks them.
    asked: list[tuple[str, dict[str, object]]] = []
    fetch = temp_db.fetch_all

    async def kept(sql: str, params: dict[str, object]) -> object:
        asked.append((sql, params))
        return await fetch(sql, params)

    temp_db.fetch_all = kept  # type: ignore[assignment, method-assign]
    await access.list_photo_sets(actors.admin, limit=50)
    ((sql, params),) = asked
    assert sql == photo_sets_query("1", plain="seen")
    rule = not_being_deleted("ps.id")
    assert sql.count(rule) == 1
    counted = Counted(temp_db.path)
    try:
        await counted.fetch_all(sql, params)
        # nosemgrep: sift-no-string-built-sql (the same constant text with its one rule taken out)
        await counted.fetch_all(sql.replace(rule, "1"), params)
    finally:
        counted.connection.close()
    with_it, without = counted.each
    assert 0 < with_it - without <= 12 * (many + 1), json.dumps(counted.each)


def test_the_rule_takes_a_column_alone() -> None:
    with pytest.raises(ValueError, match="column"):
        not_being_deleted("ps.id) OR (1")
