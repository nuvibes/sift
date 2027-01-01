# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many acts of each press each User's Hidden holds back by a file: kept the record summed again
after every write that moves an act, a file or a verdict; App History's page read from it is the page
read from Hidden itself, at a cost that does not grow with Hidden; a guest is told nothing by it."""

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    history_feed,
    history_feed_pages,
    history_held_presses,
    visibility_refill,
)
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.access.history_held_differences import held_differences
from sift.kernel.access.history_held_presses import (
    ANY_OWED,
    SETTLED_NOW,
    any_owed,
    fill_owed,
    keep_true,
)
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.slices.workbench.schema import initialize_held
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

AT = 1_700_000_000
ADMIN = Viewer(id="01HX000000000000000000ADMN", role=Role.ADMIN)
GUEST = Viewer(id="01HX0000000000000000GVEST0", role=Role.GUEST)
FILES = 260


def _id(n: int) -> str:
    return f"01HX{n:022d}"


@pytest.fixture
async def record(temp_db: Database, monkeypatch: pytest.MonkeyPatch) -> Database:
    """An admin and a guest, each with a row of each of `FILES` files, nothing in Hidden."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    monkeypatch.setattr(history_held_presses, "RUN_PAGES", False)
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for viewer in (ADMIN, GUEST):
            await connection.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at)"
                " VALUES (?, ?, 'x', ?, 0)",
                (viewer.id, viewer.role.value, viewer.role.value),
            )
        for n in range(FILES):
            await connection.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                " VALUES (?, ?, 1, 'video', 0)",
                (f"a{n:04d}", f"digest-{n}"),
            )
        await connection.execute(
            "INSERT OR IGNORE INTO viewer_assets (user_id, asset_id, concealed)"
            " SELECT u.id, a.id, 0 FROM users u CROSS JOIN assets a"
        )
    return temp_db


async def _act(
    db: Database,
    n: int,
    at: int,
    files: tuple[int, ...],
    *,
    verb: str = "tagged",
    object: tuple[str, str] = ("tag", "t1"),
    touched: int | None = None,
    queue: str = "ledger",
) -> None:
    async with db.write() as connection:
        await connection.execute(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " actor_kind, actor_id, object_kind, object_id, object_name, touched)"
            " VALUES (?, ?, '', '', '{}', ?, ?, 'user', ?, ?, ?, 'x', ?)",
            (_id(n), queue, at, verb, ADMIN.id, *object, touched),
        )
        await connection.executemany(_NAME, [(_id(n), f"a{file:04d}") for file in files])


_NAME = (
    "INSERT OR IGNORE INTO workbench_decision_subjects (decision_id, kind, subject_id)"
    " VALUES (?, 'asset', ?)"
)


async def _named(db: Database, n: int, file: int) -> None:
    await db.execute(_NAME, (_id(n), f"a{file:04d}"))


async def _hide(db: Database, *files: int, hidden: int = 1) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "UPDATE viewer_assets SET concealed = ? WHERE user_id = ? AND asset_id = ?",
            [(hidden, ADMIN.id, f"a{file:04d}") for file in files],
        )


async def _from_hidden(db: Database, viewer: Viewer, **narrowed: object) -> tuple[list[Press], int]:
    """The page read from what Hidden holds itself, with nothing kept."""
    with pytest.MonkeyPatch.context() as patch:
        for one in ("", "_KIND"):
            patch.setattr(history_feed_pages, f"_KEPT{one}_PAGE", "SELECT 0 AS total WHERE 0")
            patch.setattr(history_feed_pages, f"_KEPT{one}_TOTAL", "SELECT NULL AS total")
        return await presses_recent(db, viewer, **narrowed)  # type: ignore[arg-type]


async def _right(db: Database) -> int:
    """What is kept is the record summed again, and the page is the one Hidden gives; its total."""
    assert await held_differences(db) == []
    page = await presses_recent(db, ADMIN)
    assert page == await _from_hidden(db, ADMIN)
    for narrowed in ({"verb": "tagged"}, {"kind": "asset"}, {"kind": "person"}):
        assert await presses_recent(db, ADMIN, **narrowed) == await _from_hidden(  # type: ignore[arg-type]
            db, ADMIN, **narrowed
        )
    return page[1]


