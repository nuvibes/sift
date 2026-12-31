# SPDX-License-Identifier: AGPL-3.0-or-later
"""What each press holds stays the record summed again through every way a label moves."""

from __future__ import annotations

import random
from typing import Any

import pytest

# Imported for its side effect: registering the record's tables, so a kernel database has them.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access.history_press_totals import (
    TOTALS_DROPS,
    fill_owed,
    totals_differences,
)
from sift.kernel.access.history_presses import PRESS_DIFFERENCES
from sift.kernel.db import Database

pytestmark = pytest.mark.anyio

AT = 1_700_000_000


@pytest.fixture
async def record(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    return temp_db


def _id(n: int) -> str:
    return f"01HX{n:022d}"


async def _act(
    db: Database, n: int, at: int, *, on: str | None = None, by: str | None = "tagger"
) -> None:
    await db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " actor_kind, actor_id, object_kind, object_id, object_name)"
        " VALUES (?, 'faces', '', '', '{}', ?, 'filed', 'sift', ?, 'person', ?, ?)",
        (_id(n), at, by, on, None if on is None else f"name {on}"),
    )
    for subject in (f"file{n % 3}", f"file{n % 5}"):
        await db.execute(
            "INSERT OR IGNORE INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
            " VALUES (?, 'asset', ?, ?)",
            (_id(n), subject, subject.upper()),
        )


async def _exact(db: Database) -> bool:
    return not await totals_differences(db) and not await db.fetch_all(PRESS_DIFFERENCES)


async def _owed(db: Database) -> int:
    row = await db.fetch_one("SELECT COUNT(*) AS n FROM workbench_press_totals WHERE whole = 0")
    assert row is not None
    return int(row["n"])


async def _presses(db: Database) -> int:
    row = await db.fetch_one("SELECT COUNT(DISTINCT press_id) AS n FROM workbench_press_objects")
    assert row is not None
    return int(row["n"])


async def test_the_totals_follow_arrivals_joins_partings_moves_and_undo(record: Database) -> None:
    db = record
    for n in range(10):
        await _act(db, n, AT + n * 10, on=f"p{n % 2}")
    for n in range(10, 14):
        await _act(db, n, AT + 200 + n, on="p0")
    assert await _presses(db) == 2 and await _exact(db)

    # A bridge joins them: the smaller press's rows are added into the larger's.
    await _act(db, 100, AT + 150, on="p1")
    assert await _presses(db) == 1 and await _exact(db)

    # Undone and done again in place: only the standing count moves.
    await db.execute("UPDATE workbench_decisions SET reversed_at = ? WHERE id = ?", (AT, _id(3)))
    assert await _exact(db)
    await db.execute("UPDATE workbench_decisions SET reversed_at = NULL WHERE id = ?", (_id(3),))
    assert await _exact(db)

    # The bridge going parts them; a move joins them again and another parts them.
    await db.execute("DELETE FROM workbench_decisions WHERE id = ?", (_id(100),))
    assert await _presses(db) == 2 and await _exact(db)
    await db.execute(
        "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?", (AT + 150, _id(5))
    )
    assert await _exact(db)
    await db.execute(
        "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?", (AT + 9_000, _id(5))
    )
    assert await _exact(db)

    # A thing merged into another, on the acts and on their subjects, as a merge rewrites both.
    await db.execute(
        "UPDATE workbench_decisions SET object_id = 'p0', object_name = NULL WHERE object_id = 'p1'"
    )
    await db.execute(
        "UPDATE OR IGNORE workbench_decision_subjects SET subject_id = 'file0'"
        " WHERE subject_id = 'file1'"
    )
    assert await _exact(db)
    await db.execute("DELETE FROM workbench_decision_subjects WHERE subject_id = 'file2'")
    assert await _exact(db)


async def test_an_act_by_nobody_and_on_nothing_is_counted_as_untold(record: Database) -> None:
    db = record
    await _act(db, 1, AT, by=None)
    await _act(db, 2, AT + 1, by=None)
    row = await db.fetch_one("SELECT acts, untold, standing FROM workbench_press_objects")
    assert row is not None and (row["acts"], row["untold"], row["standing"]) == (2, 2, 2)
    assert await _exact(db)


