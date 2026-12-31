# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folded line read from its press's own totals: the same line the walk of its acts gives, at a
cost that does not grow with the press, and the totals of a record that had none summed a page per
write behind the start."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import history_feed
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.access.history_press_totals import (
    TOTALS_DROPS,
    fill_owed,
    fill_page,
    totals_differences,
)
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database, statement_budget
from sift.kernel.db_readers import StatementRun

pytestmark = pytest.mark.anyio

AT = 1_700_000_000
ADMIN = Viewer(id="01HX000000000000000000ADMN", role=Role.ADMIN, show_hidden=True)


@pytest.fixture
async def record(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    # The admin reading: a file that went is said to a User the record knows.
    await temp_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'keeper', 'x', 'admin', 0)",
        (ADMIN.id,),
    )
    return temp_db


def _id(n: int) -> str:
    return f"01HX{n:022d}"


async def _press(db: Database, first: int, acts: int, *, at: int = AT) -> None:
    """`acts` filings by one task a second apart, one press: each on one of 150 people, about two
    files (gone from the library, so an admin is told of them) and a tag."""
    async with db.write() as connection:
        for n in range(first, first + acts):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
                " VALUES (?, 'faces', '', '', '{}', ?, 'filed', 'sift', 'tagger', 'person', ?, ?)",
                (_id(n), at + n - first, f"p{n % 150:03d}", f"person {n % 150}"),
            )
            for kind, subject in (
                ("asset", f"f{n:05d}"),
                ("asset", f"f{n // 2:05d}x"),
                ("tag", f"t{n % 3}"),
            ):
                await connection.execute(
                    "INSERT OR IGNORE INTO workbench_decision_subjects"
                    " (decision_id, kind, subject_id, name) VALUES (?, ?, ?, ?)",
                    (_id(n), kind, subject, subject.upper()),
                )


def _line(press: Press) -> tuple[object, ...]:
    return (
        press.event.id,
        press.folded,
        press.objects,
        press.subjects,
        press.untold,
        press.standing,
        press.objects_total,
        dict(press.subject_counts),
        press.first_files,
    )


