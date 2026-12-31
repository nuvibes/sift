# SPDX-License-Identifier: AGPL-3.0-or-later
"""A merge re-points the stores that name the one going by a kind word, where each store is there.

A store a feature keeps is absent from a process that never registered the feature, and a merge
there must pass it over rather than fail on a table that is not there. What each act was of before
is kept as it is re-pointed, and read once off History for the merges done before that.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

# Imported for its side effect: registering the record's tables, so a kernel database has them.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    Role,
    Viewer,
    history_held_presses,
    history_seen_presses,
    merge_pages,
)
from sift.kernel.access.history_events import events_of_entity, events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_press_totals import totals_differences
from sift.kernel.access.merged import FOLLOWS, acts_of, follow, follow_page, initialize
from sift.kernel.db import Database
from sift.kernel.db_writer import TIMED_WRITES, PagePacer
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user
from sift.testing.no_record import without_the_record
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

AT = 1_700_000_000
KEPT = "01HX0000000000000000000701"
GONE = "01HX0000000000000000000703"
TAGGED = "01HX0000000000000000000710"


async def person(database: Database, person_id: str, name: str) -> None:
    await database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, ?)",
        (person_id, name, sort_key(name), AT),
    )


async def event(database: Database, decision_id: str, verb: str, subject: str) -> None:
    """One act on the record about one person, naming nobody."""
    await database.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb)"
        " VALUES (?, 'ledger', 't', '', '{}', ?, ?)",
        (decision_id, AT, verb),
    )
    await database.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'person', ?)",
        (decision_id, subject),
    )


async def test_a_store_that_is_not_there_is_passed_over(temp_db: Database, access: object) -> None:
    await person(temp_db, KEPT, "Jane Roe")
    await event(temp_db, TAGGED, "tagged", GONE)
    # A store a slice keeps, and a process that never registered the slice has no such table.
    assert "stash_box_undecided" in {table for table, _ in FOLLOWS}
    await temp_db.execute("DROP TABLE IF EXISTS stash_box_undecided")

    async with temp_db.write() as connection:
        await follow(connection, kind="person", losing=GONE, keeping=KEPT, name="Neve Alder")

    moved = await temp_db.fetch_all(
        "SELECT subject_id, name FROM workbench_decision_subjects WHERE decision_id = ?",
        (TAGGED,),
    )
    # The id follows the survivor, and a row that wrote no name is given the name of the one going.
    assert [(row["subject_id"], row["name"]) for row in moved] == [(KEPT, "Neve Alder")]


KEPT_LINES = "SELECT thing_id, decision_id FROM merged_lines WHERE kind = ?"
HIDDEN = "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known) VALUES (?, ?, ?, ?)"
NAMELESS = "UPDATE workbench_decision_subjects SET name = NULL WHERE decision_id = ?"
#: What a start finds of a library whose merges were done before this was kept.
BACK_BEFORE_IT = (
    "DROP TABLE merged_lines",
    "DELETE FROM schema_version WHERE component = 'merged_lines'",
)
CREATED = {
    "person": "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
    "site": "INSERT INTO sites (id, name) VALUES (?, ?)",
}
RENAMED = {
    "person": "UPDATE people SET name = ? WHERE id = ?",
    "site": "UPDATE sites SET name = ? WHERE id = ?",
}
SETTING = Subject(kind="setting", id="scan", name=None)
GONE_NOW = {"person": "DELETE FROM people WHERE id = ?", "site": "DELETE FROM sites WHERE id = ?"}


class Record:
    """People or Sites in one library, each act on them, and what an admin is told."""

    def __init__(self, db: Database, admin: Viewer, kind: str) -> None:
        self.db, self.admin, self.kind = db, admin, kind

    async def create(self, name: str) -> str:
        await self.db.execute(CREATED[self.kind], (key := new_id(), name))
        return key

    async def act(self, thing: str, name: str, *, done_with: bool = False) -> str:
        """One act about the thing, or done with it."""
        this = {"kind": self.kind, "id": thing, "name": name}
        async with self.db.write() as connection:
            return str(
                await record_event(
                    connection,
                    actor=Actor.user(self.admin.id),
                    verb="edited",
                    subject=SETTING if done_with else Subject(**this),  # type: ignore[arg-type]
                    object=Object(**this) if done_with else None,  # type: ignore[arg-type]
                )
            )

    async def merge(self, going: str, name: str, into: str, kept: str) -> None:
        async with self.db.write() as connection:
            await follow(connection, kind=self.kind, losing=going, keeping=into, name=name)
            await connection.execute(GONE_NOW[self.kind], (going,))
            await record_event(
                connection,
                actor=Actor.user(self.admin.id),
                verb="merged",
                subject=Subject(kind=self.kind, id=going, name=name),  # type: ignore[arg-type]
                object=Object(kind=self.kind, id=into, name=kept),  # type: ignore[arg-type]
            )

    async def as_an_older_library(self) -> None:
        for statement in BACK_BEFORE_IT:
            await self.db.execute(statement)
        await self.db.initialize_schema()

    async def kept(self) -> set[tuple[str, str]]:
        return {(str(r[0]), str(r[1])) for r in await self.db.fetch_all(KEPT_LINES, (self.kind,))}

    async def told(self, viewer: Viewer | None = None) -> set[str]:
        asking = viewer or self.admin
        lines, total = await presses_recent(self.db, asking)
        assert len(lines) == total, "the count is of the lines shown"
        return {one.id for one in await events_recent(self.db, asking, limit=100)}


@pytest.fixture(params=["person", "site"])
async def record(temp_db: Database, access: object, request: pytest.FixtureRequest) -> Record:
    admin = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    return Record(temp_db, admin, request.param)


@pytest.mark.parametrize("known", [1, 0])
@pytest.mark.parametrize("older", [False, True])
async def test_an_act_of_one_merged_away_is_held_from_whose_hidden_held_it(
    record: Record, older: bool, known: int
) -> None:
    """The same where the merge was done before this was kept, and where nobody can say whether it
    was in Hidden."""
    kept, gone = await record.create("Neve Arbor"), await record.create("Nadia Vance")
    about = await record.act(gone, "Nadia Vance")
    done_with = await record.act(gone, "Nadia Vance", done_with=True)
    own = {await record.act(kept, "Neve Arbor")}
    await record.merge(gone, "Nadia Vance", kept, "Neve Arbor")
    if older:
        await record.as_an_older_library()
    assert {act for _thing, act in await record.kept()} == {about, done_with}

    everything = await record.told()
    assert own | {about, done_with} < everything
    await record.db.execute(HIDDEN, (record.admin.id, record.kind, gone, known))
    assert await record.told() == own
    page = await events_of_entity(record.db, record.admin, record.kind, kept)  # type: ignore[arg-type]
    assert {one.id for one in page} == own
    assert await record.told(replace(record.admin, show_hidden=True)) == everything
    assert await record.told(await create_user(record.db, Role.ADMIN)) == everything
    # An act that goes takes what was kept of it.
    await record.db.execute("DELETE FROM workbench_decisions WHERE id = ?", (about,))
    assert await record.kept() == {(gone, done_with)}


async def test_an_older_act_whose_name_tells_nothing_is_held_with_the_one_that_went(
    record: Record,
) -> None:
    """History has who went into whom and both names then. A name neither of them has now may have
    been either's, so it is held; the kept one's name, then or now, is its own, and so is no name."""
    kept, gone = await record.create("Neve Arbor"), await record.create("Nadia Vance")
    unsure = await record.act(gone, "Jane Doe")
    own, unnamed = await record.act(kept, "Neve Arbor"), await record.act(kept, "Neve Arbor")
    await record.db.execute(NAMELESS, (unnamed,))
    await record.merge(gone, "Nadia Vance", kept, "Neve Arbor")
    await record.db.execute(RENAMED[record.kind], ("Mary Roe", kept))
    renamed = await record.act(kept, "Mary Roe")
    await record.as_an_older_library()
    assert await record.kept() == {(gone, unsure)}
    assert {own, unnamed, renamed} <= await record.told()


async def test_an_older_act_is_held_with_each_it_may_have_been_of(record: Record) -> None:
    """One merged into another that was merged in its turn: the first merge names the second."""
    last, middle = await record.create("Ada Byron"), await record.create("Neve Arbor")
    gone = await record.create("Nadia Vance")
    first, second = await record.act(gone, "Nadia Vance"), await record.act(middle, "Neve Arbor")
    third = await record.act(last, "Ada Byron")
    await record.merge(gone, "Nadia Vance", middle, "Neve Arbor")
    (merging,) = (await record.told()) - {first, second, third}
    await record.merge(middle, "Neve Arbor", last, "Ada Byron")
    followed = await record.kept()
    assert followed == {(gone, first), (middle, first), (middle, second), (middle, merging)}

    await record.as_an_older_library()
    assert await record.kept() == followed


async def test_two_of_one_name_merged_leave_no_act_known_to_be_the_kept_ones(
    temp_db: Database, access: object
) -> None:
    record = Record(temp_db, await create_user(temp_db, Role.ADMIN), "person")
    kept, gone = await record.create("Neve Arbor"), await record.create("Neve Arbor")
    acts = {await record.act(gone, "Neve Arbor"), await record.act(kept, "Neve Arbor")}
    await record.merge(gone, "Neve Arbor", kept, "Neve Arbor")
    await record.as_an_older_library()
    assert acts <= {act for _thing, act in await record.kept()}


async def test_a_page_costs_no_more_for_the_acts_of_merges_nobody_hid(record: Record) -> None:
    """What is held back is sought from what went from Hidden, never by walking what merges moved."""
    kept, gone = await record.create("Neve Arbor"), await record.create("Nadia Vance")
    await record.db.execute(HIDDEN, (record.admin.id, record.kind, gone, 1))
    act = await record.act(gone, "Nadia Vance")
    await record.act(kept, "Neve Arbor")
    await record.merge(gone, "Nadia Vance", kept, "Neve Arbor")

    async def steps() -> int:
        counted = Counted(record.db.path)
        await presses_recent(counted, record.admin)  # type: ignore[arg-type]
        return counted.steps

    few = await steps()
    await record.db.execute(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 2000)"
        " INSERT INTO merged_lines (kind, thing_id, decision_id) SELECT 'person', 'x' || i, ? FROM n",
        (act,),
    )
    assert await steps() < few + 200


#: Acts done with one thing, each far enough from the last to be a press of its own.
DONE_WITH = """
WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < :acts)
INSERT INTO workbench_decisions
    (id, queue, title, detail, payload, decided_at, verb, object_kind, object_id)