async def test_a_record_at_version_eighteen_is_summed_once(record: Database) -> None:
    """The version 19 step: a record labelled with no totals gains every press's."""
    db = record
    from sift.slices.workbench.schema import initialize_workbench

    async with db.write() as connection:
        for statement in (
            *TOTALS_DROPS,
            "DROP TABLE workbench_press_objects",
            "DROP TABLE workbench_press_subjects",
            "DROP TABLE workbench_totals_owed",
        ):
            await connection.execute(statement)
    for n in range(5):
        await _act(db, n, AT + n * 5_000)
    async with db.write() as connection:
        await initialize_workbench(connection, 18)
    assert await _presses(db) == 5 and await _exact(db)


@pytest.mark.parametrize("seed", [16, 17, 18])
async def test_a_random_walk_of_every_change_keeps_them_exact(record: Database, seed: int) -> None:
    """Arrivals, goings, moves, undos and merges of things in a seeded order, checked after each."""
    db = record
    pick = random.Random(seed)
    alive: list[int] = []
    for step in range(120):
        roll = pick.random()
        if roll < 0.45 or len(alive) < 4:
            n = 1_000 + step
            await _act(db, n, AT + pick.randrange(0, 2_000), on=pick.choice(("p0", "p1", None)))
            alive.append(n)
        elif roll < 0.6:
            gone = alive.pop(pick.randrange(len(alive)))
            await db.execute("DELETE FROM workbench_decisions WHERE id = ?", (_id(gone),))
        elif roll < 0.75:
            await db.execute(
                "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?",
                (AT + pick.randrange(0, 2_000), _id(pick.choice(alive))),
            )
        elif roll < 0.85:
            await db.execute(
                "UPDATE workbench_decisions SET reversed_at = CASE WHEN reversed_at IS NULL"
                " THEN ? END WHERE id = ?",
                (AT, _id(pick.choice(alive))),
            )
        elif roll < 0.89:
            await db.execute(
                "UPDATE workbench_decisions SET object_id = ? WHERE id = ?",
                (pick.choice(("p0", "p1", "p2")), _id(pick.choice(alive))),
            )
        elif roll < 0.92:
            await db.execute(
                "UPDATE workbench_decisions SET object_name = ? WHERE id = ?",
                (pick.choice(("name p0", "other", None)), _id(pick.choice(alive))),
            )
        elif roll < 0.94:
            await db.execute(
                "UPDATE workbench_decision_subjects SET name = ? WHERE decision_id = ?",
                (pick.choice(("FILE0", "OTHER", None)), _id(pick.choice(alive))),
            )
        elif roll < 0.96:
            await db.execute(
                "DELETE FROM workbench_decision_subjects WHERE decision_id = ? AND subject_id = ?",
                (_id(pick.choice(alive)), f"file{pick.randrange(6)}"),
            )
        else:
            await db.execute(
                "UPDATE OR IGNORE workbench_decision_subjects SET subject_id = ?"
                " WHERE decision_id = ?",
                (f"file{pick.randrange(6)}", _id(pick.choice(alive))),
            )
        assert await _exact(db), f"step {step}"
    # Every press here began after the totals did, so each is whole and was checked whole.
    assert await _owed(db) == 0


async def test_totals_lost_while_their_triggers_stand_are_summed_again(record: Database) -> None:
    db = record
    from sift.kernel.access.history_presses import keep_presses

    for n in range(3):
        await _act(db, n, AT + n * 5_000)
    async with db.write() as connection:
        await connection.execute("DROP TABLE workbench_press_objects")
        await connection.execute("DROP TABLE workbench_press_subjects")
        await keep_presses(connection)
    assert await _presses(db) == 3 and await _exact(db)


