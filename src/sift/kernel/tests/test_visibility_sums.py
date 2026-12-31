# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a large loss owes is added up by thing on a reader, and every count reads the same from the
write that took the files to the last sum moved into the counts."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
    visibility,
    visibility_owing,
    visibility_refill,
    visibility_settled,
    visibility_sums,
)
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_visibility_owed_counts import (
    _GRANT,
    _ROOTS,
    Library,
    _ends_true,
    _exact,
    _opened,
    _owing,
    _pressed,
)
from sift.testing import counts_read
from sift.testing.built_library import Built
from sift.testing.library import hidden_row

FILES = 4_000


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A library whose largest root is owed past its press, the pages driven here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    # Small, so every read of every count is checked many times over; the triggers, which hold the
    # number too, are built first and so keep their own.
    visibility.triggers()
    monkeypatch.setattr(visibility_settled, "OWED_FROM", 200)
    monkeypatch.setattr(visibility_settled, "LEFT_FROM", 200)
    # What these add up is the whole of a write, the first of it too.
    monkeypatch.setattr(visibility_settled, "FIRST_COUNTED", 0)
    monkeypatch.setattr(visibility_sums, "SUMMED_FROM", 50)
    lib = await built_library(FILES, 7, tmp_path / "library.sqlite3")
    database = await _opened(lib.path)
    try:
        yield lib, database, str((await database.fetch_all(_ROOTS))[0]["id"])
    finally:
        await database.close()


async def _pages_end(database: Database) -> None:
    """Every page still owed, run; a page that takes nothing would run for ever."""
    for _ in range(500):
        if not await visibility_refill.next_page(database):
            return
    pytest.fail("the pages do not end")


async def _hidden(library: Library) -> None:
    """The largest root hidden, its reader read from what is owed."""
    lib, database, root = library
    await database.execute(*hidden_row("root", root, lib.admin))
    await database.execute("UPDATE visibility_owing SET theirs = 0")
    assert await _owing(database) == {lib.admin}


async def _owed(database: Database) -> int:
    [row] = await database.fetch_all("SELECT COUNT(*) AS n FROM visibility_owed WHERE owed = 1")
    return int(row["n"])


async def _sums(database: Database, user: str | None = None) -> int:
    rows = await database.fetch_all(
        "SELECT (SELECT COUNT(*) FROM visibility_summed_things WHERE user_id = :user OR :user IS"
        " NULL) + (SELECT COUNT(*) FROM visibility_summed_pairs WHERE user_id = :user OR :user IS"
        " NULL) + (SELECT COUNT(*) FROM visibility_summed_library WHERE user_id = :user OR :user"
        " IS NULL) AS n",
        {"user": user},
    )
    return int(rows[0]["n"])


async def _looked(database: Database, files: int) -> visibility_sums.Batch:
    batch = await visibility_sums.read_batch(database, files)
    assert batch is not None
    return batch


async def _kept(
    database: Database, batch: visibility_sums.Batch, folded: set[str] | None = None
) -> bool:
    async with database.write() as connection:
        return await visibility_sums.write_batch(connection, batch, folded or set())


async def _summed(database: Database, files: int = FILES) -> None:
    """Every file that can be added up is."""
    while (batch := await visibility_sums.read_batch(database, files)) is not None:
        assert await _kept(database, batch)


async def _moved(database: Database, limit: int) -> bool:
    async with database.write() as connection:
        return bool(await visibility_sums.move_page(connection, limit))


async def _to_the_end(database: Database, *users: str) -> int:
    pages = 0
    while await visibility_refill.next_page(database):
        pages += 1
        if pages % 5 == 0:
            await _exact(database, *users)
        assert pages < 200
    await _ends_true(database)
    assert await _sums(database) == 0
    return pages