async def test_every_write_leaves_what_is_kept_the_record_summed_again(record: Database) -> None:
    for n in range(20):
        await _act(record, n, AT + n * 200, (n, n + 100))
    assert await _right(record) == 20
    await _hide(record, 3, 103, 7, 100)
    assert await _right(record) == 17
    # One of the two files an act names is shown again: the other holds it still.
    await _hide(record, 103, hidden=0)
    assert await _right(record) == 17
    await _hide(record, 3, hidden=0)
    assert await _right(record) == 18
    # An act between two presses joins them, and its going parts them.
    for n, at in ((40, 90_000), (41, 90_100), (42, 90_050)):
        await _act(record, n, AT + at, (n,), verb="filed")
        await _hide(record, 40)
        await _right(record)
    joined = await _right(record)
    await record.execute("DELETE FROM workbench_decisions WHERE id = ?", (_id(42),))
    # The press left whole in Hidden is off the page: one act of the two was its file's alone.
    assert await _right(record) == joined
    # An act done with a file in Hidden, on one file and on many, arriving and hidden after.
    await _act(record, 50, AT + 100_000, (50,), object=("asset", "a0007"))
    await _act(record, 51, AT + 110_000, (51, 52), object=("asset", "a0007"), touched=2)
    await _act(record, 52, AT + 120_000, (53, 54), object=("asset", "a0055"), touched=2)
    before = await _right(record)
    await _hide(record, 55)
    assert await _right(record) == before - 1
    await _hide(record, 7, 55, hidden=0)
    await _right(record)
    # What no writer does today: a file taken off an act, changed on it, and an act's own change.
    await _hide(record, 10, 11, 12, 13)
    for change, named in (
        ("DELETE FROM workbench_decision_subjects WHERE subject_id = ?", ("a0010",)),
        (
            "UPDATE workbench_decision_subjects SET subject_id = ? WHERE subject_id = ?",
            ("a0200", "a0011"),
        ),
        (
            "UPDATE workbench_decision_subjects SET subject_id = ? WHERE subject_id = ?",
            ("a0013", "a0112"),
        ),
        ("UPDATE workbench_decisions SET touched = 2 WHERE id = ?", (_id(13),)),
        ("UPDATE workbench_decisions SET touched = NULL WHERE id = ?", (_id(51),)),
        (
            "UPDATE workbench_decisions SET object_kind = 'asset', object_id = 'a0013' WHERE id IN (?, ?)",
            (_id(15), _id(52)),
        ),
        ("DELETE FROM workbench_decisions WHERE id = ?", (_id(12),)),
    ):
        await record.execute(change, named)
        await _right(record)


