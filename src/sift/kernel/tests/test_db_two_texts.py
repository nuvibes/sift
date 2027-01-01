# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import db_two_texts
from sift.kernel.db import Database, StatementRun, point_read, statement_budget
from sift.kernel.db_judged import statement_name
from sift.kernel.db_two_texts import Choosing, read_before, texts_of, two_texts, with_it_empty
from sift.kernel.sql_splice import splice
from sift.testing.eventually import until

_READ = splice(
    "SELECT n FROM {{KEPT}} c",
    KEPT=two_texts("owing", "kept", "(SELECT n - (SELECT SUM(m) FROM owed) AS n FROM kept)"),
)
_SETTLED = splice(
    "UPDATE kept SET n = {{LEFT}}",
    LEFT=two_texts("owing", "n", "n - (SELECT SUM(m) FROM owed)"),
)
_MADE = (
    "CREATE TABLE kept (n INTEGER)",
    "INSERT INTO kept VALUES (10)",
    "CREATE TABLE owed (m INTEGER)",
    "CREATE TABLE owing (user_id TEXT)",
)
_LOST = "INSERT INTO owed VALUES (3); INSERT INTO owing VALUES ('one');"
_PAID = "UPDATE kept SET n = n - 3; DELETE FROM owed; DELETE FROM owing;"


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "library.sqlite3", readers=1)
    await database.connect()
    async with database.write() as connection:
        for statement in _MADE:
            await connection.execute(statement)
    try:
        yield database
    finally:
        await database.close()


def _in_memory() -> Choosing:
    held = sqlite3.connect(":memory:", factory=Choosing)
    for statement in _MADE:
        held.execute(statement)
    return held


async def _read_every_way(database: Database) -> set[int]:
    one = await database.fetch_one(_READ)
    assert one is not None
    found = {int(one["n"])}
    found |= {int(row["n"]) for row in await database.fetch_all(_READ)}
    found |= {int(row["n"]) for row in await database.sweep_all(_READ)}
    async with database.read() as reader:
        found |= {int(row[0]) for row in await reader.execute_fetchall(_READ)}
        async with reader.execute(_READ) as cursor:
            found |= {int(row[0]) async for row in cursor}
    async with database.write() as writer:
        found |= {int(row[0]) for row in await writer.execute_fetchall(_READ)}
    return found


async def test_every_way_into_the_library_reads_what_is_owed(library: Database) -> None:
    assert await _read_every_way(library) == {10}
    async with library.write() as connection:
        await connection.execute("INSERT INTO owed VALUES (3)")
        await connection.execute("INSERT INTO owing VALUES ('one')")
        [row] = await connection.execute_fetchall(_READ)
        assert row[0] == 7
    assert await _read_every_way(library) == {7}
    await library.execute("DELETE FROM owing")
    assert await _read_every_way(library) == {10}


async def test_a_loss_another_process_writes_is_read_at_once(library: Database) -> None:
    assert await _read_every_way(library) == {10}
    script = "import sqlite3, sys; sqlite3.connect(sys.argv[1]).executescript(sys.argv[2])"
    subprocess.run([sys.executable, "-c", script, str(library.path), _LOST], check=True, timeout=60)
    assert await _read_every_way(library) == {7}


def _committed(path: Path, script: str) -> None:
    other = sqlite3.connect(path)
    other.executescript(script)
    other.close()


@pytest.mark.parametrize("begins_owing", [False, True])
async def test_a_write_between_the_choice_and_the_read_is_seen_by_neither(
    library: Database, monkeypatch: pytest.MonkeyPatch, begins_owing: bool
) -> None:
    held = sqlite3.connect(library.path, factory=Choosing)
    truth = 10
    try:
        for _round in range(100):
            if begins_owing:
                _committed(library.path, _LOST)
                truth -= 3
            between = _PAID if begins_owing else _LOST + _PAID + _LOST
            asked = held.execute

            def then(sql: str, parameters: object = (), script: str = between) -> sqlite3.Cursor:
                cursor = sqlite3.Connection.execute(held, sql, parameters)  # type: ignore[arg-type]
                if sql.startswith("SELECT EXISTS"):
                    _committed(library.path, script)
                return cursor

            monkeypatch.setattr(db_two_texts, "_run", lambda _on, sql, bound: then(sql, bound))
            assert asked(_READ).fetchall() == [(truth,)]
            monkeypatch.undo()
            _committed(library.path, "" if begins_owing else _PAID)
            truth -= 0 if begins_owing else 6
            assert held.execute(_READ).fetchall() == [(truth,)]
    finally:
        held.close()