async def test_every_count_reads_the_same_at_each_step(library: Library) -> None:
    """Nothing added up, some batches, all of them, the sums part moved, and all moved."""
    lib, database, _root = library
    await _hidden(library)
    await _exact(database, lib.admin, every_way=True)
    owed = await _owed(database)
    assert await _kept(database, await _looked(database, owed // 3))
    assert 0 < await _owed(database) < owed and await _sums(database) > 100
    await _exact(database, lib.admin, every_way=True)
    await _summed(database)
    assert await _owed(database) == 0
    await _exact(database, lib.admin, every_way=True)
    # A reader stays named while any sum is left: read from the counts alone, they are too high.
    left = await _sums(database)
    moves = 0
    while await _moved(database, 300):
        moves += 1
        assert await _sums(database) < left
        left = await _sums(database)
        assert (await _owing(database) == set()) == (left == 0)
        if moves % 3 == 0 or left == 0:
            await _exact(database, lib.admin, every_way=left == 0)
    assert moves > 3
    await _pages_end(database)
    await _ends_true(database)


async def test_a_fold_of_the_last_file_leaves_a_reader_named_while_a_sum_is_left(
    library: Library,
) -> None:
    """Let go with sums left, their hidden files would be counted among the shown."""
    lib, database, _root = library
    await _hidden(library)
    await _summed(database)
    [one] = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE concealed = 0 LIMIT 1"
    )
    # A write of its own with its fold, which lets go of every reader with nothing owed.
    await database.execute("DELETE FROM assets WHERE id = ?", (one["asset_id"],))
    assert await _owed(database) == 0 and await _owing(database) == {lib.admin}
    await _exact(database, lib.admin)
    [kept] = await database.fetch_all(
        "SELECT SUM(concealed) AS concealed FROM viewer_entity_counts"
        " WHERE user_id = ? AND kind = 'media'",
        (lib.admin,),
    )
    [true] = await database.fetch_all(
        "SELECT SUM(concealed) AS n FROM viewer_assets WHERE user_id = ?", (lib.admin,)
    )
    assert kept["concealed"] < true["n"], "read without the sums, hidden files count as shown"
    await _to_the_end(database, lib.admin)


#: What another write does to files between a batch's read and its write.
_CHANGES = {
    "tagged": "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) SELECT id, :tag FROM assets"
    " WHERE id IN (SELECT id FROM these)",
    "resized": "UPDATE assets SET size_bytes = size_bytes + 1000 WHERE id IN (SELECT id FROM these)",
    "a person taken off": "DELETE FROM asset_people WHERE asset_id IN (SELECT id FROM these)",
    "a person added": "INSERT OR IGNORE INTO asset_people (asset_id, person_id)"
    " SELECT id, :person FROM assets WHERE id IN (SELECT id FROM these)",
    "moved to another folder": "UPDATE OR IGNORE asset_locations SET root_id = :root,"
    " folder_id = :folder WHERE asset_id IN (SELECT id FROM these)",
    "deleted": "DELETE FROM assets WHERE id IN (SELECT id FROM these)",
}


async def _change(library: Library, change: str, files: int) -> None:
    lib, database, root = library
    [folder] = await database.fetch_all(
        "SELECT id, root_id FROM folders WHERE root_id <> ? ORDER BY id LIMIT 1", (root,)
    )
    bound = {
        "tag": lib.tag,
        "person": lib.person,
        "folder": folder["id"],
        "root": folder["root_id"],
    }
    async with database.write() as connection:
        await connection.execute(
            "CREATE TEMP TABLE these AS SELECT DISTINCT asset_id AS id FROM visibility_owed"
            " WHERE owed = 1 ORDER BY asset_id LIMIT ?",
            (files,),
        )
        # nosemgrep: sift-no-string-built-sql (module text with its values bound)
        await connection.execute(
            _CHANGES[change],
            {name: one for name, one in bound.items() if f":{name}" in _CHANGES[change]},
        )
        await connection.execute("DROP TABLE these")


@pytest.mark.parametrize("change", list(_CHANGES))
async def test_a_file_changed_between_the_read_and_the_write_is_counted_once(
    library: Library, change: str
) -> None:
    """A few files, which their write folds: the batch is thrown away. Many, which stay owed: it
    is kept, and those files go on owed from what the sums hold."""
    lib, database, _root = library
    await _hidden(library)
    batch = await _looked(database, 600)
    await _change(library, change, 20)
    assert not await _kept(database, batch)
    assert await _sums(database) == 0
    await _exact(database, lib.admin)

    batch = await _looked(database, 600)
    await _change(library, change, 400)
    # A thing newly given is read once its files are folded, as after any large write.
    before = await counts_read.apart(database, lib.admin)
    kept = await _kept(database, batch)
    assert await counts_read.apart(database, lib.admin) == before
    if change in {"tagged", "resized", "a person added"}:
        assert kept and await _owed(database) > 0 and await _sums(database) > 0
    await _summed(database)
    assert await counts_read.apart(database, lib.admin) == before
    await _pages_end(database)
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_a_file_still_owed_with_another_answer_is_owed_from_the_sums(
    library: Library,
) -> None:
    """Shown again in between, all of them: no row leaves, and each is measured from the sums."""
    lib, database, root = library
    await _hidden(library)
    batch = await _looked(database, 600)
    owed = await _owed(database)
    await database.execute(*hidden_row("root", root, lib.admin, hidden=False))
    still = await _owed(database)
    kept = await _kept(database, batch)
    await _exact(database, lib.admin)
    assert kept and still == owed == await _owed(database) and await _sums(database) > 0
    await _to_the_end(database, lib.admin)


async def test_a_file_folded_and_owed_again_meanwhile_throws_the_batch_away(
    library: Library,
) -> None:
    """Its row looks as it did, and its members are others: only its fold tells the two apart."""
    lib, database, _root = library
    await _hidden(library)
    with visibility_sums.reading() as folded:
        batch = await _looked(database, 100)
        pair = batch.pairs[0]
        file, user = str(pair["asset_id"]), str(pair["user_id"])
        assert (pair["was"], pair["now"]) == (0, 1) and batch.pairs[1]["asset_id"] != file
        before = await database.fetch_all(
            "SELECT * FROM visibility_owed WHERE asset_id = ? AND user_id = ?", (file, user)
        )
        await database.execute("DELETE FROM asset_people WHERE asset_id = ?", (file,))
        await database.execute(
            "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (file, lib.tag)
        )
        assert file in folded
        # As a large show and a large hide of it leave it.
        async with database.write() as connection:
            await _owe_again(connection, file, user)
        assert (
            await database.fetch_all(
                "SELECT * FROM visibility_owed WHERE asset_id = ? AND user_id = ?", (file, user)
            )
            == before
        )
        await _exact(database, lib.admin)
        assert not await _kept(database, batch, folded)
    await _exact(database, lib.admin)
    await _to_the_end(database, lib.admin)


async def _owe_again(connection: Connection, file: str, user: str) -> None:
    """The file shown, its counts folded, then hidden and owed."""
    pair = (file, user)
    for concealed, was, owed in ((0, 1, 0), (1, 0, 1)):
        await connection.execute(
            "UPDATE viewer_assets SET concealed = ? WHERE asset_id = ? AND user_id = ?",
            (concealed, *pair),
        )
        await connection.execute(
            "INSERT INTO visibility_owed (asset_id, user_id, concealed, owed) VALUES (?, ?, ?, ?)",
            (*pair, was, 0),
        )
        if owed:
            await connection.execute(visibility_owing.TAKES_IN_TOUCHED)
            await connection.execute("UPDATE visibility_owed SET owed = 1 WHERE owed = 0")
        else:
            await connection.execute(visibility_settled.RUN_FOLD)


async def test_a_row_of_counts_that_reaches_nought_takes_its_sum_with_it(library: Library) -> None:
    """A tag of one hidden file, added up, then the file loses it and another file gains it: with
    the sum kept, the new row reads one hidden file that is not there."""
    lib, database, root = library
    tag, person = new_id(), lib.person
    inside = await database.fetch_all(
        "SELECT DISTINCT asset_id FROM asset_locations WHERE root_id = ? LIMIT 1", (root,)
    )
    [outside] = await database.fetch_all(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? AND concealed = 0 AND asset_id NOT IN"
        " (SELECT asset_id FROM asset_locations WHERE root_id = ?) LIMIT 1",
        (lib.admin, root),
    )
    file, other = str(inside[0]["asset_id"]), str(outside["asset_id"])
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'beach', 'beach', 0)",
            (tag,),
        )
        for one in (file, other):
            await connection.execute(
                "INSERT OR IGNORE INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (one, person),
            )
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (file, tag)
        )
    await _hidden(library)
    await _summed(database)
    held = "SELECT concealed FROM visibility_summed_things WHERE user_id = ? AND object_id = ?"
    paired = "SELECT 1 FROM visibility_summed_pairs WHERE user_id = ? AND ? IN (id_a, id_b)"
    assert [row[0] for row in await database.fetch_all(held, (lib.admin, tag))] == [1]
    assert await database.fetch_all(paired, (lib.admin, tag)) != []

    await database.execute("DELETE FROM asset_tags WHERE tag_id = ?", (tag,))
    await database.execute("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (other, tag))
    assert await counts_read.apart(database, lib.admin) == {}
    assert await database.fetch_all(held, (lib.admin, tag)) == []
    assert await database.fetch_all(paired, (lib.admin, tag)) == []
    await _to_the_end(database, lib.admin)


async def _shared(library: Library, guest: str, roots: int) -> list[str]:
    """The first roots shared with a guest, every page run."""
    _lib, database, _root = library
    of = [str(row["id"]) for row in (await database.fetch_all(_ROOTS))[:roots]]
    for root in of:
        await _pressed(database, _GRANT, (new_id(), "root", root, guest, "share"))
    await _pages_end(database)
    return of


@pytest.mark.parametrize("theirs", [0, 1], ids=["owed", "theirs"])
async def test_a_guest_who_loses_files_reads_exact_whichever_way_they_are_read(
    library: Library, theirs: int
) -> None:
    """Read from the files still theirs, a reader has nothing taken off: no sum is added there."""
    lib, database, _root = library
    guest = lib.guests[0]
    of = await _shared(library, guest, 2)
    await database.execute(
        "DELETE FROM acl_grants WHERE subject_user_id = ? AND object_id = ?", (guest, of[0])
    )
    assert guest in await _owing(database)
    await database.execute("UPDATE visibility_owing SET theirs = ?", (theirs,))
    await _exact(database, guest, every_way=True)
    assert await _kept(database, await _looked(database, 300))
    assert await _sums(database, guest) > 0
    await _exact(database, guest, every_way=True)
    await _summed(database)
    await _exact(database, guest)
    assert await _moved(database, 200)
    await _exact(database, guest)
    await _to_the_end(database, guest)


async def test_several_users_owed_together_each_read_their_own(library: Library) -> None:
    lib, database, root = library
    guest = lib.guests[0]
    await _shared(library, guest, 2)
    await _hidden(library)
    await database.execute(*hidden_row("root", root, guest))
    await database.execute("UPDATE visibility_owing SET theirs = 0")
    assert await _owing(database) == {lib.admin, guest}
    assert await _kept(database, await _looked(database, 400))
    assert await _sums(database, guest) > 0 and await _sums(database, lib.admin) > 0
    await _exact(database, lib.admin, guest)
    await _summed(database)
    await _moved(database, 200)
    await _exact(database, lib.admin, guest)
    # A User deleted while owed takes their sums, and nobody else's.
    await database.execute("DELETE FROM users WHERE id = ?", (guest,))
    assert await _sums(database, guest) == 0 and await _sums(database, lib.admin) > 0
    await _to_the_end(database, lib.admin)


@pytest.mark.parametrize("between", [False, True], ids=["before", "between"])
async def test_a_file_waiting_on_a_move_is_left_to_the_fold(
    library: Library, between: bool
) -> None:
    """Under a Username given another Site before the batch is read it is in none; between the
    read and the write, it stays owed."""
    lib, database, root = library
    [name] = await database.fetch_all(
        "SELECT au.username_id AS id, u.site_id FROM asset_usernames au"
        " JOIN usernames u ON u.id = au.username_id JOIN asset_locations l"
        " ON l.asset_id = au.asset_id WHERE l.root_id = ? GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 1",
        (root,),
    )
    # A move waits where it reaches more pairs than a write counts.
    await database.execute(
        "INSERT OR IGNORE INTO asset_usernames (username_id, asset_id)"
        " SELECT ?, asset_id FROM asset_locations WHERE root_id = ? LIMIT 1000",
        (name["id"], root),
    )
    await _pages_end(database)
    await _hidden(library)
    batch = await _looked(database, FILES) if between else None
    await database.execute(
        "UPDATE usernames SET site_id = (SELECT MIN(id) FROM sites WHERE id IS NOT ?) WHERE id = ?",
        (name["site_id"], name["id"]),
    )
    waiting = {
        str(row[0])
        for row in await database.fetch_all("SELECT asset_id FROM visibility_move_files")
    }
    assert waiting
    if batch is None:
        batch = await _looked(database, FILES)
        assert not waiting & {str(pair["asset_id"]) for pair in batch.pairs}
    before = await counts_read.apart(database, lib.admin)
    assert await _kept(database, batch)
    assert await counts_read.apart(database, lib.admin) == before
    owed = await database.fetch_all("SELECT DISTINCT asset_id FROM visibility_owed WHERE owed = 1")
    assert waiting & {str(row[0]) for row in owed}
    await _pages_end(database)
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_a_stop_part_way_goes_on_from_the_sums_already_kept(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, _root = library
    await _hidden(library)
    # Read, and never written: a stop there loses nothing.
    await _looked(database, 300)
    assert await _kept(database, await _looked(database, 300))
    owed, sums = await _owed(database), await _sums(database)
    await database.close()

    again = await _opened(lib.path)
    try:
        assert (await _owed(again), await _sums(again)) == (owed, sums)
        await _exact(again, lib.admin)
        monkeypatch.setattr(visibility_refill, "RUN_PAGES", True)
        # The start wakes the pages.
        await visibility_refill.remember(again)
        async with asyncio.timeout(60):
            await visibility_refill._RUNNING[again]
        await _exact(again, lib.admin)
        await _ends_true(again)
    finally:
        await again.close()


async def test_sums_alone_are_a_page_still_owed(library: Library) -> None:
    """A stop with every file added up: the next start still has the sums to move."""
    _lib, database, _root = library
    await _hidden(library)
    await _summed(database)
    async with database.write() as connection:
        await connection.execute(
            "UPDATE viewer_entity_counts SET newest = NULL, newest_shown = NULL"
        )
    assert await _owed(database) == 0
    assert await database.fetch_one(visibility_refill.ANY_PAGE) is not None
    # And a fill of counts made from the files waits for them.
    assert await database.fetch_one(visibility_settled.ANY_OWED) is not None


async def test_the_pages_end_while_every_batch_is_thrown_away(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write to a file of every batch, for as long as there is one: half as many are read each
    time, then the fold takes its turn."""
    lib, database, _root = library
    await _hidden(library)
    real, sizes = visibility_sums.read_batch, []

    async def raced(of: Database, limit: int, gained: int) -> visibility_sums.Batch | None:
        batch = await real(of, limit, gained)
        if batch is not None:
            sizes.append(limit)
            await of.execute(
                "UPDATE assets SET size_bytes = size_bytes + 1 WHERE id = ?",
                (batch.pairs[0]["asset_id"],),
            )
        return batch

    monkeypatch.setattr(visibility_sums, "read_batch", raced)
    paced = visibility_refill.Paced()
    pages = 0
    while await visibility_refill.next_page(database, paced):
        pages += 1
        assert pages < 500
    assert await _owed(database) == 0 and len(sizes) >= visibility_sums.THROWN_AWAY
    assert sizes[1] <= sizes[0] // 2 and sizes[2] <= sizes[1] // 2
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_a_few_files_owed_are_folded_and_never_added_up(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lib, database, _root = library
    await _hidden(library)
    monkeypatch.setattr(visibility_sums, "SUMMED_FROM", await _owed(database) + 1)
    assert await visibility_refill.next_page(database)
    assert await _sums(database) == 0


async def test_a_folder_is_marked_in_the_write_that_lets_its_newest_file_go(
    library: Library,
) -> None:
    """No folder keeps a hidden file as its newest once the file is no longer owed."""
    lib, database, _root = library
    await _hidden(library)
    kept = (
        "SELECT COUNT(*) AS n FROM viewer_entity_counts c JOIN viewer_assets v"
        " ON v.user_id = c.user_id AND v.asset_id = c.newest_shown AND v.concealed = 1"
        " WHERE c.kind = 'folder' AND NOT EXISTS (SELECT 1 FROM visibility_owed o"
        " WHERE o.asset_id = v.asset_id AND o.user_id = v.user_id)"
    )
    owed = "SELECT COUNT(*) AS n FROM viewer_entity_counts WHERE newest_shown = ''"
    [before] = await database.fetch_all(owed)
    await _summed(database, 300)
    [left], [marked] = await database.fetch_all(kept), await database.fetch_all(owed)
    assert left["n"] == 0 and marked["n"] > before["n"]
    await _to_the_end(database, lib.admin)


@pytest.mark.parametrize("step", ["user", "refill"])
async def test_a_user_whose_counts_start_again_owes_no_sum(library: Library, step: str) -> None:
    lib, database, _root = library
    await _hidden(library)
    await _summed(database, 300)
    assert await _sums(database, lib.admin) > 0
    async with database.write() as connection:
        # nosemgrep: sift-no-string-built-sql (this test's own names)
        await connection.execute(
            # nosemgrep: sift-no-string-built-sql (the step's name is this test's own)
            f"INSERT INTO visibility_step_{step} (user_id) VALUES (?)",  # noqa: S608
            (lib.admin,),
        )
    assert await _sums(database, lib.admin) == 0
    await _pages_end(database)
    await _exact(database, lib.admin)
    await _ends_true(database)


async def test_a_library_at_version_fifty_one_goes_on_reading_what_it_owes(
    library: Library,
) -> None:
    lib, database, _root = library
    await _hidden(library)
    owed = await _owed(database)
    async with database.write() as connection:
        await visibility._drop_triggers(connection)
        for row in await connection.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE type = 'view' AND name LIKE 'visibility_due_%'"
        ):
            # A name read from the schema.
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(f"DROP VIEW {row[0]}")
        for table in ("things", "pairs", "library"):
            # nosemgrep: sift-no-string-built-sql (this test's own names)
            await connection.execute(f"DROP TABLE visibility_summed_{table}")
        for _again in range(2):
            await visibility.initialize(connection, 51)
    assert await _owed(database) == owed and await _owing(database) == {lib.admin}
    await _exact(database, lib.admin)
    await _to_the_end(database, lib.admin)
