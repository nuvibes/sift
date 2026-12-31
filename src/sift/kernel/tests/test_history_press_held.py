# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History with Hidden shut: a folded line read from its press's stored totals less what the
admin's Hidden holds back is the line the walk of its acts gives, after every write that can hide or
show an act's subject; it costs what is held back and not the press; a guest reads none of it."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    history_feed,
    history_feed_pages,
    history_held,
    visibility_refill,
)
from sift.kernel.access.history_events import _FILTERED, DEFAULT_LIMIT, NOTHING_HIDDEN
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.access.history_held_differences import held_differences
from sift.kernel.access.history_press_totals import totals_differences
from sift.kernel.access.viewer import Role, Viewer
from sift.kernel.db import Database, statement_budget
from sift.kernel.db_readers import StatementRun
from sift.kernel.sql_splice import splice
from sift.testing.steps import Counted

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


async def _walked(
    db: Database, viewer: Viewer, kind: str | None = None
) -> list[tuple[object, ...]]:
    with pytest.MonkeyPatch.context() as patch:

        async def none(*_args: object, near: object = None) -> dict[str, object]:
            return {}

        patch.setattr(history_feed, "_stored", none)
        return [_line(one) for one in (await presses_recent(db, viewer, kind=kind))[0]]


_SHOWN_PRESSES = splice(
    "SELECT COUNT(DISTINCT d.press_id) AS n FROM workbench_decisions d"
    " WHERE d.press_id IS NOT NULL {{NOTHING_HIDDEN}} {{FILTERED}}",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)
KINDS = (None, "asset", "person", "tag", "folder")


async def _shown(db: Database, viewer: Viewer, kind: str | None) -> int:
    """How many presses the feed holds, every act of the record asked of the vault."""
    values = {"viewer": viewer.id, "reveal": int(viewer.show_hidden), "admin": 1, "kind": kind}
    row = await db.fetch_one(
        _SHOWN_PRESSES, {**values, "verb": None, "decisions": 0, "ledger": "ledger"}
    )
    assert row is not None
    return int(row["n"])


def _nothing_kept(patch: pytest.MonkeyPatch) -> None:
    """The page read from what Hidden holds itself, as while a file is still to be counted."""
    for narrowed in ("", "_KIND"):
        patch.setattr(history_feed_pages, f"_KEPT{narrowed}_PAGE", "SELECT 0 AS total WHERE 0")
        patch.setattr(history_feed_pages, f"_KEPT{narrowed}_TOTAL", "SELECT NULL AS total")


async def _same_as_walked(db: Database) -> None:
    """The page read each way, whichever its size would choose, and narrowed to each kind, verb and
    to receipts alone."""
    assert await totals_differences(db) == []
    assert await held_differences(db) == []
    for viewer in (ADMIN, replace(ADMIN, show_hidden=True)):
        kept = {kind: await presses_recent(db, viewer, kind=kind) for kind in KINDS}
        for narrowed in (
            {"verb": "filed"}, {"verb": "linked"}, {"decisions": True}, {"offset": 1, "limit": 1},
            {"kind": "asset", "verb": "filed"}, {"kind": "person", "decisions": True}
        ):  # fmt: skip
            read = await presses_recent(db, viewer, **narrowed)
            with pytest.MonkeyPatch.context() as patch:
                _nothing_kept(patch)
                assert await presses_recent(db, viewer, **narrowed) == read
        for closings in (False, True):
            with pytest.MonkeyPatch.context() as patch:
                _nothing_kept(patch)

                async def asked(*_args: object, answer: bool = closings) -> bool:
                    return answer

                patch.setattr(history_feed_pages, "_asked_of_closings", asked)
                patch.setattr(history_held, "ACTS_A_FILE", 10_000 if closings else -1)
                patch.setattr(history_held, "ACTS_A_THING", 10_000 if closings else -1)
                for kind in KINDS:
                    lines, total = await presses_recent(db, viewer, kind=kind)
                    way = (viewer.show_hidden, closings, kind)
                    assert (lines, total) == kept[kind], way
                    assert total == len(lines) == await _shown(db, viewer, kind), way
                    assert [_line(one) for one in lines] == await _walked(db, viewer, kind), way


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