async def test_a_write_waits_for_another_and_chooses_by_what_that_one_left(
    library: Database,
) -> None:
    other = sqlite3.connect(library.path, isolation_level=None, check_same_thread=False)
    held = sqlite3.connect(library.path, timeout=30, factory=Choosing)
    try:
        other.execute("BEGIN IMMEDIATE")
        other.execute("INSERT INTO owed VALUES (3)")
        other.execute("INSERT INTO owing VALUES ('one')")
        done = threading.Timer(0.2, other.execute, ("COMMIT",))
        done.start()
        held.execute(_SETTLED)
        held.commit()
        done.join()
        assert held.execute("SELECT n FROM kept").fetchall() == [(7,)]
    finally:
        held.close()
        other.close()


def test_a_connection_that_does_not_choose_refuses_the_statement() -> None:
    plain = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.OperationalError):
        plain.execute(_READ)
    chooses = _in_memory()
    for past in (chooses.cursor().execute, chooses.executescript):
        with pytest.raises(sqlite3.OperationalError):
            past(_READ)
    with pytest.raises(sqlite3.OperationalError):
        chooses.executemany(_READ, [()])
    plain.close()
    chooses.close()


def test_a_library_without_the_table_owes_nothing() -> None:
    before = sqlite3.connect(":memory:", factory=Choosing)
    before.execute("CREATE TABLE kept (n INTEGER)")
    before.execute("INSERT INTO kept VALUES (10)")
    assert before.execute(_READ).fetchall() == [(10,)]
    with pytest.raises(sqlite3.OperationalError, match="no such column"):
        before.execute(splice("{{READ}} WHERE missing = 1", READ=_READ))
    before.close()


def test_a_table_that_cannot_be_asked_for_its_reader_is_an_error() -> None:
    held = _in_memory()
    with pytest.raises(sqlite3.OperationalError, match="no such column: user_id"):
        held.execute(splice("SELECT {{N}}", N=two_texts("kept", "10", "7", "?1")), ("one",))
    held.close()


def test_a_statement_is_chosen_by_one_table() -> None:
    with pytest.raises(RuntimeError, match="one table"):
        with_it_empty(splice("{{READ}}, {{MORE}}", READ=_READ, MORE=two_texts("another", "a", "b")))
    assert with_it_empty("SELECT 1") == "SELECT 1"


_LOSSES = read_before("lost", "SELECT json_group_array(m) FROM owed WHERE :who = 'one'")
_LESS = splice(
    "(SELECT n - (SELECT SUM(value) FROM json_each({{LOSSES}})) AS n FROM kept)", LOSSES=_LOSSES
)
_LISTED = splice(
    "SELECT n FROM {{KEPT}} c WHERE :who IS NOT NULL",
    KEPT=two_texts("owing", "kept", _LESS, ":who"),
)


async def test_only_the_reader_who_is_owed_reads_the_dearer_text(library: Database) -> None:
    _committed(library.path, _LOST)
    held = sqlite3.connect(library.path, factory=Choosing)
    for who, told in (("one", 7), ("two", 10)):
        bound = {"who": who}
        assert held.execute(_LISTED, bound).fetchall() == [(told,)]
        assert held.was_not_empty == (who == "one")
        assert bound == {"who": who}
    held.close()


def test_a_reader_is_asked_for_by_name_or_by_number() -> None:
    held = _in_memory()
    held.executescript(_LOST)
    text = splice("SELECT {{N}} WHERE ?1 = ?1 AND ?2 = ?2", N=two_texts("owing", "10", "7", "?2"))
    assert held.execute(text, ("two", "one")).fetchall() == [(7,)]
    assert held.execute(text, ("one", "two")).fetchall() == [(10,)]
    for text in (
        splice("SELECT {{N}}", N=two_texts("owing", "10", "7", "c.user_id")),
        splice(
            "SELECT {{N}}, {{M}}",
            N=two_texts("owing", "10", "7", ":a"),
            M=two_texts("owing", "1", "2", ":b"),
        ),
    ):
        assert held.execute(text, {"a": "two", "b": "two"}).fetchone()[0] == 7
    held.close()