async def test_a_line_read_from_its_totals_is_the_line_its_acts_give(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _press(record, 0, 260)
    await _press(record, 1_000, 40, at=AT + 10_000)
    assert await totals_differences(record) == []
    walked = await _walked(record, monkeypatch)
    stored, total = await presses_recent(record, ADMIN)
    assert walked == [] and total == 2
    # Hidden shut with nothing hidden: the same lines, read from the totals too.
    lines, _total = await presses_recent(record, replace(ADMIN, show_hidden=False))
    assert walked == []
    assert [_line(one) for one in stored] == [_line(one) for one in lines]
    assert [_line(one) for one in lines] == await _walk_of(
        record, replace(ADMIN, show_hidden=False)
    )
    big = stored[1]
    assert (big.folded, big.objects_total, len(big.objects)) == (260, 150, 100)
    assert dict(big.subject_counts) == {"asset": 390, "tag": 3}
    assert len(big.first_files) == 100 and [one.kind for one in big.subjects] == ["tag"] * 3


async def test_a_line_costs_its_pages_and_never_the_things_it_names(record: Database) -> None:
    async def steps(acts: int) -> int:
        await record.execute("DELETE FROM workbench_decisions")
        await _press(record, 0, acts)
        heard: list[StatementRun] = []
        budget = statement_budget()
        budget.heard = heard
        # Only a connection opened while the budget hears counts its steps.
        counted = Database(record.path, readers=1)
        try:
            await counted.connect()
            await presses_recent(counted, ADMIN)
        finally:
            budget.heard = None
            await counted.close()
        return sum(run.steps for run in heard)

    small, large = await steps(300), await steps(1_200)
    assert 0 < large <= small * 1.1, (small, large)


async def test_a_record_at_version_twenty_one_owes_every_press_and_sums_them_a_page_at_a_time(
    record: Database,
) -> None:
    from sift.slices.workbench.schema import initialize_workbench

    for first in range(0, 500, 100):
        await _press(record, first, 3, at=AT + first * 1_000)
    async with record.write() as connection:
        for statement in TOTALS_DROPS:
            if statement.startswith("DROP TRIGGER workbench_press_totals_"):
                await connection.execute(statement)
        await connection.execute("DROP TABLE workbench_press_totals")
        await initialize_workbench(connection, 21)
    owed = await record.fetch_one(
        "SELECT COUNT(*) AS n FROM workbench_press_totals WHERE whole = 0"
    )
    assert owed is not None and owed["n"] == 5
    # A page, then a stop: what is left is taken up where it was.
    async with record.write() as connection:
        assert await fill_page(connection, 2) == 2
    await _press(record, 9_000, 2, at=AT + 9_000_000)
    assert await totals_differences(record) == []
    await fill_owed(record)
    left = await record.fetch_one(
        "SELECT COUNT(*) AS n FROM workbench_press_totals WHERE whole = 0"
    )
    assert left is not None and left["n"] == 0
    assert await totals_differences(record) == []


def test_a_line_lists_at_most_a_page_of_each_kind_and_its_files_by_id_when_paged() -> None:
    """A flood of one kind cannot crowd out another; files past a page are paged by id instead."""
    from sift.kernel.access.history_events import FEED_FOLD_SHOWN, Thing
    from sift.kernel.access.history_feed import FoldedThing, _Held

    files = [(AT + n, f"{n:04d}", Thing(kind="asset", id=f"f{999 - n:03d}")) for n in range(105)]
    tags = [(AT, "0000", Thing(kind="tag", id="t"))]
    people = [FoldedThing(kind="person", id=f"p{n:03d}", name=None, acts=n % 7) for n in range(120)]
    line = _Held(objects=people, subjects=[*files, *tags]).shaped()
    assert [one.id for one in line.subjects] == ["t"]
    assert [one.id for one in line.first_files] == [f"f{n:03d}" for n in range(895, 995)]
    assert dict(line.subject_counts) == {"asset": 105, "tag": 1}
    assert (line.objects_total, len(line.objects), line.objects[0].acts) == (
        120,
        FEED_FOLD_SHOWN,
        6,
    )
    # A small press lists every thing, newest first.
    small = _Held(subjects=files[:3]).shaped()
    assert [one.id for one in small.subjects] == [
        "f997",
        "f998",
        "f999",
    ] and small.first_files == ()


async def _walked(record: Database, monkeypatch: pytest.MonkeyPatch) -> list[object]:
    walked: list[object] = []
    walk = history_feed._held

    async def counted(
        database: Database, values: dict[str, object], spans: Sequence[list[object]]
    ) -> Mapping[str, object]:
        walked.extend(spans)
        return await walk(database, values, spans)

    monkeypatch.setattr(history_feed, "_held", counted)
    return walked


async def _walk_of(record: Database, viewer: Viewer) -> list[tuple[object, ...]]:
    """The lines as the walk of each press's acts gives them, read with no stored totals."""
    with pytest.MonkeyPatch.context() as patch:

        async def none(*_args: object, **_named: object) -> dict[str, object]:
            return {}

        patch.setattr(history_feed, "_stored", none)
        return [_line(one) for one in (await presses_recent(record, viewer))[0]]


async def test_a_line_is_walked_only_where_its_totals_are_not_yet_its_own(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owed: walked. Naming a file with no place, or read while a filing of this admin's is under
    way: read from the totals less what is held back, and the line the walk gives."""
    walked = await _walked(record, monkeypatch)
    assert await presses_recent(record, ADMIN) == ([], 0)
    await _press(record, 0, 3)
    await _press(record, 100, 1, at=AT + 50_000)
    stored, _total = await presses_recent(record, ADMIN)
    assert len(walked) == 0 and [one.folded for one in stored] == [1, 3]
    await record.execute("UPDATE workbench_press_totals SET whole = 0")
    assert [_line(one) for one in (await presses_recent(record, ADMIN))[0]] == [
        _line(one) for one in stored
    ]
    assert len(walked) == 1
    await record.execute("UPDATE workbench_press_totals SET whole = 1")

    # A file with no place, named by the press: an admin is told of it as of one that went, so
    # its act stays in the line.
    await record.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES ('f00001', 'digest-f00001', 1, 'video', 0)"
    )
    for viewer in (ADMIN, replace(ADMIN, show_hidden=False)):
        lines = [_line(one) for one in (await presses_recent(record, viewer))[0]]
        assert len(walked) == 1
        assert lines == await _walk_of(record, viewer)
        assert lines[1][1] == 3
        del walked[1:]
    await record.execute("DELETE FROM assets WHERE id = 'f00001'")
    await presses_recent(record, ADMIN)
    assert len(walked) == 1

    # A filing of this admin's under way, with a file it has not reached.
    await record.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES ('elsewhere', 'digest-elsewhere', 1, 'video', 0)"
    )
    await record.execute(
        "INSERT INTO visibility_filing (user_id, object_type, object_id, after)"
        " VALUES (?, 'root', 'r', '')",
        (ADMIN.id,),
    )
    lines = [_line(one) for one in (await presses_recent(record, ADMIN))[0]]
    assert len(walked) == 1
    assert lines == await _walk_of(record, ADMIN)


async def test_the_sum_behind_the_start_paces_its_pages_and_stops_without_harm(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.access import history_press_totals as totals

    # A record with no presses' totals at all (no record of acts) owes nothing.
    assert not await totals.presses_owed(temp_db)
    await temp_db.initialize_schema()
    record = temp_db
    assert not await totals.presses_owed(record)
    async with record.write() as connection:
        assert await fill_page(connection, 10) == 0
    for first in range(25):
        await _press(record, first * 10, 1, at=AT + first * 10_000)
    await record.execute("UPDATE workbench_press_totals SET whole = 0, acts = 0, kinds = '{}'")
    assert await totals.presses_owed(record)

    async def broken(connection: object, limit: int) -> int:
        raise OSError("the disk went away")

    monkeypatch.setattr(totals, "fill_page", broken)
    await fill_owed(record)
    assert await totals.presses_owed(record)
    monkeypatch.undo()
    # More than the first page: paced over several writes, and whole after.
    await fill_owed(record)
    assert not await totals.presses_owed(record)
    assert await totals_differences(record) == []
