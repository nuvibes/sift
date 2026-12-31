# SPDX-License-Identifier: AGPL-3.0-or-later
"""A change of a few hundred files leaves their counts to the pages after it. What a read gives
in between: after a share fewer than are shown, after one is taken back the counts of now."""

from __future__ import annotations

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, visibility_settled
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_owed_counts import (
    _GRANT,
    _ROOTS,
    Library,
    _ends_true,
    _exact,
    _pressed,
)
from sift.kernel.tests.test_visibility_sums import _owed, _pages_end, library
from sift.testing import counts_read
from sift.testing.fixtures import Actors, World, counts_caught_up, plain_files

__all__ = ["library"]

_FILES = "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ?"
#: The number before it was lowered: these writes were counted while their press waited.
_BEFORE = 1_000


@pytest.fixture
async def guest(library: Library, monkeypatch: pytest.MonkeyPatch) -> str:
    """One shared the second largest root alone."""
    lib, database, _root = library
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 250)
    guest = lib.guests[0]
    await database.execute("DELETE FROM acl_grants WHERE subject_user_id = ?", (guest,))
    second = (await database.fetch_all(_ROOTS))[1]["id"]
    await _pressed(database, _GRANT, (new_id(), "root", second, guest, "share"))
    await _pages_end(database)
    return guest


async def _third(database: Database) -> str:
    """A root of a few hundred files."""
    return str((await database.fetch_all(_ROOTS))[2]["id"])


async def _files(database: Database, guest: str) -> int:
    [row] = await database.fetch_all(_FILES, (guest,))
    return int(row["n"])


async def _read(database: Database, guest: str) -> counts_read.Counts:
    async with database.write() as connection:
        return await counts_read.read(connection, guest)


@pytest.mark.regression
@pytest.mark.parametrize("kind", ["collection", "tag"])
async def test_a_thing_one_large_write_filled_opens_on_its_files_before_the_pages(
    temp_db: Database, world: World, actors: Actors, access: Repository, kind: str
) -> None:
    """A count of nought answers its page empty without a look, so one just filled never reads it."""
    await plain_files(temp_db, world.leaf, 400)
    thing = new_id()
    made, filled = {
        "collection": (
            "INSERT INTO collections (id, name, created_at) VALUES (?, 'Best of', 0)",
            "INSERT INTO collection_items (collection_id, asset_id, added_at)"
            " SELECT ?, id, 0 FROM assets",
        ),
        "tag": (
            "INSERT INTO tags (id, name, created_at) VALUES (?, 'dusk', 0)",
            "INSERT INTO asset_tags (tag_id, asset_id) SELECT ?, id FROM assets",
        ),
    }[kind]
    async with temp_db.write() as connection:
        await connection.execute(made, (thing,))
        await connection.execute(filled, (thing,))
    assert await _owed(temp_db) > 250, "the pages have run: this shows nothing"

    collection, tag = (thing, None) if kind == "collection" else (None, thing)
    page = await access.visible_assets(actors.admin, limit=50, collection_id=collection, tag_id=tag)
    assert len(page.items) == 50
    await counts_caught_up(temp_db)
    page = await access.visible_assets(actors.admin, limit=50, collection_id=collection, tag_id=tag)
    assert (len(page.items), page.total) == (50, 403)


class OneTooMany(AssertionError):
    """The debt below, and nothing else that may go wrong in its test."""


@pytest.mark.xfail(
    strict=True,
    raises=OneTooMany,
    reason="a guest's total is a kept number of the things with a count, and the count of a thing"
    " one large write removed waits for the pages behind it: one too many until they have run",
)
@pytest.mark.parametrize("kind", ["site", "tag"])
async def test_a_guests_total_is_right_in_the_moment_a_large_thing_is_gone(
    temp_db: Database, world: World, actors: Actors, access: Repository, kind: str
) -> None:
    """A debt, marked: this passes, and so fails here, the day the write takes the count along."""
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await plain_files(temp_db, world.leaf, 400)
    thing, username = new_id(), new_id()
    async with temp_db.write() as connection:
        if kind == "site":
            await connection.execute(
                "INSERT INTO sites (id, name, created_at) VALUES (?, 'Harborlight', 0)", (thing,)
            )
            await connection.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'tern', 0)",
                (username, thing),
            )
            await connection.execute(
                "INSERT INTO asset_usernames (username_id, asset_id) SELECT ?, id FROM assets",
                (username,),
            )
        else:
            await connection.execute(
                "INSERT INTO tags (id, name, created_at) VALUES (?, 'dusk', 0)", (thing,)
            )
            await connection.execute(
                "INSERT INTO asset_tags (tag_id, asset_id) SELECT ?, id FROM assets", (thing,)
            )
    await counts_caught_up(temp_db)

    async def listed() -> tuple[int, int]:
        page = await (
            access.list_sites(actors.guest, limit=50)
            if kind == "site"
            else access.list_tags(actors.guest, limit=50)
        )
        return len(page.items), page.total

    rows, total = await listed()
    assert rows == total > 0
    async with temp_db.write() as connection:
        if kind == "site":
            await connection.execute("DELETE FROM usernames WHERE id = ?", (username,))
            await connection.execute("DELETE FROM sites WHERE id = ?", (thing,))
        else:
            await connection.execute("DELETE FROM tags WHERE id = ?", (thing,))
    gone_rows, gone_total = await listed()
    assert gone_rows == rows - 1
    if gone_total == gone_rows + 1:
        raise OneTooMany
    assert gone_total == gone_rows


async def test_after_a_share_the_counts_catch_up_with_the_pages_and_never_run_ahead(
    library: Library, guest: str
) -> None:
    _lib, database, _root = library
    third = await _third(database)
    files, before = await _files(database, guest), await _read(database, guest)
    await _pressed(database, _GRANT, (new_id(), "root", third, guest, "share"))
    gained = await _files(database, guest) - files
    assert 250 <= gained < _BEFORE
    assert await _owed(database) == gained - visibility_settled.FIRST_COUNTED
    pressed = await _read(database, guest)
    await _pages_end(database)
    # Fewer than are shown, never more.
    settled = await _read(database, guest)
    assert settled.keys() >= pressed.keys() >= before.keys()
    for less, more in ((before, pressed), (pressed, settled)):
        for key, counted in less.items():
            assert all(one <= other for one, other in zip(counted, more[key], strict=True)), key
    await _exact(database, guest)
    await _ends_true(database)


async def test_after_a_share_is_taken_back_the_counts_are_right_with_the_press(
    library: Library, guest: str
) -> None:
    _lib, database, _root = library
    third = await _third(database)
    await _pressed(database, _GRANT, (new_id(), "root", third, guest, "share"))
    await _pages_end(database)
    files = await _files(database, guest)
    await database.execute(
        "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (guest, third)
    )
    lost = files - await _files(database, guest)
    assert 250 <= lost < _BEFORE
    assert await _owed(database) == lost
    await _exact(database, guest)
    await _pages_end(database)
    await _ends_true(database)