async def test_what_is_read_first_is_read_in_the_same_snapshot(
    library: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _committed(library.path, _LOST)
    held = sqlite3.connect(library.path, factory=Choosing)
    run = db_two_texts._run

    def then(on: Choosing, sql: str, bound: object) -> sqlite3.Cursor:
        cursor = run(on, sql, bound)
        if "json_group_array" in sql:
            _committed(library.path, _PAID)
        return cursor

    monkeypatch.setattr(db_two_texts, "_run", then)
    assert held.execute(_LISTED, {"who": "one"}).fetchall() == [(7,)]
    monkeypatch.undo()
    assert held.execute(_LISTED, {"who": "one"}).fetchall() == [(7,)]
    held.close()


def test_two_reads_before_a_statement_have_two_names() -> None:
    held = _in_memory()
    held.executescript(_LOST)
    twice = splice(
        "{{ONE}} + {{TWO}}", ONE=read_before("a", "SELECT 1"), TWO=read_before("a", "SELECT 2")
    )
    with pytest.raises(RuntimeError, match="share a name"):
        held.execute(splice("SELECT {{N}}", N=two_texts("owing", "0", twice)), {})
    held.close()


async def test_the_text_run_while_owing_is_named_apart(tmp_path: Path) -> None:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    database = Database(tmp_path / "library.sqlite3", readers=1)
    try:
        await database.connect()
        async with database.write() as connection:
            for statement in _MADE:
                await connection.execute(statement)
        await database.fetch_all(_READ)
        async with database.write() as connection:
            await connection.execute("INSERT INTO owed VALUES (3)")
            await connection.execute("INSERT INTO owing VALUES ('one')")
        await database.fetch_all(_READ)
    finally:
        statement_budget().heard = None
        await database.close()
    name = statement_name(with_it_empty(_READ))
    assert statement_name(_READ) == name == statement_name("SELECT n FROM kept c")
    ran = {run.name: run.sql for run in heard if run.name.startswith(name)}
    assert list(ran) == [name, name + "+owed"]
    assert ran[name] == "SELECT n FROM kept c"
    assert "SUM(m)" in ran[name + "+owed"] and "@" not in ran[name + "+owed"]


async def test_the_text_that_reads_what_is_owed_never_runs_on_the_event_loop(
    library: Database, clean_registry: None
) -> None:
    listed = point_read("test.listed", _LISTED)
    numbered = splice(
        "SELECT {{N}} AS n WHERE ?1 IS NOT NULL", N=two_texts("owing", "10", "7", "?1")
    )
    by_number = point_read("test.by_number", numbered)
    plain = point_read("test.plain", "SELECT n FROM kept WHERE n > ?")
    await until(lambda: library._inline(plain, (0,)) is not None, "the inline connection caught up")
    _committed(library.path, _LOST)
    for who, told, here in (("one", 7, False), ("two", 10, True)):
        for read, bound in ((listed, {"who": who}), (by_number, (who,))):
            assert (library._inline(read, bound) is not None) == here
            row = await library.fetch_one(read, bound)
            assert row is not None and row["n"] == told
            assert [one["n"] for one in await library.fetch_all(read, bound)] == [told]
    assert library._inline(plain, (0,)) is not None
    _committed(library.path, _PAID)
    assert library._inline(listed, {"who": "one"}) is not None


def test_every_text_a_statement_may_run_is_told() -> None:
    assert texts_of("SELECT 1") == (("SELECT 1",), ())
    (asked, empty), (first, holding) = texts_of(_LISTED)
    assert "FROM owing WHERE user_id = ?" in asked
    assert empty == "SELECT n FROM kept c WHERE :who IS NOT NULL"
    assert first.startswith("SELECT json_group_array(m) FROM owed")
    assert "json_each(:lost)" in holding
    assert "FROM owing)" in texts_of(_READ)[0][0]
