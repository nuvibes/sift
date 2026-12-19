# SPDX-License-Identifier: AGPL-3.0-or-later
"""Walls of files read at their edges, each held to the viewer: a shuffled place for a file that is
not there, a page made only of pins under a sort the viewer's own key leads, a page read while the
viewer's counts refill, and facet columns answered off the stored counts less a complement."""

from __future__ import annotations

import pytest

from sift.kernel.access import (
    AssetFilter,
    Effect,
    FacetCount,
    Not,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility_refill,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio


async def _share(access: Repository, viewer: Viewer, *asset_ids: str) -> None:
    for asset_id in asset_ids:
        await access.grant(ObjectType.ITEM, asset_id, viewer.id, Effect.SHARE)


async def _pin(database: Database, asset_id: str, viewer: Viewer) -> None:
    await database.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, pinned, updated_at) VALUES (?, ?, 1, 0)"
        " ON CONFLICT(asset_id, user_id) DO UPDATE SET pinned = 1",
        (asset_id, viewer.id),
    )


def _counts(rows: list[FacetCount]) -> dict[str, int]:
    return {str(row.value): int(row.count) for row in rows}


async def test_a_shuffled_place_is_none_for_a_file_absent_or_not_shared(
    access: Repository, actors: Actors, world: World
) -> None:
    await _share(access, actors.guest, world.solo)

    absent = new_id()
    assert await access.position_of(actors.admin, absent, sort="random", seed=3) is None
    assert await access.position_of(actors.guest, absent, sort="random", seed=3) is None
    assert await access.position_of(actors.guest, world.twin, sort="random", seed=3) is None
    assert await access.position_of(actors.guest, world.solo, sort="random", seed=3) == 0
    admin_at = await access.position_of(actors.admin, world.twin, sort="random", seed=3)
    page = await access.visible_assets(actors.admin, limit=10, sort="random", seed=3)
    assert admin_at is not None
    assert page.items[admin_at].asset.id == world.twin


async def test_a_page_wholly_of_pins_under_a_keyed_sort_is_the_viewers_own_pins(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """`rating` leads with the viewer's own rated files; a page wholly inside the pins walks none
    of them, and a pin is the pinner's: the admin's floats nothing on a guest's wall."""
    await _share(access, actors.guest, world.solo, world.twin)
    await _pin(temp_db, world.twin, actors.admin)
    await _pin(temp_db, world.solo, actors.guest)

    admin = await access.visible_assets(actors.admin, limit=1, sort="rating", pinned_first=True)
    guest = await access.visible_assets(actors.guest, limit=1, sort="rating", pinned_first=True)

    assert [item.asset.id for item in admin.items] == [world.twin]
    assert admin.total == 3
    assert [item.asset.id for item in guest.items] == [world.solo]
    assert guest.total == 2


async def test_a_page_read_while_the_guests_counts_refill_shows_only_what_is_shared(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """While the counts refill they read low, so the walk's side is chosen by the whole library;
    what the page holds is the guest's all the same."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    await _share(access, actors.guest, world.solo)
    await temp_db.execute(
        "INSERT INTO visibility_refill (user_id, after) VALUES (?, '')", (actors.guest.id,)
    )

    for sort in ("newest", "rating"):
        page = await access.visible_assets(actors.guest, limit=10, sort=sort)
        assert [item.asset.id for item in page.items] == [world.solo], sort


async def test_a_page_for_a_viewer_with_no_kept_counts_walks_as_one_who_sees_nothing(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A guest with no kept counts and no refill owed is read as seeing none of the library: a
    share is still shown, and nothing else."""
    await _share(access, actors.guest, world.solo)
    await temp_db.execute("DELETE FROM viewer_stats WHERE user_id = ?", (actors.guest.id,))
    await temp_db.execute("DELETE FROM visibility_refill WHERE user_id = ?", (actors.guest.id,))

    page = await access.visible_assets(actors.guest, limit=10, sort="newest", count_total=False)

    assert [item.asset.id for item in page.items] == [world.solo]


async def test_a_column_under_the_absence_of_a_named_thing_counts_the_files_without_it(
    access: Repository, actors: Actors, world: World
) -> None:
    """`-person:X` is not a question of a dimension's absence, so no presence column is taken
    away; the files without the person are counted as they are."""
    await _share(access, actors.guest, world.solo, world.twin)
    without = AssetFilter(where=Not(Where("people", (world.person,))))

    assert _counts(await access.facet_counts(actors.admin, "media", asset_filter=without)) == {
        "video": 2
    }
    assert _counts(await access.facet_counts(actors.guest, "media", asset_filter=without)) == {
        "video": 1
    }


async def test_a_column_asked_of_every_kind_is_the_stored_column_whole(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """While the counts kept per kind are still filling, a question of kinds is the stored column
    less the kinds it leaves out; every kind leaves none out, so the answer is the unfiltered one,
    for each viewer by what they are shown."""
    await temp_db.execute("UPDATE visibility_by_media SET done = 0 WHERE id = 1")
    every_kind = AssetFilter(where=Where("media_type", ("gif", "image", "video")))

    async def people(viewer: Viewer) -> dict[str, int]:
        counted = _counts(await access.facet_counts(viewer, "people", asset_filter=every_kind))
        assert counted == _counts(await access.facet_counts(viewer, "people")), viewer.role
        return counted

    admin = await people(actors.admin)
    assert admin[world.person] == 1
    assert await people(actors.guest) == {}
    await _share(access, actors.guest, world.twin)
    assert world.person not in await people(actors.guest)
    await _share(access, actors.guest, world.solo)
    assert (await people(actors.guest))[world.person] == 1


async def test_the_folder_column_keeps_its_largest_name_counted_with_everything_below_it(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """`leaf` holds the most files directly, `top` the most with everything below it: one row of
    the column is `top`, counted whole, which is what choosing it filters to."""
    in_top = new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, 'video', 0)",
        (in_top, f"digest-{in_top}"),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, 'top/in_top.mp4', 'in_top.mp4', 0, 0)",
        (new_id(), in_top, world.root, world.top),
    )

    assert _counts(await access.facet_counts(actors.admin, "in", limit=1)) == {"top": 3}
    assert await access.facet_counts(actors.guest, "in", limit=1) == []
    await _share(access, actors.guest, world.loose)
    assert await access.facet_counts(actors.guest, "in", limit=1) == []
