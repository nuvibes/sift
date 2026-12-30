# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files that arrived on a day, as one User may see them now: the ones still on record, and the
ones since gone, from what was kept as each went."""

from __future__ import annotations

import pytest

from sift.slices.insights.metrics import rows_of
from sift.slices.insights.tests.conftest import END, START, World

pytestmark = pytest.mark.integration

SITE, SITE_TWO = "site-1", "site-2"


async def _file(world: World, added_at: int, *, hidden: bool | None) -> str:
    """A file; `hidden=None` leaves no verdict, which is a file the User may not see."""
    file = await world.add_file(hidden=bool(hidden))
    await world.run("UPDATE assets SET added_at = ? WHERE id = ?", (added_at, file))
    if hidden is None:
        await world.run("DELETE FROM viewer_assets WHERE asset_id = ?", (file,))
    return file


async def _under(world: World, file: str, site: str, username: str) -> None:
    await world.run(
        "INSERT OR IGNORE INTO sites (id, name, created_at) VALUES (?, ?, 1)",
        (site, "Site " + site),
    )
    await world.run(
        "INSERT OR IGNORE INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 1)",
        (username, site, username),
    )
    await world.run(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (file, username)
    )


async def _added(world: World, metric: str, start: int = START) -> list[tuple[str, int, int]]:
    rows = await rows_of(
        metric, world.db.fetch_all, {"user": world.user, "start": start, "end": END}
    )
    return sorted((row["key"], row["whole"], row["hidden"]) for row in rows)


async def test_only_the_files_this_user_may_see_are_counted(world: World) -> None:
    await _file(world, START, hidden=False)
    await _file(world, START + 10, hidden=True)
    await _file(world, START + 20, hidden=None)
    await _file(world, START - 1, hidden=False)
    await _file(world, END, hidden=False)

    assert await _added(world, "files_added") == [("", 2, 1)]


async def test_nothing_arrived_is_no_row_rather_than_a_zero(world: World) -> None:
    await _file(world, START - 1, hidden=False)
    await _file(world, START, hidden=None)

    assert await _added(world, "files_added") == []
    assert await _added(world, "files_added:site") == []


async def test_by_site_a_file_counts_once_and_a_hidden_site_hides_it_all(world: World) -> None:
    one, two, three = [await _file(world, START + n, hidden=False) for n in range(3)]
    await _file(world, START + 3, hidden=False)
    # Two usernames of one Site on one file: one file under that Site.
    await _under(world, one, SITE, "name-a")
    await _under(world, one, SITE, "name-b")
    await _under(world, two, SITE_TWO, "name-c")
    await _under(world, three, SITE_TWO, "name-c")
    await world.run(
        "INSERT INTO site_user_state (site_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 1)",
        (SITE, world.user),
    )
    # Last: a link recomputes a file's verdict, and one with no folder recomputes to none.
    for file, hidden in ((one, False), (two, False), (three, True)):
        await world.set_hidden(file, hidden)

    assert await _added(world, "files_added:site") == [(SITE, 1, 1), (SITE_TWO, 2, 1)]
    assert await _added(world, "files_added") == [("", 4, 1)]


async def test_a_file_that_went_counts_beside_the_ones_still_here(world: World) -> None:
    here, gone, held = [await _file(world, START + n, hidden=False) for n in range(3)]
    for file in (here, gone, held):
        await _under(world, file, SITE, "name-a")
        await world.set_hidden(file, file == held)
    for file in (gone, held):
        await world.run("DELETE FROM assets WHERE id = ?", (file,))

    assert await _added(world, "files_added") == [("", 3, 1)]
    assert await _added(world, "files_added:site") == [(SITE, 3, 1)]