SELECT :thing || '-' || i, 'ledger', 't', '', '{}', :at + i * 1000000, 'linked', :kind, :thing
  FROM n
"""


async def test_a_page_of_a_merge_costs_the_same_however_many_acts_are_left(record: Record) -> None:
    """A page that walks every act of the one going to find its own holds each save longer the
    longer its History is."""
    kept, page = await record.create("Neve Arbor"), 20
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    async def cost(going: str) -> int:
        nonlocal steps
        async with record.db.write() as connection:
            writer: Any = connection
            steps = 0
            await writer.set_progress_handler(step, 1)
            try:
                moved = await follow_page(
                    connection, kind=record.kind, losing=going, keeping=kept, name=None, most=page
                )
            finally:
                await writer.set_progress_handler(None, 1)
        assert moved == page
        return steps

    going = {}
    for at, acts in enumerate((200, 2000)):
        going[acts] = await record.create(f"Nadia Vance {at}")
        bound = {"acts": acts + page, "thing": going[acts], "kind": record.kind, "at": at * 10**10}
        await record.db.execute(DONE_WITH, bound)
    # A statement prepared on the way is counted too, so a page of each comes first.
    for thing in going.values():
        await cost(thing)
    few, many = await cost(going[200]), await cost(going[2000])

    assert many < few * 1.02, f"{few} steps with 200 acts left, {many} with 2,000"


#: The files those acts were on, one each, as a press on many files records them.
ON_FILES = """
INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)
SELECT id, 'asset', 'file-' || id FROM workbench_decisions WHERE object_id = ?
"""
ONE_PRESS = DONE_WITH.replace("i * 1000000", "i")


async def test_a_merge_of_one_long_press_costs_its_acts_and_never_their_square(
    record: Record,
) -> None:
    """Each act that left a press had the press summed again, so ten times the acts cost a hundred."""
    kept = await record.create("Neve Arbor")
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    async def cost(acts: int, at: int) -> int:
        nonlocal steps
        going = await record.create(f"Nadia Vance {acts}")
        bound = {"acts": acts, "thing": going, "kind": record.kind, "at": at}
        # nosemgrep: sift-no-string-built-sql (a module constant with one word replaced)
        await record.db.execute(ONE_PRESS, bound)
        await record.db.execute(ON_FILES, (going,))
        writer: Any = record.db._require_writer()
        steps = 0
        await writer.set_progress_handler(step, 100)
        try:
            moved = 1
            while moved:
                async with record.db.write() as connection:
                    moved = await follow_page(
                        connection, kind=record.kind, losing=going, keeping=kept, name=None, most=50
                    )
        finally:
            await writer.set_progress_handler(None, 1)
        assert await acts_of(record.db, record.kind, going) == 0
        assert await totals_differences(record.db) == []
        return steps

    few, many = await cost(60, 0), await cost(600, 10**9)

    assert many < few * 15, f"{few} hundred steps with 60 acts, {many} with 600"


#: Acts of one press, each on a file and about the one going.
ABOUT = """
INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)
SELECT id, :kind, :thing, 'N' FROM workbench_decisions WHERE object_id = :tag ORDER BY decided_at
"""


async def test_a_page_of_a_merge_costs_the_same_however_long_the_press(
    record: Record, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that sums a whole press again holds each save longer the longer the press is."""
    # What the acts below leave owed is settled before a page is counted: in a task of its own, its
    # saves would be counted as the page's.
    behind = (history_seen_presses, history_held_presses)
    for kept_of in behind:
        monkeypatch.setattr(kept_of, "RUN_PAGES", False)
    kept, page = await record.create("Neve Arbor"), 20
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    async def cost(acts: int, at: int) -> int:
        nonlocal steps
        going, tag = await record.create(f"Nadia Vance {acts}"), f"tag{acts}"
        bound = {"acts": acts, "thing": tag, "kind": "tag", "at": at}
        # nosemgrep: sift-no-string-built-sql (a module constant with one word replaced)
        await record.db.execute(ONE_PRESS, bound)
        await record.db.execute(ABOUT, {"kind": record.kind, "thing": going, "tag": tag})
        for kept_of in behind:
            await kept_of.fill_owed(record.db)
        writer: Any = record.db._require_writer()
        most = 0
        for turn in range(3):
            steps = 0
            await writer.set_progress_handler(step, 1)
            try:
                async with record.db.write() as connection:
                    moved = await follow_page(
                        connection,
                        kind=record.kind,
                        losing=going,
                        keeping=kept,
                        name=None,
                        most=page,
                    )
            finally:
                await writer.set_progress_handler(None, 1)
            assert moved == page
            assert await totals_differences(record.db) == []
            # The first page also prepares its statements.
            most = max(most, steps if turn else 0)
        return most

    few, many = await cost(100, 0), await cost(1000, 10**9)

    assert many < few * 1.2, f"{few} steps in a press of 100 acts, {many} in one of 1,000"


