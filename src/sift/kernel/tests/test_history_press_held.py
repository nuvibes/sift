# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History with Hidden shut: a folded line read from its press's stored totals less what the
admin's Hidden holds back is the line the walk of its acts gives, after every write that can hide or
show an act's subject; it costs what is held back and not the press; a guest reads none of it."""

from __future__ import annotations

from dataclasses import replace

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import history_feed
from sift.kernel.access.history_events import NOTHING_HIDDEN
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.access.history_press_totals import totals_differences
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database, statement_budget
from sift.kernel.db_readers import StatementRun
from sift.kernel.sql_splice import splice

pytestmark = pytest.mark.anyio

AT = 1_700_000_000
ADMIN = Viewer(id="01HX000000000000000000ADMN", role=Role.ADMIN, show_hidden=False)
FILES = 300


def _id(n: int) -> str:
    return f"01HX{n:022d}"


@pytest.fixture
async def record(temp_db: Database) -> Database:
    """An admin with a row of each of `FILES` files, five people and three tags."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO users (id, username, password_hash, role, created_at)"
            " VALUES (?, 'keeper', 'x', 'admin', 0)",
            (ADMIN.id,),
        )
        for n in range(FILES):
            await connection.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                " VALUES (?, ?, 1, 'video', 0)",
                (f"a{n:04d}", f"digest-{n}"),
            )
            await connection.execute(
                "INSERT OR IGNORE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
                (ADMIN.id, f"a{n:04d}"),
            )
        for n in range(5):
            await connection.execute(
                "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
                (f"p{n}", f"person {n}"),
            )
        for n in range(3):
            await connection.execute(
                "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (f"t{n}", f"tag {n}")
            )
    return temp_db


async def _press(db: Database, acts: int, *, first: int = 0, at: int = AT) -> None:
    """`acts` filings by one task a second apart: each done with one of five people, about a file
    of its own, a file it shares with the next act, a tag and the next person. Past `FILES` the
    files are gone from the library, which an admin is told of."""
    async with db.write() as connection:
        for n in range(first, first + acts):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
                " VALUES (?, 'faces', '', '', '{}', ?, 'filed', 'sift', 'tagger', 'person', ?, ?)",
                (_id(n), at + n - first, f"p{n % 5}", f"person {n % 5}"),
            )
            for kind, subject, name in (
                ("asset", f"a{n:04d}", f"A{n:04d}"),
                # Named apart by the two acts about it, the later one's name the larger.
                ("asset", f"a{n // 2 + 150:04d}", f"A{n // 2 + 150:04d} {n % 2}"),
                ("tag", f"t{n % 3}", f"T{n % 3}"),
                ("person", f"p{(n + 1) % 5}", f"P{(n + 1) % 5}"),
            ):
                await connection.execute(
                    "INSERT OR IGNORE INTO workbench_decision_subjects"
                    " (decision_id, kind, subject_id, name) VALUES (?, ?, ?, ?)",
                    (_id(n), kind, subject, name),
                )


async def _many_files(db: Database, first: int, at: int) -> None:
    """Two presses on many files, a minute apart: each shown while any file it names is."""
    async with db.write() as connection:
        for n, files in ((first, (0, 1, 2)), (first + 1, (3, 4))):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id, object_name, touched)"
                " VALUES (?, 'ledger', '', '', '{}', ?, 'linked', 'user', ?, 'tag', 't1', 'tag 1', ?)",
                (_id(n), at + n - first, ADMIN.id, len(files)),
            )
            for f in files:
                await connection.execute(
                    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                    " VALUES (?, 'asset', ?, NULL)",
                    (_id(n), f"a{f:04d}"),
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
        press.files,
    )


async def _walked(db: Database, viewer: Viewer) -> list[tuple[object, ...]]:
    with pytest.MonkeyPatch.context() as patch:

        async def none(*_args: object, near: object = None) -> dict[str, object]:
            return {}

        patch.setattr(history_feed, "_stored", none)
        return [_line(one) for one in (await presses_recent(db, viewer))[0]]


_SHOWN_PRESSES = splice(
    "SELECT COUNT(DISTINCT d.press_id) AS n FROM workbench_decisions d"
    " WHERE d.press_id IS NOT NULL {{NOTHING_HIDDEN}}",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)


async def _same_as_walked(db: Database) -> None:
    assert await totals_differences(db) == []
    for viewer in (ADMIN, replace(ADMIN, show_hidden=True)):
        stored, total = await presses_recent(db, viewer)
        assert [_line(one) for one in stored] == await _walked(db, viewer), viewer.show_hidden
        values = {"viewer": viewer.id, "reveal": int(viewer.show_hidden), "admin": 1}
        shown = await db.fetch_one(_SHOWN_PRESSES, values)
        assert shown is not None and total == shown["n"] == len(stored), viewer.show_hidden


async def test_every_write_that_hides_or_shows_leaves_the_line_the_walk_gives(
    record: Database,
) -> None:
    await _press(record, 260)
    await _many_files(record, 5_000, AT + 50_000)
    await _same_as_walked(record)
    movers = (
        # A file in Hidden, then the file the press's newest act was about.
        "UPDATE viewer_assets SET concealed = 1 WHERE asset_id = 'a0010'",
        "UPDATE viewer_assets SET concealed = 1 WHERE asset_id IN ('a0259', 'a0279')",
        # Every file one press on many files names, then one of them out again.
        "UPDATE viewer_assets SET concealed = 1 WHERE asset_id IN ('a0003', 'a0004')",
        "UPDATE viewer_assets SET concealed = 0 WHERE asset_id = 'a0004'",
        "UPDATE viewer_assets SET concealed = 0 WHERE asset_id = 'a0010'",
        # A person the acts are about, then one they were done with, then a tag, in Hidden.
        "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
        " VALUES ('p3', :admin, 1, 0)",
        "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
        " VALUES ('p0', :admin, 1, 0)",
        "INSERT INTO tag_user_state (tag_id, user_id, hidden, updated_at)"
        " VALUES ('t2', :admin, 1, 0)",
        "DELETE FROM person_user_state WHERE person_id = 'p3'",
        # Every file of a tag in Hidden: its counts cross.
        "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted, concealed)"
        " VALUES (:admin, 'tag', 't0', 4, 4)",
        # A file gone from the library, and one with no row of this admin's.
        "DELETE FROM assets WHERE id = 'a0020'",
        "DELETE FROM viewer_assets WHERE asset_id = 'a0030'",
        # The larger name a thing was done with carried only by acts held back.
        "UPDATE workbench_decisions SET object_name = 'zz' WHERE object_id = 'p3'"
        " AND id IN (SELECT decision_id FROM workbench_decision_subjects"
        " WHERE subject_id IN ('a0259', 'a0279'))",
    )
    for mover in movers:
        await record.execute(mover, {"admin": ADMIN.id} if ":admin" in mover else ())
        await _same_as_walked(record)
    # An act arriving about a file in Hidden, and a file in Hidden arriving on an older act.
    await _press(record, 2, first=260, at=AT + 260)
    await record.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE asset_id IN ('a0261', 'a0280')"
    )
    await _same_as_walked(record)
    await record.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES (?, 'asset', 'a0261', 'A0261')",
        (_id(100),),
    )
    await _same_as_walked(record)
    # Two tags of one moment, told apart by their latest act, which is held back; then a tag whose
    # newest moment is held back while its latest act by id is not.
    acts = (
        (9_000, AT + 300, ("a0290", "tx")),
        (262, AT + 300, ("a0291", "tx", "ty")),
        (9_001, AT + 5, ("a0293", "tz")),
        (263, AT + 301, ("a0292", "tz")),
    )
    async with record.write() as connection:
        for n, at, about in acts:
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
                " VALUES (?, 'faces', '', '', '{}', ?, 'filed', 'sift', 'tagger', 'person', 'p1',"
                " 'person 1')",
                (_id(n), at),
            )
            for subject in about:
                await connection.execute(
                    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                    " VALUES (?, ?, ?, ?)",
                    (
                        _id(n),
                        "asset" if subject.startswith("a") else "tag",
                        subject,
                        subject.upper(),
                    ),
                )
    await _same_as_walked(record)
    for file in ("a0290", "a0292"):
        await record.execute("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = ?", (file,))
        await _same_as_walked(record)


async def test_a_press_held_back_by_what_it_was_done_with_alone_is_off_the_page(
    record: Database,
) -> None:
    """Its acts name nothing in Hidden; the person they were done with is."""
    await _press(record, 3)
    await record.execute("DELETE FROM workbench_decision_subjects WHERE kind = 'person'")
    await _many_files(record, 5_000, AT + 50_000)
    await record.execute(
        "UPDATE workbench_decisions SET object_kind = 'person', object_id = 'p4'"
        " WHERE verb = 'linked'"
    )
    await record.execute(
        "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
        " VALUES ('p4', ?, 1, 0)",
        (ADMIN.id,),
    )
    lines, total = await presses_recent(record, ADMIN, limit=1)
    assert (len(lines), total) == (1, 1)
    await _same_as_walked(record)


async def test_a_folder_in_hidden_leaves_the_line_the_walk_gives(record: Database) -> None:
    """A press some acts of which name a folder: one there, one gone, and one said by its path."""
    folders = (("f0", None, "", "Shelf"), ("f1", "f0", "Low Tide", "Low Tide"))
    async with record.write() as connection:
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('r1', 'Shelf', '/library/shelf', 0)"
        )
        for one, parent, path, named in folders:
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, 'r1', ?, ?, ?)",
                (one, parent, path, named),
            )
    await _press(record, 40)
    for n, folder, name in ((5, "f1", None), (12, "f0", None), (39, "gone", "Low Tide/Slipway")):
        await record.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
            " VALUES (?, 'folder', ?, ?)",
            (_id(n), folder, name),
        )
    await record.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " actor_kind) VALUES (?, 'skipped', 'Brought back', '', ?, ?, 'decided', 'user')",
        (_id(9_100), '{"root_id": "r1", "rel_path": "Low Tide/a.mp4"}', AT + 90_000),
    )
    await _same_as_walked(record)
    assert len((await presses_recent(record, ADMIN))[0]) == 2
    hide = (
        "INSERT INTO {{KIND}}_user_state ({{KIND}}_id, user_id, hidden, updated_at)"
        " VALUES (?, ?, 1, 0)"
    )
    await record.execute(splice(hide, KIND="folder"), ("f1", ADMIN.id))
    await _same_as_walked(record)
    ((line,), total) = await presses_recent(record, ADMIN)
    assert (total, line.folded) == (1, 38)
    await record.execute(splice(hide, KIND="root"), ("r1", ADMIN.id))
    await _same_as_walked(record)
    assert (await presses_recent(record, ADMIN))[0][0].folded == 37


async def _steps(db: Database, viewer: Viewer) -> tuple[int, list[str]]:
    """What one page costs, on a connection opened while the budget hears, as only such counts."""
    heard: list[StatementRun] = []
    budget = statement_budget()
    budget.heard = heard
    counted = Database(db.path, readers=1)
    try:
        await counted.connect()
        await presses_recent(counted, viewer)
    finally:
        budget.heard = None
        await counted.close()
    assert heard and all(run.steps is not None for run in heard)
    return sum(run.steps for run in heard), [run.sql for run in heard]


async def test_a_line_with_hidden_shut_costs_what_is_held_back_and_never_its_press(
    record: Database,
) -> None:
    async def steps(acts: int) -> int:
        await record.execute("DELETE FROM workbench_decisions")
        await _press(record, acts)
        return (await _steps(record, ADMIN))[0]

    await record.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE asset_id IN ('a0010', 'a0011', 'a0012')"
    )
    small, large = await steps(300), await steps(1_200)
    assert 0 < large <= small * 1.1, (small, large)


async def test_a_guest_reads_no_stored_total_and_is_told_nothing_by_one(record: Database) -> None:
    guest = Viewer(id=ADMIN.id, role=Role.GUEST, show_hidden=False)
    await _press(record, 40)
    await record.execute("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = 'a0010'")
    steps, statements = await _steps(record, guest)
    lines = [_line(one) for one in (await presses_recent(record, guest))[0]]
    assert not any("workbench_press_" in sql for sql in statements)
    # Its twin: the same record with every stored total wrong.
    await record.execute("UPDATE workbench_press_totals SET acts = acts + 7, kinds = '{}'")
    await record.execute("UPDATE workbench_press_objects SET acts = acts + 7, name = 'other'")
    assert (await _steps(record, guest))[0] == steps
    assert [_line(one) for one in (await presses_recent(record, guest))[0]] == lines