async def test_a_line_tells_its_things_right_after_every_write(record: Database) -> None:
    """Acts naming people, Sites and tags, on one file and on many, some held by a person besides:
    recorded, undone, renamed, merged and deleted while files go in and out of Hidden."""
    chance = random.Random(11)
    async with record.write() as connection:
        for n in range(70):
            await connection.execute(
                "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
                (f"p{n:02d}", f"n{n}"),
            )
    about = (
        "INSERT OR IGNORE INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES (?, ?, ?, ?)"
    )
    acts = 0

    async def acted(files: int, touched: int | None = None) -> None:
        nonlocal acts
        named = tuple(chance.sample(range(60), files))
        done_with = chance.choice(
            [("tag", f"t{chance.randrange(3)}"), ("asset", f"a{named[0]:04d}")]
        )
        at = AT + (acts // 3) * 2 + (acts // 90) * 90_000
        queue = chance.choice(["ledger", "faces"])
        await _act(record, acts, at, named, object=done_with, touched=touched, queue=queue)
        for kind, most in (("person", 70), ("site", 3)):
            if chance.random() < 0.6:
                thing = f"{kind[0]}{chance.randrange(most):02d}"
                name = chance.choice([None, "a", "b", thing])
                await record.execute(about, (_id(acts), kind, thing, name))
        acts += 1

    async def changed(statement: str, *bound: object) -> None:
        await record.execute(statement, bound)

    for _ in range(180):
        await acted(1)
    for step in range(48):
        one, other = _id(chance.randrange(acts)), f"p{chance.randrange(70):02d}"
        files = chance.sample(range(60), 6)
        match step % 8:
            case 0 | 4:
                await _hide(record, *files)
            case 1:
                await _hide(record, *files, hidden=0)
            case 2:
                await acted(3, touched=3)
                await acted(2)
            case 3:
                undone = AT if chance.random() < 0.7 else None
                await changed(
                    "UPDATE workbench_decisions SET reversed_at = ?, actor_id = nullif(?, '') WHERE id = ?",
                    undone,
                    chance.choice(["", ADMIN.id]),
                    one,
                )
            case 5:
                await changed(
                    "UPDATE OR IGNORE workbench_decision_subjects SET subject_id = 'p00'"
                    " WHERE kind = 'person' AND subject_id = ?",
                    other,
                )
                await changed(
                    "UPDATE workbench_decisions SET object_id = 't0' WHERE object_id = 't1' AND id < ?",
                    one,
                )
            case 6:
                await changed(
                    "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
                    " VALUES (?, ?, 1, 0) ON CONFLICT DO UPDATE SET hidden = 1 - hidden",
                    other,
                    ADMIN.id,
                )
            case _:
                await changed("DELETE FROM workbench_decisions WHERE id = ?", one)
                await changed(
                    "DELETE FROM workbench_decision_subjects WHERE decision_id = ? AND kind = 'site'",
                    _id(chance.randrange(acts)),
                )
        await _right(record)
    # Every file a line could name in Hidden, then none.
    await _hide(record, *range(60))
    await fill_owed(record)
    await _right(record)
    await _hide(record, *range(60), hidden=0)
    await fill_owed(record)
    await _right(record)
    assert await record.fetch_all("SELECT 1 FROM workbench_held_presses") == []
    assert await record.fetch_all("SELECT 1 FROM workbench_held_things") == []


async def test_a_press_on_many_files_is_off_once_the_last_of_them_is_in_hidden(
    record: Database,
) -> None:
    await _act(record, 0, AT, (0, 1), touched=2)
    for hidden, shown in (((0,), 1), ((1,), 0)):
        await _hide(record, *hidden)
        assert await _right(record) == shown
    # Its next page names a file in sight, then one in Hidden.
    await _hide(record, 3)
    await _named(record, 0, 2)
    assert await _right(record) == 1
    await _named(record, 0, 3)
    assert await _right(record) == 1
    await _hide(record, 2)
    assert await _right(record) == 0
    await _hide(record, 0, 1, 2, 3, hidden=0)
    assert await _right(record) == 1
    assert await record.fetch_all("SELECT 1 FROM workbench_held_many") == []


@pytest.mark.parametrize("queue", ["ledger", "receipt", "two receipts"])
@pytest.mark.parametrize("hidden", ["none", "one", "later", "all"])
async def test_a_page_of_files_costs_the_same_however_many_the_act_is_on(
    record: Database, hidden: str, queue: str
) -> None:
    """A file that reads every file already on its act makes a press on 20,000 hold each save for
    seconds. A receipt is on as many as its act, and never says so."""
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    async def cost(n: int, before: int) -> int:
        nonlocal steps
        page = [f"p{n}-{file:05d}" for file in range(before + 40)]
        # The one is the last a read in order comes to, of those written before the count; the later
        # are what a save adds, behind all it had.
        kept_out = {"none": [], "one": [page[before - 1]], "later": page[before:], "all": page}
        await _put_in_hidden(record, kept_out[hidden])
        at, whole = AT + n * 10**6, before + 40
        await _act(record, n, at, (), touched=whole)
        if queue != "ledger":
            # It says no `touched`; a second one a moment before is in its press, and held back.
            await _act(record, n + 100, at, (), queue="tags")
        if queue == "two receipts":
            await _put_in_hidden(record, [f"q{n}"])
            await _act(record, n + 200, at, (), queue="tags")
            await _name(record, n + 200, [f"q{n}"])
        on = _id(n if queue == "ledger" else n + 100)
        async with record.write() as connection:
            await connection.executemany(_NAME, [(on, file) for file in page[:before]])
        async with record.write() as connection:
            writer: Any = connection
            await connection.executemany(_NAME, [(on, file) for file in page[before:-20]])
            steps = 0
            await writer.set_progress_handler(step, 1)
            try:
                await connection.executemany(_NAME, [(on, file) for file in page[-20:]])
            finally:
                await writer.set_progress_handler(None, 1)
        return steps

    # A first act prepares the statements, so none counted carries that.
    await cost(9, 40)
    few, many = await cost(0, 100), await cost(1, 1000)
    assert await held_differences(record) == []
    assert many < few * 1.2, f"{few} steps after 100 files, {many} after 1,000"


async def _name(db: Database, n: int, files: list[str]) -> None:
    async with db.write() as connection:
        await connection.executemany(_NAME, [(_id(n), file) for file in files])


async def _put_in_hidden(db: Database, files: list[str]) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "INSERT INTO workbench_held_files (user_id, file_id) VALUES (?, ?)",
            [(ADMIN.id, file) for file in files],
        )


