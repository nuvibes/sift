# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader owed many files is counted from the files still theirs, one owed few from what is owed:
the same numbers at every page of a large take, and a read the size of the take costs neither."""

from __future__ import annotations

import pytest
import structlog

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Role,
    Viewer,
    Where,
    visibility,
    visibility_by_media,
    visibility_due,
    visibility_owing,
    visibility_refill,
)
from sift.kernel.access.repository.read_file_counts import _ENTITY_COUNT, _VIEWER_STATS
from sift.kernel.db import Database
from sift.kernel.tests.test_visibility_moved_recorded import Library, library
from sift.kernel.tests.test_visibility_owed_counts import _places_agree
from sift.kernel.tests.test_visibility_withdrawing import (
    Moving,
    _after_each_write,
    _guests,
    _press,
    _rows,
    _whole,
    moving,
    small_pages,
)
from sift.testing import counts_read
from sift.testing.steps import Counted

__all__ = ["library", "moving", "small_pages"]

#: Every owing reader read one way, whichever its press chose: the views, the folders' names and
#: the cards all read it from the reader's row.
_READ = "UPDATE visibility_owing SET theirs = ?"


@pytest.mark.parametrize("way", [1, 0], ids=["from their files", "from what is owed"])
async def test_every_count_is_exact_after_every_page_of_a_large_take(
    library: Library, moving: Moving, monkeypatch: pytest.MonkeyPatch, way: int
) -> None:
    lib, database = library
    (other,) = await _guests(database, "site", moving.site, 1)
    guest, admin = moving.guests[0], Viewer(id=lib.admin, role=Role.ADMIN)
    owed = 0

    async def look() -> None:
        nonlocal owed
        with monkeypatch.context() as unwatched:
            unwatched.setattr(Database, "write", written)
            await database.execute(_READ, (way,))
            owed += await database.fetch_one("SELECT 1 FROM visibility_owing") is not None
            # A move recorded is counted for whoever kept its files by the pages behind it.
            moved = await database.fetch_one("SELECT 1 FROM visibility_move")
            for one in (guest,) if moved else (guest, admin, other):
                assert await counts_read.apart(database, one.id, every_way=True) == {}
                await _places_agree(database, one.id)
            site = AssetFilter(where=AllOf((Where("sites", (moving.site,)),)))
            theirs = await _rows(database, guest) & moving.files
            wall = await moving.access.visible_assets(guest, limit=5, asset_filter=site)
            assert wall.total == len(theirs)

    written = Database.write
    with monkeypatch.context() as patched:
        _after_each_write(database, patched, look)
        await _press(moving, None)
    assert owed > 3
    assert not await _rows(database, guest) & moving.files
    while await visibility_refill.next_page(database):
        assert await counts_read.apart(database, guest.id) == {}
    await _whole(moving)


async def test_a_count_is_not_priced_by_how_many_files_a_take_left_owed(
    library: Library, moving: Moving
) -> None:
    _lib, database = library
    await _press(moving, None)
    guest, dearest = moving.guests[0], []
    for way in (1, 0):
        await database.execute(_READ, (way,))
        counted = Counted(database.path)
        row = await counted.fetch_one(_ENTITY_COUNT, (guest.id, "site", moving.site))
        stats = await counted.fetch_one(_VIEWER_STATS, (guest.id,))
        assert row is None and stats["permitted"] == 0
        dearest.append(max(counted.each))
        counted.connection.close()
    # Nothing is theirs any more, and 400 files are owed to each of five.
    assert dearest[0] * 20 < dearest[1], dearest


async def test_a_library_from_before_takes_the_new_views_and_moves_no_row(
    library: Library, moving: Moving
) -> None:
    """The steps from visibility 42, on a library that still owes a take: its owing readers have
    no way of reading kept beside them, and are read from what is owed as they were. The counts by
    measure alone are dropped, and come out true once what is owed is folded and they are filled."""
    _lib, database = library
    await _press(moving, None)
    measures = ", ".join(f"'{kind}'" for kind in visibility_by_media.BY_MEASURE_KINDS)
    kept = (
        f"SELECT * FROM viewer_entity_counts WHERE kind NOT IN ({measures})"  # noqa: S608
        " ORDER BY user_id, kind, object_id"
    )
    # nosemgrep: sift-no-string-built-sql
    before = [tuple(row) for row in await database.fetch_all(kept)]
    async with database.write() as connection:
        # Every view of what is owed reads the column, and the step that names a User writes it.
        await visibility_due.write_views(connection, ())
        await visibility._drop_triggers(connection)
        await connection.execute("DROP VIEW visibility_step_owing")
        await connection.execute("ALTER TABLE visibility_owing DROP COLUMN theirs")
        await connection.execute("CREATE VIEW visibility_due_library AS SELECT 1 AS user_id")
        with structlog.testing.capture_logs() as said:
            await visibility.initialize(connection, 42)
    assert [line["event"] for line in said] == [
        "visibility.owed_read_from_their_files",
        "visibility.hides_unstaged",
        "visibility.sizes_in_thousands",
        "visibility.total_kept_whole",
    ]
    # nosemgrep: sift-no-string-built-sql
    assert [tuple(row) for row in await database.fetch_all(kept)] == before
    read = await database.fetch_all("SELECT theirs FROM visibility_owing")
    assert read and {row["theirs"] for row in read} == {0}
    assert await counts_read.apart(database, moving.guests[0].id, every_way=True) == {}
    while await visibility_refill.next_page(database):
        pass
    await visibility_by_media.fill_in_background(database)
    async with database.write() as connection:
        assert await visibility.differences(connection) == []


async def test_a_later_smaller_loss_leaves_a_reader_read_from_their_files(
    library: Library, moving: Moving
) -> None:
    """Fewer still are left: read from their files once, a reader is until all is folded."""
    _lib, database = library
    await _press(moving, None)
    guest = moving.guests[0].id
    for was in (1, 0):
        await database.execute(_READ, (was,))
        async with database.write() as connection:
            for statement in visibility_owing.lost("= :user", "SELECT NULL", "1", taking="0"):
                await connection.execute(statement, {"user": guest})
        read = await database.fetch_one(
            "SELECT theirs FROM visibility_owing WHERE user_id = ?", (guest,)
        )
        assert read is not None and read["theirs"] == was


_HELD = "SELECT user_id, permitted FROM viewer_stats"
_OF_THE_SITE = (
    "SELECT user_id, permitted FROM viewer_entity_counts WHERE kind = 'site' AND object_id = ?"
)


async def test_a_take_reads_a_user_from_their_files_where_it_leaves_no_more_than_it_owes(
    library: Library, moving: Moving
) -> None:
    """A file taken is one fewer left and one more owed: from half of what they held."""
    _lib, database = library
    # One of them is said to hold far more than the Site, as a guest of a wide share does.
    await database.execute(
        "UPDATE viewer_stats SET permitted = permitted * 3 WHERE user_id = ?",
        (moving.guests[1].id,),
    )
    held = {str(row[0]): int(row[1]) for row in await database.fetch_all(_HELD)}
    rows = await database.fetch_all(_OF_THE_SITE, (moving.site,))
    taken = {str(row[0]): int(row[1]) for row in rows}
    await _press(moving, None)
    read = {
        str(row[0]): int(row[1])
        for row in await database.fetch_all("SELECT user_id, theirs FROM visibility_owing")
    }
    assert set(read) == {one.id for one in moving.guests}
    assert read == {user: int(2 * taken[user] >= held[user]) for user in read}
    assert set(read.values()) == {0, 1}
