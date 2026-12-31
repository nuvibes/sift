# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which presses each guest is told of by their files: kept what the record asked whole gives after
every write that moves an act, a file or a row of theirs; App History's page read from it is the page
the vault gives, at a cost that does not grow with the record; and a file taken from a guest takes its
lines away in the same moment, whatever is still owed."""

from __future__ import annotations

import random

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    history_feed,
    history_guest_pages,
    history_held_presses,
    history_seen_presses,
    tables_held,
    visibility_refill,
)
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.access.history_seen_presses import (
    ANY_OWED,
    FILES_NOW,
    SEEN_DROPS,
    any_owed,
    fill_owed,
    keep_true,
    seen_differences,
)
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

AT = 1_700_000_000
ADMIN = "01HX000000000000000000ADMN"
GUEST = Viewer(id="01HX0000000000000000GVEST0", role=Role.GUEST)
OTHER = Viewer(id="01HX0000000000000000GVEST1", role=Role.GUEST)
OPENED = Viewer(id=GUEST.id, role=Role.GUEST, show_hidden=True)
FILES = 260
NARROWED: tuple[dict[str, object], ...] = (
    {},
    {"limit": 3, "offset": 2},
    {"verb": "tagged"},
    {"kind": "asset"},
    {"kind": "tag"},
    {"decisions": True},
)


def _id(n: int) -> str:
    return f"01HX{n:022d}"


def _file(n: int) -> str:
    return f"a{n:04d}"


@pytest.fixture
async def record(temp_db: Database, monkeypatch: pytest.MonkeyPatch) -> Database:
    """An admin, a guest with a row of every file and another with none."""
    for module in (visibility_refill, history_held_presses, history_seen_presses):
        monkeypatch.setattr(module, "RUN_PAGES", False)
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for user, role in ((ADMIN, "admin"), (GUEST.id, "guest"), (OTHER.id, "guest")):
            await connection.execute(
                "INSERT INTO users (id, username, password_hash, role, created_at)"
                " VALUES (?, ?, 'x', ?, 0)",
                (user, user[-5:], role),
            )
        for n in range(FILES):
            await connection.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                " VALUES (?, ?, 1, 'video', 0)",
                (_file(n), f"digest-{n}"),
            )
        await connection.execute(
            "INSERT OR IGNORE INTO viewer_assets (user_id, asset_id, concealed)"
            " SELECT u.id, a.id, 0 FROM users u CROSS JOIN assets a WHERE u.id IN (?, ?)",
            (ADMIN, GUEST.id),
        )
    await fill_owed(temp_db)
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
    named: tuple[tuple[str, str], ...] = (),
) -> None:
    async with db.write() as connection:
        await connection.execute(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " actor_kind, actor_id, object_kind, object_id, object_name, touched)"
            " VALUES (?, 'ledger', '', '', '{}', ?, ?, 'user', ?, ?, ?, 'x', ?)",
            (_id(n), at, verb, ADMIN, *object, touched),
        )
        await connection.executemany(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, ?, ?)",
            [(_id(n), *one) for one in (*(("asset", _file(f)) for f in files), *named)],
        )


async def _give(db: Database, *files: int, to: Viewer = GUEST) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(to.id, _file(n)) for n in files],
        )


async def _take(db: Database, *files: int, of: Viewer = GUEST) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "DELETE FROM viewer_assets WHERE user_id = ? AND asset_id = ?",
            [(of.id, _file(n)) for n in files],
        )


async def _hide(db: Database, *files: int, hidden: int = 1) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "UPDATE viewer_assets SET concealed = ? WHERE user_id = ? AND asset_id = ?",
            [(hidden, GUEST.id, _file(n)) for n in files],
        )


async def _asked_whole(db: Database, viewer: Viewer, **narrowed: object) -> tuple[list[Press], int]:
    """The page with the vault asked of every press."""

    async def nothing(*_: object) -> None:
        return None

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(history_feed, "page_for_guest", nothing)
        return await presses_recent(db, viewer, **narrowed)  # type: ignore[arg-type]


async def _same(db: Database, few: int = history_guest_pages.FEW) -> int:
    """Every page, for each guest, is the one the vault gives; how many lines the first guest has."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(history_guest_pages, "FEW", few)
        for viewer in (GUEST, OPENED, OTHER):
            for narrowed in NARROWED:
                page = await presses_recent(db, viewer, **narrowed)  # type: ignore[arg-type]
                assert page == await _asked_whole(db, viewer, **narrowed), (viewer, narrowed)
    return (await presses_recent(db, GUEST))[1]


async def _right(db: Database) -> int:
    """What is kept is the record asked whole, and answers; and every page is the vault's."""
    assert await seen_differences(db) == []
    with pytest.MonkeyPatch.context() as patch:

        async def refused(*_: object) -> None:
            raise AssertionError("the vault was asked of every press")

        patch.setattr(history_feed, "page_of_presses", refused)
        for viewer in (GUEST, OPENED, OTHER):
            for narrowed in NARROWED:
                await presses_recent(db, viewer, **narrowed)  # type: ignore[arg-type]
    await _same(db, few=0)
    return await _same(db)


