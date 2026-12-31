# SPDX-License-Identifier: AGPL-3.0-or-later
"""A reader's library total after a large change is one row: true from the write that takes their
files, and never ahead of the counts by thing for a reader who gained some."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

import pytest

from sift.kernel.access import (
    visibility,
    visibility_hiding,
    visibility_moving,
    visibility_refill,
)
from sift.kernel.access.kept_counts import BYTES, FILES, CountsOf, kept_counts
from sift.kernel.access.repository.read_file_counts import _VIEWER_STATS
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.kernel.tests.test_visibility_owed_counts import (
    _GRANT,
    _ROOTS,
    Library,
    _ends_true,
    _pressed,
)
from sift.kernel.tests.test_visibility_sums import (
    _hidden,
    _kept,
    _looked,
    _owed,
    _pages_end,
    _shared,
    library,
)
from sift.testing import counts_read
from sift.testing.library import hidden_row
from sift.testing.steps import Counted

__all__ = ["library"]

Total = tuple[int, ...]

_READ = splice(
    "SELECT permitted, concealed, permitted_bytes, concealed_bytes FROM {{KEPT}}"
    " WHERE user_id = :user",
    KEPT=kept_counts(CountsOf.LIBRARY, *FILES, *BYTES, reader=":user"),
)
# The total worked out from each file: as it is now for a reader owed a loss, and for anybody else
# as their counts by thing hold it, less what was added up and has not reached them.
_FROM_FILES = (
    "SELECT COALESCE(SUM(f.answer IS NOT NULL), 0) - COALESCE(MAX(s.permitted), 0),"
    " COALESCE(SUM(f.answer), 0) - COALESCE(MAX(s.concealed), 0),"
    " COALESCE(SUM((f.answer IS NOT NULL) * f.size), 0) - COALESCE(MAX(s.permitted_bytes), 0),"
    " COALESCE(SUM(f.answer * f.size), 0) - COALESCE(MAX(s.concealed_bytes), 0) FROM ("
    "SELECT CASE WHEN g.user_id IS NULL AND o.asset_id IS NOT NULL THEN o.concealed"
    " ELSE v.concealed END AS answer,"
    " CASE WHEN g.user_id IS NULL AND o.asset_id IS NOT NULL"
    " THEN COALESCE(b.bytes, a.size_bytes) ELSE a.size_bytes END AS size"
    " FROM assets a LEFT JOIN visibility_owing g ON g.user_id = :user"
    " LEFT JOIN viewer_assets v ON v.asset_id = a.id AND v.user_id = :user"
    " LEFT JOIN visibility_owed o ON o.asset_id = a.id AND o.user_id = :user AND o.owed = 1"
    " LEFT JOIN visibility_members b ON b.asset_id = a.id AND b.side = 0 AND b.kind = ''"
    ") f LEFT JOIN visibility_summed_library s ON s.user_id = :user"
)
_TAGGED = splice(
    "SELECT permitted FROM {{KEPT}} WHERE user_id = :user AND kind = 'has_tags'",
    KEPT=kept_counts(CountsOf.THING, "permitted", reader=":user", kind="'has_tags'"),
)
_WITHOUT_A_TAG = (
    "SELECT COUNT(*) FROM viewer_assets v WHERE v.user_id = :user"
    " AND NOT EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = v.asset_id)"
)


async def _row(database: Database, sql: str, user: str) -> Total:
    row = await database.fetch_one(sql, {"user": user})
    return (0,) if row is None else tuple(row)


async def _as_before(database: Database, *users: str) -> None:
    for user in users:
        total = await _row(database, _READ, user)
        assert total == await _row(database, _FROM_FILES, user)
        # The panel's None is the total less the files with one: never more than there are.
        [tagged], [none] = [await _row(database, sql, user) for sql in (_TAGGED, _WITHOUT_A_TAG)]
        assert total[0] - tagged <= none


Press = Callable[[Library, str], Awaitable[None]]


async def _hide(library: Library, user: str) -> None:
    _lib, database, root = library
    await database.execute(*hidden_row("root", root, user))


async def _show(library: Library, user: str) -> None:
    """Shown again with the hide still owed, and then once more with nothing owed."""
    _lib, database, root = library
    await _hide(library, user)
    await visibility_refill.next_page(database)
    await database.execute(*hidden_row("root", root, user, hidden=False))
    await _as_before(database, user)
    await _hide(library, user)
    await _pages_end(database)
    await database.execute(*hidden_row("root", root, user, hidden=False))


async def _restrict(library: Library, user: str) -> None:
    _lib, database, root = library
    await _pressed(database, _GRANT, (new_id(), "root", root, user, "restrict"))


_GIVEN = "SELECT object_id FROM acl_grants WHERE subject_user_id = ? AND object_type = 'root'"


async def _gain(library: Library, user: str) -> None:
    _lib, database, _root = library
    given = {row[0] for row in await database.fetch_all(_GIVEN, (user,))}
    root = next(row[0] for row in await database.fetch_all(_ROOTS) if row[0] not in given)
    await _pressed(database, _GRANT, (new_id(), "root", root, user, "share"))


async def _take_back(library: Library, user: str) -> None:
    _lib, database, root = library
    await _pressed(
        database, "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (user, root)
    )


@pytest.mark.parametrize(
    ("press", "admin"),
    [
        (_hide, True),
        (_hide, False),
        (_show, True),
        (_show, False),
        (_restrict, False),
        (_gain, False),
        (_take_back, False),
    ],
)
async def test_the_total_reads_the_same_after_every_page(
    library: Library, press: Press, admin: bool
) -> None:
    lib, database, _root = library
    guest = lib.guests[0]
    await _shared(library, guest, 2)
    before = await _row(database, _READ, guest)
    user = lib.admin if admin else guest
    await press(library, user)
    await _as_before(database, lib.admin, guest)
    assert await _owed(database) > 0
    while await visibility_refill.next_page(database):
        await _as_before(database, lib.admin, guest)
    assert (await _row(database, _READ, guest) == before) == (admin or press is _show)
    await _ends_true(database)


async def test_a_gain_and_a_loss_of_the_same_files_are_each_counted_once(library: Library) -> None:
    """A share gained and still owed, a hide of part of it, files grown and then deleted: the total
    catches up as its reader is first owed a loss, and stays true."""
    lib, database, _root = library
    guest = lib.guests[0]
    await _gain(library, guest)
    await _gain(library, guest)
    assert await visibility_refill.next_page(database)
    lagging = await _row(database, _READ, guest)
    await _hide(library, guest)
    assert await _row(database, _READ, guest) != lagging
    await _as_before(database, guest)
    for change in (
        "UPDATE assets SET size_bytes = size_bytes + 1000 WHERE id IN"
        " (SELECT asset_id FROM visibility_owed ORDER BY asset_id LIMIT 300)",
        "UPDATE assets SET size_bytes = size_bytes + 10 WHERE id IN"
        " (SELECT asset_id FROM visibility_owed ORDER BY asset_id LIMIT 300)",
        "DELETE FROM assets WHERE id IN"
        " (SELECT asset_id FROM visibility_owed ORDER BY asset_id LIMIT 20)",
    ):
        await database.execute(change)
        await _as_before(database, lib.admin, guest)
    while await visibility_refill.next_page(database):
        await _as_before(database, lib.admin, guest)
    await _ends_true(database)


async def test_the_total_costs_the_same_however_much_is_owed(library: Library) -> None:
    lib, database, _root = library

    def steps() -> int:
        counted = Counted(database.path)
        try:
            counted.connection.execute(_VIEWER_STATS.sql, (lib.admin,)).fetchall()
            return counted.steps
        finally:
            counted.connection.close()

    quiet = steps()
    await _hidden(library)
    assert await _owed(database) > 1_000
    assert steps() < quiet + 500


async def test_a_library_that_owes_when_it_takes_the_step_reads_as_it_did(library: Library) -> None:
    """Version 52 kept the total as the counts by thing: owed, and added up apart. One guest gained
    files that are still owed, one is refilled as they are read from the files still theirs."""
    lib, database, _root = library
    gains, refilled = lib.guests[:2]
    await _shared(library, refilled, 2)
    await _hidden(library)
    await _gain(library, gains)
    assert await _kept(database, await _looked(database, 300))
    lagging = await _row(database, _READ, gains)
    [half] = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? ORDER BY asset_id LIMIT 1 OFFSET 700",
        (refilled,),
    )
    async with database.write() as connection:
        for wrong in (
            "INSERT OR REPLACE INTO viewer_stats VALUES (?, 7, 3, 70, 30)",
            "INSERT OR REPLACE INTO visibility_summed_library VALUES (?, 7, 3, 70, 30)",
        ):
            await connection.execute(wrong, (lib.admin,))
        await connection.execute("DELETE FROM visibility_owing WHERE user_id = ?", (refilled,))
        await connection.execute(
            "INSERT INTO visibility_owing (user_id, theirs) VALUES (?, 1)", (refilled,)
        )
        await connection.execute(
            "INSERT INTO visibility_refill (user_id, after) VALUES (?, ?)", (refilled, half[0])
        )
    owed = await _owed(database)
    for _again in range(2):
        async with database.write() as connection:
            await visibility.initialize(connection, 52)
        assert await _owed(database) == owed
        assert await _row(database, _READ, gains) == lagging
        assert await counts_read.apart(database, lib.admin) == {}
        # As every count of theirs reads: from all of their files.
        assert await counts_read.apart(database, refilled) == {}
    [held] = await database.fetch_all(
        "SELECT permitted FROM viewer_stats WHERE user_id = ?", (refilled,)
    )
    assert held["permitted"] == 701
    # Their counts were not dropped for this refill, so it starts again as a press starts one.
    await database.execute(visibility_refill.call("?"), (refilled,))
    await _pages_end(database)
    await _ends_true(database)


async def test_a_file_hidden_by_one_and_taken_from_another_in_one_write(library: Library) -> None:
    """The write folds the few files hidden for one User whole, with what it owes the other."""
    lib, database, _root = library
    guest = lib.guests[0]
    await _shared(library, guest, 2)
    those = await database.fetch_all(
        "SELECT v.asset_id FROM viewer_assets v JOIN viewer_assets g ON g.asset_id = v.asset_id"
        " AND g.user_id = ? AND g.concealed = 0 WHERE v.user_id = ? AND v.concealed = 0 LIMIT 500",
        (guest, lib.admin),
    )
    files = [str(row[0]) for row in those]
    async with database.write() as connection:
        for one in files[:3]:
            await connection.execute(*hidden_row("asset", one, guest))
        for statement in visibility_hiding._HOLD_PAGE:
            await connection.execute(
                statement, {"user": lib.admin, "files": json.dumps(files), "whole": len(files)}
            )
    assert await _owed(database) == len(files) - 3
    await _as_before(database, lib.admin, guest)
    while await visibility_refill.next_page(database):
        await _as_before(database, lib.admin, guest)


async def test_showing_a_thing_of_many_files_reads_none_of_them(library: Library) -> None:
    """Its files are decided after the press: a list of them made there is made for nothing."""
    lib, database, root = library
    [folder] = await database.fetch_all(
        "SELECT folder_id AS id, COUNT(*) AS files FROM asset_locations WHERE root_id = ?"
        " GROUP BY 1 ORDER BY 2 DESC LIMIT 1",
        (root,),
    )
    steps = 0

    def one() -> int:
        nonlocal steps
        steps += 1
        return 0

    with pytest.raises(RuntimeError, match="measured"):
        async with database.write() as connection:
            await connection.execute(*hidden_row("folder", folder["id"], lib.admin))
            # Counted as many, which its show is then decided after the press for.
            await connection.execute(
                "UPDATE viewer_entity_counts SET permitted = 5000 WHERE kind = 'folder'"
                " AND user_id = ? AND object_id = ?",
                (lib.admin, folder["id"]),
            )
            await connection.set_progress_handler(one, 1)
            await connection.execute(*hidden_row("folder", folder["id"], lib.admin, hidden=False))
            await connection.set_progress_handler(lambda: 0, 0)
            raise RuntimeError("measured")
    assert 0 < steps < 3 * folder["files"]


async def test_files_owed_and_waiting_on_a_move_are_read_without_moving_the_total(
    library: Library,
) -> None:
    lib, database, root = library
    [name] = await database.fetch_all("SELECT id, site_id FROM usernames ORDER BY id LIMIT 1")
    # A move waits where it reaches more pairs than a write counts.
    await database.execute(
        "INSERT OR IGNORE INTO asset_usernames (username_id, asset_id)"
        " SELECT ?, asset_id FROM asset_locations WHERE root_id = ? LIMIT 1000",
        (name["id"], root),
    )
    await _pages_end(database)
    await _hidden(library)
    await database.execute(
        "UPDATE usernames SET site_id = (SELECT MIN(id) FROM sites WHERE id IS NOT ?) WHERE id = ?",
        (name["site_id"], name["id"]),
    )
    waiting = "SELECT COUNT(*) AS n FROM visibility_move_files"
    assert (await database.fetch_all(waiting))[0]["n"] > 0
    async with database.write() as connection:
        assert await visibility_moving.read_page(connection, 10_000)
    assert (await database.fetch_all(waiting))[0]["n"] == 0
    await _as_before(database, lib.admin)
    await _pages_end(database)
    await _ends_true(database)


@pytest.mark.parametrize("summed", [False, True], ids=["owed", "added up"])
async def test_a_page_that_takes_from_a_reader_catches_up_what_they_were_shown(
    library: Library, summed: bool
) -> None:
    """Shown files again, their total waits with the counts; the first page of a loss takes in
    all of them, those added up by thing among them, and then what it takes."""
    lib, database, root = library
    await _hide(library, lib.admin)
    await _pages_end(database)
    await database.execute(*hidden_row("root", root, lib.admin, hidden=False))
    if summed:
        assert await _kept(database, await _looked(database, 300))
    lagging = await _row(database, _READ, lib.admin)
    shown = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND concealed = 0 LIMIT 40",
        (lib.admin,),
    )
    files = [str(row[0]) for row in shown]
    async with database.write() as connection:
        for statement in visibility_hiding._HOLD_PAGE:
            await connection.execute(
                statement, {"user": lib.admin, "files": json.dumps(files), "whole": len(files)}
            )
    assert (await _row(database, _READ, lib.admin))[1] < lagging[1]
    await _as_before(database, lib.admin)
    while await visibility_refill.next_page(database):
        await _as_before(database, lib.admin)
