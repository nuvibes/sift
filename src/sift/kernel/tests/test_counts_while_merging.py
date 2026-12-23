# SPDX-License-Identifier: AGPL-3.0-or-later
"""Something being merged away is counted by no card and no wall's total from its mark on, for every
kind it can be and every way a viewer and Hidden can stand; and the rule has one home."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import sift.kernel.access
from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    Viewer,
    merging,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.cards_beside_walls import Shelf, beside, readers, settled
from sift.testing.fixtures import Actors, create_user, hide

_TAG = "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'lent', 'lent', 0)"
_TAGGED = "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
_WALL = {"person": "people", "site": "sites", "song": "songs"}


async def _mark(database: Database, shelf: Shelf) -> None:
    one = [merging.Going(shelf.going, "Bryn C", 1)]
    async with database.write() as connection:
        await merging.mark(connection, shelf.kind, one, keeping=shelf.kept, now=1)


@pytest.mark.integration
@pytest.mark.parametrize("hidden", [False, True], ids=["shown", "hidden"])
@pytest.mark.parametrize("kind", ["person", "site", "song"])
async def test_no_card_and_no_total_counts_what_is_being_merged_away(
    kind: str, hidden: bool, temp_db: Database, access: Repository, actors: Actors
) -> None:
    """`hidden`: the one going is in the admin's Hidden, and is taken off once and not twice."""
    shelf = await Shelf(temp_db, kind).build(files=6, kept=2, hidden=1, actors=actors)
    if hidden:
        await hide(temp_db, kind, shelf.going, actors.admin.id)
        await settled(temp_db)
    # Shown one file, which the one going is not on: nothing of theirs changes.
    some = await create_user(temp_db, actors.guest.role)
    lent = new_id()
    await temp_db.execute(_TAG, (lent,))
    await temp_db.execute(_TAGGED, (shelf.files[-1], lent))
    await access.grant(ObjectType.TAG, lent, some.id, Effect.SHARE)
    await settled(temp_db)
    who = readers(actors) | {"a guest of one file": some}
    before = {name: await beside(access, viewer, shelf) for name, viewer in who.items()}

    await _mark(temp_db, shelf)

    for name, viewer in who.items():
        was, said = before[name], await beside(access, viewer, shelf)
        unseen = viewer is some or (hidden and name in ("admin", "admin, locked tiles"))
        assert said[(_WALL[kind],)] == was[(_WALL[kind],)] - (0 if unseen else 1), name
        fewer = {at[0] for at in was if len(at) > 1 and said[at] < was[at]}
        expected = {"tag", "collection", "site"} | ({"photo_set"} if kind != "song" else set())
        expected |= {"person"} if kind != "person" else set()
        expected |= {"song"} if kind != "song" else set()
        assert fewer == (set() if unseen else expected), name
        # The Sites wall's own panel: a network going is no value of Part of.
        parts = await access.site_facets(viewer, "parent")
        assert shelf.going not in {one.value for one in parts}

    async with temp_db.write() as connection:
        await merging.let_go(connection, kind, shelf.kept)
    for name, viewer in who.items():
        assert await beside(access, viewer, shelf) == before[name], name


@pytest.mark.integration
async def test_a_network_being_merged_away_is_no_value_of_part_of(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    shelf = await Shelf(temp_db, "site").build(files=6, kept=2, hidden=0, actors=actors)
    await temp_db.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (shelf.going, shelf.kept))
    await settled(temp_db)

    async def networks(viewer: Viewer) -> set[str]:
        return {one.value for one in await access.site_facets(viewer, "parent")}

    assert all([shelf.going in await networks(one) for one in readers(actors).values()])
    await _mark(temp_db, shelf)
    assert not any([shelf.going in await networks(one) for one in readers(actors).values()])


_LOOP = (
    "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_by, created_at)"
    " VALUES (?, ?, 0, 1000, ?, 0)"
)
_COLLECTION = "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, 'Shelf', ?, 0)"
_IN_IT = "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)"


#: No statement reads the side going without naming its column, or the table it is in.
_SPELLS_IT = re.compile(r"\blosing_id\b|\b(?:FROM|JOIN)\s+merging\b", re.IGNORECASE)


@pytest.mark.unit
def test_what_is_being_merged_away_is_read_in_one_module() -> None:
    """Every other statement of the kernel's access takes the clause from `merging`."""
    home = Path(sift.kernel.access.__file__).parent
    spelled = {
        path.relative_to(home).as_posix()
        for path in home.rglob("*.py")
        if _SPELLS_IT.search(path.read_text(encoding="utf-8"))
    }
    assert spelled == {"merging.py"}
