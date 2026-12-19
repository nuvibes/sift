# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups of faces waiting for a name, as each viewer may see them: an admin every group, a
guest only the faces on files shared with them, and a group they see none of is not there."""

from __future__ import annotations

import pytest

import sift.slices.faces.schema  # noqa: F401  (the face tables the waiting reads join)
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio


async def _pile(database: Database, *asset_ids: str, status: str = "open") -> str:
    """One group with one face on each of these files."""
    pile_id = new_id()
    await database.execute(
        "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
        "VALUES (?, ?, X'00', 1, 0, 0)",
        (pile_id, status),
    )
    for asset_id in asset_ids:
        await database.execute(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, "
            "pile_id, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, 0)",
            (new_id(), asset_id, pile_id),
        )
    return pile_id


@pytest.fixture
async def piles(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> tuple[str, str, str]:
    """`both` has faces on solo and twin, `twin_only` on twin alone, `set_aside` is ignored; the
    guest is shown solo and nothing else."""
    both = await _pile(temp_db, world.solo, world.twin)
    twin_only = await _pile(temp_db, world.twin)
    set_aside = await _pile(temp_db, world.solo, status="ignored")
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    return both, twin_only, set_aside


async def test_the_sizes_of_the_wall_count_only_the_faces_this_viewer_sees(
    access: Repository, actors: Actors, piles: tuple[str, str, str]
) -> None:
    # The admin sees two faces of `both` and one of `twin_only`.
    assert await access.waiting_pile_sizes(actors.admin, "open", at_least=2) == (1, 1)
    assert await access.waiting_pile_sizes(actors.admin, "open", at_least=1) == (2, 0)
    # The guest sees one face of `both` and nothing of `twin_only`, which is not under the floor:
    # it is not there at all.
    assert await access.waiting_pile_sizes(actors.guest, "open", at_least=2) == (0, 1)
    assert await access.waiting_pile_sizes(actors.guest, "open", at_least=0) == (1, 0)
    assert await access.waiting_pile_sizes(actors.guest, "ignored", at_least=1) == (1, 0)


async def test_a_page_of_the_wall_lists_and_totals_only_what_this_viewer_sees(
    access: Repository, actors: Actors, piles: tuple[str, str, str]
) -> None:
    both, twin_only, _ = piles

    assert await access.waiting_pile_page(actors.admin, "open", limit=10, offset=0) == (
        [(both, 2), (twin_only, 1)],
        2,
    )
    assert await access.waiting_pile_page(actors.guest, "open", limit=10, offset=0) == (
        [(both, 1)],
        1,
    )
    # A ceiling bounds a group by the faces this viewer sees, not by the faces it holds.
    assert await access.waiting_pile_page(actors.admin, "open", limit=10, offset=0, ceiling=1) == (
        [(twin_only, 1)],
        1,
    )
    assert await access.waiting_pile_page(actors.guest, "open", limit=10, offset=0, floor=2) == (
        [],
        0,
    )


async def test_a_place_on_the_wall_is_none_for_a_group_this_viewer_cannot_see(
    access: Repository, actors: Actors, piles: tuple[str, str, str]
) -> None:
    both, twin_only, _ = piles

    assert await access.waiting_pile_place(actors.admin, "open", both) == 0
    assert await access.waiting_pile_place(actors.admin, "open", twin_only) == 1
    assert await access.waiting_pile_place(actors.guest, "open", both) == 0
    assert await access.waiting_pile_place(actors.guest, "open", twin_only) is None
    assert await access.waiting_pile_place(actors.admin, "open", twin_only, floor=2) is None
    assert await access.waiting_pile_place(actors.admin, "open", "") is None


async def test_the_faces_of_named_groups_count_what_this_viewer_sees_whatever_their_status(
    access: Repository, actors: Actors, piles: tuple[str, str, str]
) -> None:
    both, twin_only, set_aside = piles
    asked = [both, twin_only, set_aside, both, new_id()]

    assert await access.waiting_faces_of(actors.admin, asked) == {
        both: 2,
        twin_only: 1,
        set_aside: 1,
    }
    assert await access.waiting_faces_of(actors.guest, asked) == {both: 1, set_aside: 1}
    assert await access.waiting_faces_of(actors.guest, []) == {}