async def test_a_kind_leaves_out_a_press_whose_acts_naming_it_are_held_back(
    record: Database,
) -> None:
    """The press has an act in sight still, and none that names a person."""
    async with record.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES ('p1', 'one', 0)"
        )
    await _act(record, 0, AT, (0,))
    await _act(record, 1, AT + 1, (1,))
    await record.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'person', 'p1')",
        (_id(0),),
    )

    async def told() -> tuple[int, int]:
        assert await _right(record) == 1
        page = await presses_recent(record, ADMIN, kind="person")
        assert page == await _from_hidden(record, ADMIN, kind="person")
        return page[1], len(page[0])

    assert await told() == (1, 1)
    await _hide(record, 0)
    assert await told() == (0, 0)
    await _hide(record, 0, hidden=0)
    await record.execute(
        "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
        " VALUES ('p1', ?, 1, 0)",
        (ADMIN.id,),
    )
    assert await told() == (0, 0)


async def test_a_file_deleted_from_hidden_is_held_back_still(record: Database) -> None:
    for n in range(6):
        await _act(record, n, AT + n * 200, (n,))
    await _hide(record, 1, 2)
    assert await _right(record) == 4
    await record.execute("DELETE FROM assets WHERE id IN ('a0002', 'a0003')")
    assert await _right(record) == 4
    # What was kept of its going says it was not hidden after all, then that it was.
    for held, shown in ((0, 5), (1, 4)):
        await record.execute(
            "UPDATE gone_from_hidden SET held = ? WHERE thing_id = 'a0002' AND user_id = ?",
            (held, ADMIN.id),
        )
        assert await _right(record) == shown
    # The file is there again under its own id, in sight.
    await record.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES ('a0002', 'digest-2', 1, 'video', 0)"
    )
    counted = await record.fetch_all("SELECT file_id FROM workbench_held_files ORDER BY 1")
    assert [row["file_id"] for row in counted] == ["a0001"]
    await record.execute(
        "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, 'a0002', 0)"
        " ON CONFLICT DO UPDATE SET concealed = 0",
        (ADMIN.id,),
    )
    assert await _right(record) == 5
    await record.execute("DELETE FROM gone_from_hidden WHERE thing_id = 'a0002'")
    assert await _right(record) == 5


async def test_a_file_moved_twice_in_a_write_is_owed_once_whatever_the_write_says_of_conflicts(
    record: Database,
) -> None:
    """A trigger's own OR IGNORE gives way to the conflict rule of the statement that fires it."""
    for n in range(3):
        await _act(record, n, AT + n * 200, (n,))
    async with record.write() as connection:
        for hidden in (1, 0, 1):
            await connection.execute(
                "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, 'a0001', ?)"
                " ON CONFLICT DO UPDATE SET concealed = excluded.concealed",
                (ADMIN.id, hidden),
            )
        for hidden in (0, 1):
            await connection.execute(
                "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed)"
                " VALUES (?, 'a0001', ?)",
                (ADMIN.id, hidden),
            )
            await connection.execute(
                "UPDATE OR ABORT workbench_decisions SET touched = ? WHERE id = ?",
                (hidden or None, _id(2)),
            )
    assert await _right(record) == 2


async def test_many_files_hidden_at_once_are_held_back_before_they_are_counted(
    record: Database,
) -> None:
    for n in range(SETTLED_NOW + 20):
        await _act(record, n, AT + n * 200, (n,))
    many = range(SETTLED_NOW + 10)
    await _hide(record, *many)
    # Every one is owed, and none is on the page.
    owed = await record.fetch_all("SELECT file_id FROM workbench_held_owed")
    assert len(owed) == len(many)
    assert (await presses_recent(record, ADMIN))[1] == 10
    assert await any_owed(record)
    await fill_owed(record)
    assert not await any_owed(record)
    assert await _right(record) == 10