async def test_a_library_that_keeps_no_record_has_no_act_to_move(
    temp_db: Database, access: object
) -> None:
    """The record is a feature's own table: without it a merge has nothing to page through, and
    the lines kept of merges start empty."""
    await without_the_record(temp_db)
    await temp_db.execute("DROP TABLE merged_lines")

    assert await acts_of(temp_db, "person", GONE) == 0
    async with temp_db.write() as connection:
        moved = await follow_page(
            connection, kind="person", losing=GONE, keeping=KEPT, name="Neve Alder", most=5
        )
        await initialize(connection, 0)
    assert moved == 0
    assert await temp_db.fetch_all("SELECT * FROM merged_lines") == []


@pytest.mark.parametrize(("held", "pauses"), [(0.0, 0), (0.04, 1)])
async def test_the_writer_is_left_free_after_a_page_only_where_the_page_held_it(
    monkeypatch: pytest.MonkeyPatch, held: float, pauses: int
) -> None:
    """A page whose writes held the writer for nothing is followed immediately by the next."""
    slept: list[float] = []
    moved: list[int] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    async def page(_size: int) -> int:
        timed = TIMED_WRITES.get()
        assert timed is not None
        timed.add(held * 1000)
        return 0 if moved else 3

    async def told(rows: int) -> None:
        moved.append(rows)

    monkeypatch.setattr(merge_pages, "asyncio", SimpleNamespace(sleep=sleep))
    pacer = PagePacer(5, most=10)
    await merge_pages.paced(pacer, page, told)

    assert moved == [3]
    assert slept == [pacer.pause] * pauses
    assert (pacer.pause > 0) == bool(pauses)