#: Presses of one act, each held back in one way alone, and one that is not: what each was done
#: with, and what it was about.
HELD_ONE_WAY: dict[str, tuple[str | None, tuple[tuple[str, str], ...]]] = {
    "nothing held": ("p1", (("asset", "a0001"),)),
    "done with a person in Hidden": ("p4", ()),
    "about a person in Hidden": (None, (("person", "p4"),)),
    "about a file in Hidden": (None, (("asset", "a0010"),)),
    "about two files, the second in Hidden": (None, (("asset", "a0002"), ("asset", "a0010"))),
    "about a folder no longer there": (None, (("folder", "gone"),)),
    "of a person merged away": ("p1", ()),
}


async def test_a_press_held_back_in_one_way_alone_is_off_the_page(record: Database) -> None:
    async with record.write() as connection:
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('r1', 'Shelf', '/library/shelf', 0)"
        )
        for n, (person, about) in enumerate(HELD_ONE_WAY.values()):
            await connection.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id)"
                " VALUES (?, 'faces', '', '', '{}', ?, 'filed', 'sift', 'tagger', ?, ?)",
                (_id(n), AT + n * 9_000, person and "person", person),
            )
            for kind, thing in about:
                await connection.execute(
                    "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                    " VALUES (?, ?, ?)",
                    (_id(n), kind, thing),
                )
    assert (await presses_recent(record, ADMIN))[1] == len(HELD_ONE_WAY)
    ways = list(HELD_ONE_WAY)
    merged = _id(ways.index("of a person merged away"))
    two_files = _id(ways.index("about two files, the second in Hidden"))
    for held, bound in (
        ("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = 'a0010'", ()),
        (
            "INSERT INTO person_user_state (person_id, user_id, hidden, updated_at)"
            " VALUES ('p4', ?, 1, 0)",
            (ADMIN.id,),
        ),
        (
            "INSERT INTO gone_from_hidden (user_id, kind, thing_id) VALUES (?, 'folder', 'gone')",
            (ADMIN.id,),
        ),
        (
            "INSERT INTO gone_from_hidden (user_id, kind, thing_id) VALUES (?, 'person', 'p9')",
            (ADMIN.id,),
        ),
        (
            "INSERT INTO merged_lines (kind, thing_id, decision_id) VALUES ('person', 'p9', ?)",
            (merged,),
        ),
    ):
        await record.execute(held, bound)
        await _same_as_walked(record)
    ((line,), total) = await presses_recent(record, ADMIN)
    assert (total, line.event.id) == (1, _id(0))
    # A press on many files is shown while any of them may be.
    await record.execute("UPDATE workbench_decisions SET touched = 2 WHERE id = ?", (two_files,))
    await _same_as_walked(record)
    assert (await presses_recent(record, ADMIN))[1] == 2