@pytest.mark.parametrize("narrowed", [{}, {"kind": "asset"}], ids=["every press", "one kind"])
@pytest.mark.parametrize("hidden_between", [False, True], ids=["before", "between"])
async def test_a_count_that_ends_between_the_reads_of_a_page_leaves_it_right(
    record: Database,
    monkeypatch: pytest.MonkeyPatch,
    hidden_between: bool,
    narrowed: dict[str, str],
) -> None:
    """One press, one of its acts held back by the person it names and most by their files, hidden
    before the page is read or after its first read, and counted as the next one ends."""
    acts = SETTLED_NOW + 20
    for n in range(acts):
        await _act(record, n, AT + n, (n,))
    async with record.write() as connection:
        await connection.execute("INSERT INTO people (id, name, created_at) VALUES ('p1', 'x', 0)")
        await connection.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, 'person', 'p1')",
            (_id(acts - 5),),
        )
        await connection.execute(
            "INSERT INTO person_user_state (person_id, user_id, hidden, hidden_at, updated_at)"
            " VALUES ('p1', ?, 1, 0, 0)",
            (ADMIN.id,),
        )
    if not hidden_between:
        await _hide(record, *range(SETTLED_NOW + 10))
    page = history_feed_pages._KEPT_KIND_PAGE if narrowed else history_feed_pages._KEPT_PAGE
    read = record.fetch_all

    async def moving(statement: Any, params: Any = ()) -> Any:
        rows = await read(statement, params)
        if statement == history_feed_pages._HELD_OTHERWISE and hidden_between:
            await _hide(record, *range(SETTLED_NOW + 10))
        if statement == (page if hidden_between else history_feed_pages._HELD_OTHERWISE):
            assert await any_owed(record)
            await fill_owed(record)
        return rows

    with monkeypatch.context() as patched:
        patched.setattr(record, "fetch_all", moving)
        lines, total = await presses_recent(record, ADMIN, **narrowed)  # type: ignore[arg-type]
    assert not await any_owed(record)
    assert (lines, total) == await presses_recent(record, ADMIN, **narrowed)  # type: ignore[arg-type]
    assert (total, [one.folded for one in lines]) == (1, [9])