async def test_every_write_leaves_what_is_kept_what_the_record_gives(record: Database) -> None:
    for n in range(12):
        await _act(record, n, AT + n * 200, (n, n + 100))
    assert await _right(record) == 12
    await _take(record, 3, 103, 7)
    assert await _right(record) == 10
    # One of the two files an act names is theirs again: the other holds it still.
    await _give(record, 103)
    assert await _right(record) == 10
    await _give(record, 3)
    assert await _right(record) == 11
    # An act between two presses joins them, and its going parts them.
    for n, at in ((40, 90_000), (41, 90_100), (42, 90_050)):
        await _act(record, n, AT + at, (n,), verb="filed")
        await _take(record, 40)
        await _right(record)
        await _give(record, 40)
    await record.execute("DELETE FROM workbench_decisions WHERE id = ?", (_id(42),))
    await _right(record)
    # An act that names no file is every guest's, and one that comes to name one is not.
    await _act(record, 50, AT + 100_000, ())
    assert await _right(record) == 14
    assert (await presses_recent(record, OTHER))[1] == 1
    await record.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'asset', 'a0050')",
        (_id(50),),
    )
    assert await _right(record) == 14
    assert (await presses_recent(record, OTHER))[1] == 0
    for change in (
        "UPDATE workbench_decisions SET object_kind = 'asset', object_id = 'a0007' WHERE id = ?",
        "UPDATE workbench_decisions SET object_kind = 'tag', object_id = 't2' WHERE id = ?",
        "UPDATE workbench_decisions SET verb = 'filed' WHERE id = ?",
        "UPDATE workbench_decisions SET decided_at = decided_at - 40000 WHERE id = ?",
        "UPDATE workbench_decision_subjects SET subject_id = 'a0007' WHERE decision_id = ?",
        "DELETE FROM workbench_decision_subjects WHERE decision_id = ?",
        "DELETE FROM workbench_decisions WHERE id = ?",
    ):
        await record.execute(change, (_id(50),))
        await _right(record)
    await record.execute("DELETE FROM assets WHERE id = 'a0002'")
    await _right(record)
    await record.execute("DELETE FROM users WHERE id = ?", (OTHER.id,))
    assert await seen_differences(record) == []


async def test_a_press_on_many_files_is_told_by_any_one_of_them(record: Database) -> None:
    await _act(record, 1, AT, (1, 2, 3), touched=3)
    assert await _right(record) == 1
    await _take(record, 1, 3)
    assert await _right(record) == 1
    await _take(record, 2)
    assert await _right(record) == 0
    await _give(record, 3)
    assert await _right(record) == 1
    # With Hidden open a file in it tells the press, and shut it does not.
    await _hide(record, 3)
    assert await _right(record) == 0
    assert (await presses_recent(record, OPENED))[1] == 1


async def test_whatever_comes_in_whatever_order_is_kept_right(record: Database) -> None:
    dice = random.Random(11)
    acts = 0
    for _ in range(60):
        files = tuple(dice.sample(range(12), dice.randint(0, 3)))
        what = dice.choice(("act", "act", "many", "take", "give", "hide", "show", "go", "move"))
        if what in ("act", "many"):
            acts += 1
            touched = len(files) if what == "many" and files else None
            at = AT + dice.randint(0, 900)
            await _act(
                record, acts, at, files, touched=touched, verb=dice.choice(("tagged", "filed"))
            )
        elif what == "take":
            await _take(record, *files)
        elif what == "give":
            await _take(record, *files)
            await _give(record, *files)
        elif what in ("hide", "show"):
            await _hide(record, *files, hidden=int(what == "hide"))
        elif acts:
            which = _id(dice.randint(1, acts))
            move = "UPDATE workbench_decisions SET decided_at = decided_at + 300 WHERE id = ?"
            gone = "DELETE FROM workbench_decisions WHERE id = ?"
            await record.execute(gone if what == "go" else move, (which,))
        assert await seen_differences(record) == [], what
    await _right(record)


async def test_a_file_taken_from_a_guest_takes_its_lines_before_anything_is_settled(
    record: Database,
) -> None:
    many = FILES_NOW + 10
    for n in range(many):
        await _act(record, n, AT + n * 200, (n,))
    assert await _right(record) == many
    await _take(record, *range(many - 1))
    assert await record.fetch_all(ANY_OWED)
    lines, total = await presses_recent(record, GUEST)
    assert total == 1
    assert [one.event.id for one in lines] == [_id(many - 1)]
    await _same(record)
    await fill_owed(record)
    assert await _right(record) == 1
    await _give(record, *range(many - 1))
    assert await _same(record) == many
    await fill_owed(record)
    assert await _right(record) == many


