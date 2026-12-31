# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a large share still owes the counts is added up on a reader and counted a batch a write:
after each, every count is that of the files counted so far."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility, visibility_refill, visibility_sums
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_owed_counts import (
    _GRANT,
    _ROOTS,
    Library,
    _ends_true,
    _exact,
    _owing,
    _pressed,
)
from sift.kernel.tests.test_visibility_sums import (
    _CHANGES,
    _change,
    _kept,
    _looked,
    _owed,
    _pages_end,
    _sums,
    library,
)
from sift.testing.library import hidden_row

__all__ = ["library"]

_NOT_COUNTED = (
    "DELETE FROM viewer_assets WHERE (user_id, asset_id) IN"
    " (SELECT user_id, asset_id FROM visibility_owed WHERE concealed IS NULL)"
)


class _PutBack(Exception):
    pass


async def _counted_so_far(database: Database) -> None:
    """Every count, wall total and folder's newest against the rows, less those still owed."""
    found: list[object] = []

    async def compared(connection: Connection) -> None:
        await connection.execute(_NOT_COUNTED)
        # The rows just let go are missing, and nothing else is wrong.
        differ = await visibility.differences(connection)
        found.extend(one for one in differ if one[0] != "missing")
        raise _PutBack

    with pytest.raises(_PutBack):
        async with database.write() as connection:
            await compared(connection)
    assert found == []


async def _shared(library: Library, guest: str, *, roots: int = 1) -> None:
    """The largest roots shared with a guest and their files filed, none of them counted."""
    _lib, database, _root = library
    await database.execute("DELETE FROM acl_grants WHERE subject_user_id = ?", (guest,))
    await _pages_end(database)
    for row in (await database.fetch_all(_ROOTS))[:roots]:
        await _pressed(database, _GRANT, (new_id(), "root", row["id"], guest, "share"))
    while await database.fetch_one("SELECT 1 FROM visibility_filing LIMIT 1"):
        await visibility_refill.next_page(database)
    assert await _owed(database) > 300


async def test_every_count_is_that_of_the_files_counted_so_far(library: Library) -> None:
    lib, database, _root = library
    await _shared(library, lib.guests[0])
    await _counted_so_far(database)
    batches, owed = 0, await _owed(database)
    while (batch := await visibility_sums.read_batch(database, 150)) is not None:
        assert batch.gained and batch.newest["newest"]
        assert await _kept(database, batch)
        left = await _owed(database)
        assert left < owed
        owed, batches = left, batches + 1
        await _counted_so_far(database)
    assert batches > 2 and owed == 0
    # Counted, and not kept apart to be counted later.
    assert await _sums(database) == 0
    await _ends_true(database)