async def test_the_pages_start_behind_the_write_that_owes_many(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await visibility_refill.remember(record)
    for n in range(SETTLED_NOW + 1):
        await _act(record, n, AT + n * 200, (n,))
    await _hide(record, *range(SETTLED_NOW + 1))
    assert record not in history_held_presses._RUNNING
    monkeypatch.setattr(history_held_presses, "RUN_PAGES", True)
    await _hide(record, 200)
    # A write while the pages run starts no second run of them.
    await _hide(record, 201)
    await history_held_presses._RUNNING[record]
    assert await record.fetch_all(ANY_OWED) == []
    assert await _right(record) == 0


async def test_a_fill_that_fails_leaves_its_files_owed(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _hide(record, *range(SETTLED_NOW + 1))

    async def fails(*_args: object) -> int:
        raise ValueError("the disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(history_held_presses, "settle_page", fails)
        await fill_owed(record)
    assert await any_owed(record)


async def test_a_start_counts_again_where_a_trigger_went_and_owes_what_was_missed(
    record: Database,
) -> None:
    for n in range(4):
        await _act(record, n, AT + n * 200, (n,))
    await _hide(record, 0)
    async with record.write() as connection:
        await connection.execute("DROP TRIGGER workbench_held_row_turns")
        await connection.execute("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = 'a0001'")
    async with record.write() as connection:
        await keep_true(connection)
    assert await _right(record) == 2
    # Nothing is written where nothing is missing.
    async with record.write() as connection:
        await keep_true(connection)
        assert await connection.execute_fetchall(ANY_OWED, ()) == []


async def test_the_rows_of_an_older_shape_are_counted_again_behind_the_start(
    record: Database,
) -> None:
    """More files in Hidden than a write counts itself, so the page is read with none counted."""
    for n in range(SETTLED_NOW + 6):
        await _act(record, n, AT + n * 200, (n, n + 1))
    await _hide(record, *range(1, SETTLED_NOW + 4))
    await fill_owed(record)
    shown = await _right(record)
    page = await presses_recent(record, ADMIN)
    async with record.write() as connection:
        for drop in history_held_presses.HELD_DROPS:
            await connection.execute(drop)
        await connection.execute("DROP TABLE workbench_held_things")
        await connection.execute("ALTER TABLE workbench_held_presses DROP COLUMN untold")
        await connection.execute("ALTER TABLE workbench_held_presses DROP COLUMN standing")
        await connection.execute("ALTER TABLE workbench_held_presses DROP COLUMN objects")
        await connection.execute("ALTER TABLE workbench_held_presses DROP COLUMN files")
        await initialize_held(connection, 1)
    assert await any_owed(record)
    assert not await record.fetch_all("SELECT 1 FROM workbench_held_presses LIMIT 1")
    assert await presses_recent(record, ADMIN) == page
    await fill_owed(record)
    assert await _right(record) == shown


async def test_a_start_with_every_trigger_in_place_reads_nothing_of_hidden(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What Hidden holds is not walked before Sift answers: the triggers kept the counts."""
    await _act(record, 0, AT, (0,))
    await _hide(record, 0)
    monkeypatch.setattr(history_held_presses, "_OWE_DIFFERENCES", "SELECT not_read FROM nowhere")
    async with record.write() as connection:
        await keep_true(connection)
    assert await _right(record) == 0


async def _steps(db: Database, viewer: Viewer) -> tuple[int, list[str]]:
    counted = Counted(db.path)
    try:
        await presses_recent(cast(Database, counted), viewer, limit=5)
        return sum(counted.each), counted.texts
    finally:
        counted.connection.close()


async def test_a_page_costs_no_more_for_a_larger_hidden(record: Database) -> None:
    """Each press off the page costs its place in the count, never the acts of its files."""
    for n in range(200):
        await _act(record, n, AT + n * 200, (n,))
        await _act(record, 300 + n, AT + 500_000 + n * 200, (n,), verb="filed")
    await _hide(record, *range(20))
    few, _texts = await _steps(record, ADMIN)
    await _hide(record, *range(20, 190))
    await fill_owed(record)
    many, texts = await _steps(record, ADMIN)
    assert many < few + 170 * 12, (few, many)
    assert not any("viewer_assets v\n   WHERE :reveal = 0" in text for text in texts)


async def test_a_press_of_many_acts_is_read_by_its_files_in_hidden(record: Database) -> None:
    async def cost(acts: int) -> int:
        await record.execute("DELETE FROM workbench_decisions")
        for n in range(acts):
            await _act(record, n, AT + n, (n,))
        await _hide(record, 3)
        return (await _steps(record, ADMIN))[0]

    small, large = await cost(60), await cost(240)
    assert large < small * 1.3, (small, large)
    await _right(record)


async def test_a_guest_reads_none_of_it_and_a_locked_admin_no_name_or_count_from_it(
    record: Database,
) -> None:
    for n in range(8):
        await _act(record, n, AT + n * 200, (n,))
    await _act(record, 20, AT + 90_000, (20,), verb="filed")
    await _act(record, 21, AT + 90_001, (21,), verb="filed")
    said = await presses_recent(record, GUEST)
    await _hide(record, 0, 1, 21)
    assert await presses_recent(record, GUEST) == said
    _cost, texts = await _steps(record, GUEST)
    assert not any("workbench_held" in text for text in texts)
    lines, total = await presses_recent(record, ADMIN)
    assert (total, len(lines)) == (7, 7)
    named = {thing.id for line in lines for thing in (*line.subjects, *line.event.subjects)}
    assert named.isdisjoint({"a0000", "a0001", "a0021"})
    assert lines[0].folded == 1 or lines[0].subject_counts == {"asset": 1}
    # Their Hidden open, the admin is told of all of it, and none of it is read from here.
    assert (await presses_recent(record, replace(ADMIN, show_hidden=True)))[1] == 9
    # A guest made an admin, then deleted, with files of their own in Hidden.
    await record.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE user_id = ? AND asset_id = 'a0005'",
        (GUEST.id,),
    )
    assert await held_differences(record) == []
    await record.execute("UPDATE users SET role = 'admin' WHERE id = ?", (GUEST.id,))
    made = Viewer(id=GUEST.id, role=Role.ADMIN)
    assert await presses_recent(record, made) == await _from_hidden(record, made)
    await record.execute("DELETE FROM users WHERE id = ?", (GUEST.id,))
    assert await held_differences(record) == []
    assert (
        await record.fetch_all("SELECT 1 FROM workbench_held_files WHERE user_id = ?", (GUEST.id,))
        == []
    )


async def test_a_page_with_no_folded_line_asks_nothing_of_what_is_kept() -> None:
    nowhere: Any = None
    assert await history_feed._kept_lines(nowhere, {}, [], "") == {}