async def test_a_record_summed_whole_moves_no_press_a_row_at_a_time(record: Database) -> None:
    """After an update that makes a press trigger again. Each row going and coming moved its press's
    own totals, which are owed whole at the end: a million acts held the start for that."""
    from sift.kernel.access.history_held_presses import HELD_DROPS
    from sift.kernel.access.history_presses import keep_presses

    for n in range(40):
        await _act(record, n, AT + n * 5_000)
    ran: list[str] = []
    async with record.write() as connection:
        # What Hidden holds back is kept by triggers a library of 0.2.8 does not have yet.
        for statement in (*HELD_DROPS, "DROP TRIGGER workbench_press_goes"):
            await connection.execute(statement)
        # Said once for the statement, and once more for each trigger it runs.
        await connection.set_trace_callback(ran.append)
        try:
            await keep_presses(connection)
        finally:
            await connection.set_trace_callback(None)  # type: ignore[arg-type]
    for table in ("workbench_press_objects", "workbench_press_subjects"):
        for did in ("DELETE FROM", "INSERT INTO"):
            assert [" ".join(one.split()[:3]) for one in ran].count(f"{did} {table}") == 1, table
    assert await _owed(record) == await _presses(record) == 40
    await fill_owed(record)
    assert not await _owed(record) and await _exact(record)
    # And the triggers are back: the next act moves its press.
    await _act(record, 41, AT + 41 * 5_000)
    assert await _presses(record) == 41 and not await _owed(record) and await _exact(record)


async def test_owed_totals_are_found_from_what_is_owed_never_by_a_walk(record: Database) -> None:
    from sift.kernel.access.history_press_totals import SUM_OWED

    db = record
    for n in range(3):
        await _act(db, n, AT + n * 5_000)
    walked, sought = [], []
    for statement in SUM_OWED:
        if "workbench_press_" in statement:
            asked = "EXPLAIN QUERY PLAN " + statement
            # A module constant, explained: nothing from run time.
            # nosemgrep: sift-no-string-built-sql
            plan = await db.fetch_all(asked)
            walked += [
                str(row["detail"]) for row in plan if "SCAN workbench_press_" in str(row["detail"])
            ]
            sought += [str(row["detail"]) for row in plan if str(row["detail"])[:9] == "SEARCH d "]
    assert walked == []
    # By its press: a thing's acts are sought in the presses owed, never in every press it is in.
    assert len(sought) == 2 and all("ix_workbench_press (press_id=?)" in one for one in sought)
    # A start with nothing owed sums nothing again, and the totals stand.
    from sift.kernel.access.history_presses import keep_presses

    async with db.write() as connection:
        await keep_presses(connection)
    assert await _presses(db) == 3 and await _exact(db)


#: Two halves of one press with a gap between them, each file and person in both.
HALVES = """
WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 2 * :half - 1)
INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,
       actor_kind, actor_id, object_kind, object_id)
SELECT :verb || i, 'faces', '', '', '{}', :at + (i / :half) * 100, :verb,
       'sift', 'tagger', 'person', 'p' || (i % :half) FROM n
"""
ON_FILES = """
INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)
SELECT id, 'asset', object_id FROM workbench_decisions WHERE verb = ?
"""


async def test_a_press_parted_costs_its_acts_and_never_their_square(record: Database) -> None:
    """Everything the later half leaves behind is owed: the press is walked once for all of it."""
    db = record
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    async def cost(half: int, verb: str) -> int:
        nonlocal steps
        await db.execute(HALVES, {"half": half, "verb": verb, "at": AT})
        await db.execute(ON_FILES, (verb,))
        bridge = f"{verb}0"
        moved = "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?"
        await db.execute(moved, (AT + 50, bridge))
        joined = await _presses(db)
        writer: Any = db._require_writer()
        steps = 0
        await writer.set_progress_handler(step, 100)
        try:
            await db.execute(moved, (AT, bridge))
        finally:
            await writer.set_progress_handler(None, 1)
        assert await _presses(db) == joined + 1 and await _exact(db)
        return steps

    few, many = await cost(60, "filed"), await cost(600, "named")

    assert many < few * 15, f"{few} hundred steps for halves of 60, {many} for halves of 600"