async def test_a_long_press_is_looked_through_a_page_at_a_time(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its newest acts taken away, the act that keeps it is sought from where the last page ended."""
    monkeypatch.setattr(history_seen_presses, "ACTS_A_PRESS", 4)
    monkeypatch.setattr(history_seen_presses, "PRESSES_NOW", 2)
    async with record.write() as connection:
        await connection.executemany(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " actor_kind, actor_id, object_kind, object_id, object_name)"
            " VALUES (?, 'ledger', '', '', '{}', ?, 'tagged', 'user', ?, 'tag', 't1', 'x')",
            [(_id(n), AT + n, ADMIN) for n in range(250)],
        )
        await connection.executemany(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, 'asset', ?)",
            [(_id(n), _file(n)) for n in range(250)],
        )
    await fill_owed(record)
    assert await _right(record) == 1
    await _take(record, *range(4, 250))
    pages = 0
    while await record.fetch_all(ANY_OWED):
        async with record.write() as connection:
            await history_seen_presses.settle_page(connection, 5)
        pages += 1
    assert pages > 5
    assert await _right(record) == 1
    (kept,) = await record.fetch_all("SELECT act_id FROM workbench_seen_presses")
    assert kept["act_id"] == _id(3)
    await _take(record, 0, 1, 2, 3)
    assert await _right(record) == 0


async def test_what_a_guests_hidden_and_other_guests_hold_by_name_is_held_back(
    record: Database,
) -> None:
    async with record.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES ('p1', 'one', 0)"
        )
        for owner, shelf in ((GUEST.id, "c0"), (OTHER.id, "c1")):
            await connection.execute(
                "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)",
                (shelf, shelf, owner),
            )
    await _act(record, 1, AT, (1,), named=(("person", "p1"),))
    await _act(record, 2, AT + 10, (2,))
    await _act(record, 3, AT + 1_000, (3,), named=(("person", "p1"),))
    await _act(record, 4, AT + 2_000, (4,), object=("collection", "c0"), verb="filed")
    await _act(record, 5, AT + 3_000, (5,), object=("collection", "c1"), verb="filed")
    await _act(record, 6, AT + 4_000, (), named=(("collection", "c1"),))
    assert await _right(record) == 3
    await record.execute(
        "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
        " VALUES ('p1', ?, 1, 0)",
        (GUEST.id,),
    )
    assert await _right(record) == 2


async def test_a_start_builds_what_is_missing_and_else_reads_none_of_the_record(
    record: Database,
) -> None:
    for n in range(30):
        await _act(record, n, AT + n * 200, (n,))
    async with record.write() as connection:
        await keep_true(connection)
    assert not await record.fetch_all(ANY_OWED)
    async with record.write() as connection:
        await connection.execute(SEEN_DROPS[0])
        await connection.execute(
            "DELETE FROM viewer_assets WHERE user_id = ? AND asset_id = 'a0004'", (GUEST.id,)
        )
        await keep_true(connection)
    assert not await any_owed(record)
    with pytest.MonkeyPatch.context() as pages:
        for module in (visibility_refill, history_seen_presses):
            pages.setattr(module, "RUN_PAGES", True)
        assert await any_owed(record)
    assert await _same(record) == 29
    await fill_owed(record)
    assert await _right(record) == 29


async def test_a_page_costs_a_guest_the_page_and_not_the_record(record: Database) -> None:
    async def steps(acts: range) -> int:
        for n in acts:
            await _act(record, n, AT + n * 200, (n % FILES,), verb="filed" if n % 2 else "tagged")
        counted = Counted(record.path)
        await presses_recent(counted, OTHER, limit=5)  # type: ignore[arg-type]
        return counted.steps

    await _give(record, 1, 2, 3, to=OTHER)
    few = await steps(range(40))
    assert await steps(range(40, 200)) < few * 1.1


async def test_a_first_count_goes_on_a_page_at_a_time_and_one_of_nothing_ends(
    record: Database,
) -> None:
    for n in range(5):
        await _act(record, n, AT + n, (n,))
    build = "INSERT INTO workbench_seen_build (at, act_id) VALUES (?, ?)"
    async with record.write() as connection:
        await connection.execute(build, (AT + 4, _id(4)))
        assert await history_seen_presses._build(connection, 2)
    [at] = await record.fetch_all("SELECT at, act_id FROM workbench_seen_build")
    assert (at["at"], at["act_id"]) == (AT + 2, _id(2)), "the next page begins at the third"
    async with record.write() as connection:
        await connection.execute("UPDATE workbench_seen_build SET at = 0, act_id = ''")
        assert await history_seen_presses._build(connection, 2)
        assert not await history_seen_presses._build(connection, 2)


async def test_a_write_after_the_tables_were_dropped_is_not_refused(record: Database) -> None:
    async with record.write() as connection:
        assert await tables_held.holds(connection, "workbench_seen_owed")
        await connection.execute("DROP TABLE workbench_seen_acts")
    await _give(record, 1, to=OTHER)