@pytest.mark.parametrize("filing", [False, True])
async def test_the_way_a_page_is_read_is_the_one_that_costs_less(
    record: Database, filing: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The closings where Hidden holds more files than there are presses, or while a filing of the
    admin's may leave one of its files without a row; what Hidden holds everywhere else."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    if not filing:
        _nothing_kept(monkeypatch)
    for n in range(4):
        await _press(record, 1, first=n, at=AT + n * 9_000)
    if filing:
        await record.execute(
            "INSERT INTO visibility_filing (user_id, object_type, object_id, after)"
            " VALUES (?, 'global', '', '')",
            (ADMIN.id,),
        )
    for files, closings in ((4, False), (5, True)):
        await record.execute(
            "UPDATE viewer_assets SET concealed = (asset_id < ?)", (f"a{files:04d}",)
        )
        await _same_as_walked(record)
        _steps_taken, statements = await _steps(record, ADMIN)
        asked = any("maybe_held" in sql for sql in statements)
        assert asked is (closings or filing), files
        assert any("pressed AS" in sql for sql in statements) is not asked


async def _cost(db: Database, holding: str, kind: str | None = None) -> int:
    """The engine steps of the page's one statement holding `holding`."""
    counted = Counted(db.path)
    try:
        await presses_recent(cast(Database, counted), ADMIN, kind=kind)
        (cost,) = (
            steps
            for steps, text in zip(counted.each, counted.texts, strict=True)
            if holding in text
        )
        return cost
    finally:
        counted.connection.close()


async def test_what_hidden_holds_is_sought_and_not_walked_for_each_press(
    record: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every press is asked whether a thing it names is in Hidden: each by a seek."""
    _nothing_kept(monkeypatch)
    for n in range(60):
        await _press(record, 1, first=n, at=AT + n * 9_000)
    await record.execute("UPDATE viewer_assets SET concealed = (asset_id > 'a0200')")
    await record.execute("DELETE FROM workbench_decision_subjects WHERE kind = 'asset'")
    few = await _cost(record, "maybe_held")
    await record.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id)"
        " SELECT ?, 'tag', 'gone ' || id FROM assets",
        (ADMIN.id,),
    )
    many = await _cost(record, "maybe_held")
    assert few < many < few + 200 * FILES, (few, many)


@pytest.mark.parametrize("closings", [False, True])
async def test_a_kind_costs_its_presses_and_never_their_acts(
    record: Database, closings: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def asked(*_args: object) -> bool:
        return closings

    monkeypatch.setattr(history_feed_pages, "_asked_of_closings", asked)
    _nothing_kept(monkeypatch)

    async def steps(acts: int) -> int:
        await record.execute("DELETE FROM workbench_decisions")
        await _press(record, acts)
        return await _cost(record, "hits AS" if closings else "unshown AS", "person")

    small, large = await steps(300), await steps(1_200)
    assert 0 < large <= small * 1.1, (small, large)


async def test_a_kind_asks_the_vault_only_of_presses_hidden_holds_an_act_of(
    record: Database,
) -> None:
    """A press in sight costs its place in the count, and one act in Hidden is still off the page."""
    await record.execute("UPDATE viewer_assets SET concealed = 1 WHERE asset_id = 'a0010'")

    async def steps(first: int, presses: int) -> int:
        for n in range(first, presses):
            await _press(record, 1, first=n, at=AT + n * 9_000)
        assert (await presses_recent(record, ADMIN, kind="person"))[1] == presses - 1
        return await _page_steps(record, "person", limit=10)

    few, many = await steps(0, 60), await steps(60, 180)
    assert 0 < many - few < 60 * 120, (few, many)


async def _page_steps(db: Database, kind: str | None, *, limit: int = DEFAULT_LIMIT) -> int:
    """The engine steps of every statement of one page."""
    counted = Counted(db.path)
    try:
        await presses_recent(cast(Database, counted), ADMIN, kind=kind, limit=limit)
        return sum(counted.each)
    finally:
        counted.connection.close()


@pytest.mark.parametrize("kind", [None, "tag"])
async def test_a_long_press_partly_in_hidden_costs_its_acts_once(
    record: Database, kind: str | None
) -> None:
    """Every thing it was done with has an act in sight and one held back: each is read again from
    one walk of the press, never a walk of the press for each."""

    async def steps(acts: int) -> int:
        await record.execute("DELETE FROM workbench_decisions")
        async with record.write() as connection:
            await connection.executemany(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id, object_kind, object_id, object_name)"
                " VALUES (?1, 'faces', '', '', '{}', ?2, 'filed', 'sift', 'tagger', 'person',"
                " 'q' || ?3, 'Wren ' || ?3)",
                [(_id(n), AT + n, n % (acts // 2)) for n in range(acts)],
            )
            await connection.executemany(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?1, 'tag', ?2, 'Dusk')",
                [(_id(n), "t0" if n < acts // 2 else "t1") for n in range(acts)],
            )
        return await _page_steps(record, kind)

    await record.execute(
        "INSERT INTO tag_user_state (tag_id, user_id, hidden, updated_at) VALUES ('t0', ?, 1, 0)",
        (ADMIN.id,),
    )
    few, many = await steps(400), await steps(1_600)
    assert 0 < few < many < few * 6, (few, many)
    ((line,), _total) = await presses_recent(record, ADMIN, kind=kind)
    assert [_line(line)] == await _walked(record, ADMIN, kind)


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
    # Only the page looks there, for which presses to ask the vault of; no line's count or name.
    stored = [sql for sql in statements if "workbench_press_" in sql]
    assert stored and all("workbench_seen_presses" in sql for sql in stored)
    # Its twin: the same record with every stored total wrong.
    await record.execute("UPDATE workbench_press_totals SET acts = acts + 7, kinds = '{}'")
    await record.execute("UPDATE workbench_press_objects SET acts = acts + 7, name = 'other'")
    assert (await _steps(record, guest))[0] == steps
    assert [_line(one) for one in (await presses_recent(record, guest))[0]] == lines