async def test_the_pages_count_a_share_without_a_fold(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, _root = library
    await _shared(library, lib.guests[0])
    kept: list[bool] = []
    real = visibility_sums.write_batch

    async def written(
        connection: Connection, batch: visibility_sums.Batch, folded: set[str]
    ) -> bool:
        kept.append(await real(connection, batch, folded))
        return kept[-1]

    monkeypatch.setattr(visibility_sums, "write_batch", written)
    assert await visibility_refill.next_page(database)
    assert kept == [True] and await _owed(database) == 0
    await _pages_end(database)
    await _ends_true(database)


@pytest.mark.parametrize("change", list(_CHANGES))
async def test_a_file_changed_between_the_read_and_the_write_is_counted_once(
    library: Library, change: str
) -> None:
    lib, database, _root = library
    await _shared(library, lib.guests[0])
    batch = await _looked(database, 600)
    await _change(library, change, 20)
    owed = await _owed(database)
    assert not await _kept(database, batch)
    assert await _owed(database) == owed
    await _counted_so_far(database)

    batch = await _looked(database, 600)
    assert batch.gained
    await _change(library, change, 280)
    # Those stay owed, and none of them is counted as it was.
    assert not await _kept(database, batch)
    while (again := await visibility_sums.read_batch(database, 600)) is not None:
        assert await _kept(database, again)
    await _pages_end(database)
    await _ends_true(database)


async def test_a_file_imported_again_meanwhile_throws_the_batch_away(library: Library) -> None:
    """Its import time puts it first in its folder, which nothing owed says."""
    lib, database, _root = library
    await _shared(library, lib.guests[0])
    batch = await _looked(database, 600)
    file = batch.pairs[-1]["asset_id"]
    await database.execute(
        "UPDATE assets SET added_at = (SELECT MAX(added_at) + 1 FROM assets) WHERE id = ?", (file,)
    )
    assert not await _kept(database, batch)
    await _pages_end(database)
    await _ends_true(database)


@pytest.mark.parametrize("hidden", [False, True], ids=["taken back", "hidden"])
async def test_files_gained_then_lost_before_they_are_counted(
    library: Library, hidden: bool
) -> None:
    lib, database, root = library
    guest = lib.guests[0]
    await _shared(library, guest, roots=2)
    first = await _looked(database, 300)
    if hidden:
        await database.execute(*hidden_row("root", root, guest))
    else:
        await database.execute(
            "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (guest, root)
        )
    assert not await _kept(database, first)
    # Counted, a file taken back would read as still theirs.
    [read] = await database.fetch_all(
        "SELECT COUNT(*) AS n FROM viewer_entity_counts c WHERE c.user_id = ? AND c.permitted > 0"
        " AND c.kind = 'media' AND c.permitted > (SELECT COUNT(*) FROM viewer_assets v"
        " WHERE v.user_id = c.user_id)",
        (guest,),
    )
    assert read["n"] == 0
    while (batch := await visibility_sums.read_batch(database, 200)) is not None:
        assert await _kept(database, batch)
    await _pages_end(database)
    await _ends_true(database)


async def test_a_reader_owed_a_loss_and_a_gain_reads_exact_through_both(library: Library) -> None:
    """What was lost is added up first and still kept apart as the gain is counted."""
    lib, database, root = library
    guest = lib.guests[0]
    await _shared(library, guest)
    await _pages_end(database)
    second = (await database.fetch_all(_ROOTS))[1]["id"]
    await _pressed(database, _GRANT, (new_id(), "root", second, guest, "share"))
    while await database.fetch_one("SELECT 1 FROM visibility_filing LIMIT 1"):
        await visibility_refill.next_page(database)
    await database.execute(*hidden_row("root", root, guest))
    await database.execute("UPDATE visibility_owing SET theirs = 0")
    assert guest in await _owing(database)
    seen = set()
    while (batch := await visibility_sums.read_batch(database, 200)) is not None:
        assert await _kept(database, batch)
        seen.add((batch.gained, await _sums(database, guest) > 0))
    assert (True, True) in seen
    await _pages_end(database)
    await _exact(database, guest)
    await _ends_true(database)


async def test_files_one_reader_gains_and_another_loses_are_counted_for_both(
    library: Library,
) -> None:
    """One batch of both, whose sums take a thing's last file off one of them."""
    lib, database, root = library
    await _shared(library, lib.guests[0])
    await database.execute(*hidden_row("root", root, lib.admin))
    batch = await _looked(database, 5_000)
    changed = {(pair["user_id"], pair["dn"], pair["dc"]) for pair in batch.pairs}
    assert (lib.guests[0], 1, 0) in changed and (lib.admin, 0, 1) in changed
    assert batch.gained and await _kept(database, batch)
    await _exact(database, lib.admin)
    await _pages_end(database)
    await _ends_true(database)


async def test_a_file_one_reader_gains_and_another_has_taken_away_is_counted_for_both(
    library: Library,
) -> None:
    lib, database, root = library
    gains, loses = lib.guests[:2]
    await _shared(library, loses)
    await _pages_end(database)
    await _shared(library, gains)
    await database.execute(
        "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (loses, root)
    )
    batch = await _looked(database, 5_000)
    changed = {(pair["user_id"], pair["dn"]) for pair in batch.pairs}
    assert batch.gained and {(gains, 1), (loses, -1)} <= changed
    assert await _kept(database, batch)
    await _exact(database, loses)
    await _pages_end(database)
    await _ends_true(database)


async def test_nobody_whose_files_are_being_counted_from_the_first_is_added_up(
    library: Library,
) -> None:
    lib, database, _root = library
    guest = lib.guests[0]
    await _shared(library, guest)
    batch = await _looked(database, 300)
    assert batch.gained
    # The pairs stand as they were read, so nothing but the first count refuses them.
    await database.execute(
        "INSERT INTO visibility_refill (user_id, after) VALUES (?, '~')", (guest,)
    )
    assert not await _kept(database, batch)
    assert not await visibility_refill._adds_up(database, visibility_refill.Paced())
    await database.execute("DELETE FROM visibility_refill")
    assert await _kept(database, batch)
    await _pages_end(database)
    await _ends_true(database)
