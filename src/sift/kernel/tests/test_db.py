# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import aiosqlite
import pytest

from sift.kernel import db as db_module
from sift.kernel import db_schema
from sift.kernel.db import (
    DEFAULT_READERS,
    IN_MARKS_MOST,
    PRAGMAS,
    Connection,
    Database,
    DatabaseError,
    Initializer,
    SqliteCapabilities,
    _refuse_writes,
    after_commit,
    check_sqlite_capabilities,
    in_clause,
    point_read,
    probe_sqlite,
    readers_for,
    register_connection_extension,
    register_schema_initializer,
    registered_point_reads,
    sole_row,
)
from sift.kernel.db_memory_counter import LEFT_ALONE
from sift.testing.eventually import EVENTUALLY_SECONDS, until
from sift.testing.whole_library_reads import is_whole_library_read
from sift.testing.writes import most_bound_values

pytestmark = pytest.mark.usefixtures("clean_registry")


@dataclass
class Recorded:
    info: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    warnings: list[tuple[str, dict[str, object]]] = field(default_factory=list)


@pytest.fixture
def said(monkeypatch: pytest.MonkeyPatch) -> Recorded:
    from sift.kernel import db_capabilities, db_writer

    recorded = Recorded()
    for spoken in (db_module.log, db_writer.log, db_capabilities.log):
        monkeypatch.setattr(
            spoken, "info", lambda event, **fields: recorded.info.append((event, fields))
        )
        monkeypatch.setattr(
            spoken, "warning", lambda event, **fields: recorded.warnings.append((event, fields))
        )
    return recorded


@pytest.mark.unit
def test_the_real_library_is_probed_not_assumed() -> None:
    found = probe_sqlite()

    assert found.version == sqlite3.sqlite_version
    assert found.fts5 is True


@pytest.mark.unit
def test_a_library_that_refuses_fts5_is_reported_as_not_having_it() -> None:
    closed = sqlite3.connect(":memory:")
    closed.close()

    assert db_module._fts5_present(closed) is False


@pytest.mark.unit
def test_a_library_that_refuses_the_extension_switch_is_reported_as_lacking_it() -> None:
    closed = sqlite3.connect(":memory:")
    closed.close()

    assert db_module._extension_loading_available(closed) is False


@pytest.mark.unit
def test_a_python_with_no_such_method_is_reported_as_lacking_it() -> None:
    no_method = cast(sqlite3.Connection, object())

    assert db_module._extension_loading_available(no_method) is False


@pytest.mark.unit
def test_a_site_library_that_can_do_the_job_is_not_blocked() -> None:
    ancient = SqliteCapabilities(version="3.31.0", fts5=True, load_extension=True)

    assert check_sqlite_capabilities(ancient) is ancient


@pytest.mark.unit
def test_a_sqlite_without_fts5_refuses_to_boot() -> None:
    with pytest.raises(DatabaseError) as caught:
        check_sqlite_capabilities(
            SqliteCapabilities(version="3.46.1", fts5=False, load_extension=True)
        )

    message = str(caught.value)
    assert "3.46.1" in message
    assert "FTS5" in message
    assert "search" in message
    assert "build option" in message


@pytest.mark.unit
def test_a_sqlite_that_cannot_load_extensions_still_boots() -> None:
    without = SqliteCapabilities(version="3.46.1", fts5=True, load_extension=False)

    assert check_sqlite_capabilities(without) is without


@pytest.mark.unit
def test_the_missing_extension_support_is_said_out_loud(
    said: Recorded,
) -> None:
    check_sqlite_capabilities(SqliteCapabilities(version="3.46.1", fts5=True, load_extension=False))

    assert "sqlite.no_extension_loading" in [event for event, _ in said.warnings]


@pytest.mark.unit
def test_a_working_library_is_not_warned_about(said: Recorded) -> None:
    check_sqlite_capabilities(SqliteCapabilities(version="3.46.1", fts5=True, load_extension=True))

    assert said.warnings == []


@pytest.mark.unit
def test_the_version_and_the_capabilities_are_logged(said: Recorded) -> None:
    check_sqlite_capabilities(SqliteCapabilities(version="3.46.1", fts5=True, load_extension=True))

    assert said.info == [
        (
            "sqlite.capabilities",
            {
                "version": "3.46.1",
                "fts5": True,
                "load_extension": True,
                "memory_counter": LEFT_ALONE or "off",
            },
        )
    ]


@pytest.mark.unit
def test_the_callers_that_run_before_logging_can_check_without_saying_anything(
    said: Recorded,
) -> None:
    check_sqlite_capabilities(
        SqliteCapabilities(version="3.46.1", fts5=True, load_extension=False), announce=False
    )

    assert said.info == []
    assert said.warnings == []


@pytest.mark.unit
def test_the_pragma_set_is_exactly_what_the_schema_assumes() -> None:
    assert PRAGMAS == (
        "PRAGMA journal_mode=WAL",
        "PRAGMA foreign_keys=ON",
        "PRAGMA synchronous=NORMAL",
        "PRAGMA busy_timeout=5000",
        "PRAGMA trusted_schema=OFF",
        "PRAGMA cache_size=-8192",
    )


@pytest.mark.integration
async def test_pragmas_are_live_on_a_pooled_read_connection(temp_db: Database) -> None:
    async with temp_db.read() as connection:
        cursor = await connection.execute("PRAGMA foreign_keys")
        row = await cursor.fetchone()
        assert row is not None and row[0] == 1

        cursor = await connection.execute("PRAGMA journal_mode")
        row = await cursor.fetchone()
        assert row is not None and row[0].lower() == "wal"

        cursor = await connection.execute("PRAGMA busy_timeout")
        row = await cursor.fetchone()
        assert row is not None and row[0] == 5000


@pytest.mark.integration
async def test_a_bad_foreign_key_is_rejected(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE TABLE parent (id TEXT PRIMARY KEY)")
        await connection.execute(
            "CREATE TABLE child ("
            "  id        TEXT PRIMARY KEY,"
            "  parent_id TEXT NOT NULL REFERENCES parent(id) ON DELETE CASCADE"
            ")"
        )

    with pytest.raises(sqlite3.IntegrityError):
        await temp_db.execute(
            "INSERT INTO child (id, parent_id) VALUES (?, ?)", ("c1", "no-such-parent")
        )

    await temp_db.execute("INSERT INTO parent (id) VALUES (?)", ("p1",))
    await temp_db.execute("INSERT INTO child (id, parent_id) VALUES (?, ?)", ("c1", "p1"))
    await temp_db.execute("DELETE FROM parent WHERE id = ?", ("p1",))

    assert await temp_db.fetch_all("SELECT id FROM child") == []


@pytest.mark.integration
async def test_a_write_storm_never_hits_a_locked_database(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE counter (id TEXT PRIMARY KEY, worker INTEGER)")

    async def writer(worker: int) -> None:
        for n in range(200):
            await temp_db.execute(
                "INSERT INTO counter (id, worker) VALUES (?, ?)", (f"{worker}-{n}", worker)
            )

    await asyncio.gather(*(writer(w) for w in range(8)))

    rows = await temp_db.fetch_all("SELECT COUNT(*) AS n FROM counter")
    assert rows[0]["n"] == 8 * 200


@pytest.mark.integration
async def test_write_transactions_never_interleave(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
    events: list[str] = []

    async def transaction(name: str) -> None:
        async with temp_db.write() as connection:
            events.append(f"enter {name}")
            await connection.execute("INSERT INTO t (id) VALUES (?)", (f"{name}-1",))
            await asyncio.sleep(0)
            await connection.execute("INSERT INTO t (id) VALUES (?)", (f"{name}-2",))
            events.append(f"exit {name}")

    await asyncio.gather(*(transaction(f"t{i}") for i in range(6)))

    for i in range(0, len(events), 2):
        opened, closed = events[i], events[i + 1]
        assert opened.startswith("enter "), f"transactions overlapped: {events}"
        assert closed == opened.replace("enter ", "exit "), f"transactions overlapped: {events}"


@pytest.mark.integration
async def test_one_transaction_rolling_back_cannot_discard_another(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")

    async def succeeds() -> None:
        async with temp_db.write() as connection:
            await connection.execute("INSERT INTO t (id) VALUES (?)", ("keep",))
            await asyncio.sleep(0.01)

    async def fails() -> None:
        with pytest.raises(RuntimeError, match="boom"):
            async with temp_db.write() as connection:
                await connection.execute("INSERT INTO t (id) VALUES (?)", ("discard",))
                raise RuntimeError("boom")

    await asyncio.gather(succeeds(), fails())

    rows = await temp_db.fetch_all("SELECT id FROM t")
    assert [row["id"] for row in rows] == ["keep"]


@pytest.mark.integration
async def test_a_failed_write_leaves_nothing_behind(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")

    with pytest.raises(sqlite3.IntegrityError):
        async with temp_db.write() as connection:
            await connection.execute("INSERT INTO t (id) VALUES (?)", ("first",))
            await connection.execute("INSERT INTO t (id) VALUES (?)", ("first",))

    assert await temp_db.fetch_all("SELECT id FROM t") == []


@pytest.mark.integration
async def test_reads_are_not_serialized_behind_each_other(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")

    async with temp_db.read() as first, temp_db.read() as second:
        assert first is not second


def test_the_read_pool_is_bigger_than_the_worker_pool() -> None:
    for workers in (1, 2, 4, 8, 16):
        assert readers_for(workers) > workers, f"{workers} workers can starve the web server"


def test_a_tiny_worker_pool_still_gets_a_usable_number_of_readers() -> None:
    assert readers_for(1) >= DEFAULT_READERS


@pytest.mark.integration
async def test_a_read_is_not_blocked_by_the_job_workers_holding_connections(
    tmp_path: Path,
) -> None:
    workers = 8
    database = Database(tmp_path / "busy.sqlite3", readers=readers_for(workers))
    await database.connect()
    try:
        await database.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        async with contextlib.AsyncExitStack() as busy:
            for _ in range(workers):
                await busy.enter_async_context(database.read())
            async with asyncio.timeout(EVENTUALLY_SECONDS):
                async with database.read() as spare:
                    assert spare is not None
                async with database.read() as another:
                    assert another is not None
    finally:
        await database.close()


@pytest.mark.integration
async def test_using_a_closed_database_says_so(tmp_path: Path) -> None:
    database = Database(tmp_path / "unopened.sqlite3")
    with pytest.raises(DatabaseError, match="not open"):
        async with database.write():
            pass


def _initializer(order: list[str], name: str) -> Initializer:
    ddl = _TEST_TABLES[name]

    async def initialize(connection: aiosqlite.Connection, from_version: int) -> None:
        order.append(name)
        await connection.execute(ddl)

    return initialize


_TEST_TABLES = {
    "parent": "CREATE TABLE IF NOT EXISTS parent (id TEXT PRIMARY KEY)",
    "child": "CREATE TABLE IF NOT EXISTS child (id TEXT PRIMARY KEY)",
    "a": "CREATE TABLE IF NOT EXISTS a (id TEXT PRIMARY KEY)",
    "b": "CREATE TABLE IF NOT EXISTS b (id TEXT PRIMARY KEY)",
    "dup": "CREATE TABLE IF NOT EXISTS dup (id TEXT PRIMARY KEY)",
    "thing": "CREATE TABLE IF NOT EXISTS thing (id TEXT PRIMARY KEY)",
    "recorded": "CREATE TABLE IF NOT EXISTS recorded (id TEXT PRIMARY KEY)",
}


@pytest.mark.integration
async def test_initializers_run_in_dependency_order(temp_db: Database) -> None:
    order: list[str] = []
    register_schema_initializer("child", 1, _initializer(order, "child"), depends_on=["parent"])
    register_schema_initializer("parent", 1, _initializer(order, "parent"))

    await temp_db.initialize_schema()

    assert order == ["parent", "child"]


@pytest.mark.unit
async def test_a_dependency_cycle_fails_at_boot(temp_db: Database) -> None:
    order: list[str] = []
    register_schema_initializer("a", 1, _initializer(order, "a"), depends_on=["b"])
    register_schema_initializer("b", 1, _initializer(order, "b"), depends_on=["a"])

    with pytest.raises(DatabaseError, match="cycle"):
        await temp_db.initialize_schema()


@pytest.mark.unit
async def test_depending_on_something_unregistered_fails_at_boot(temp_db: Database) -> None:
    order: list[str] = []
    register_schema_initializer("a", 1, _initializer(order, "a"), depends_on=["ghost"])

    with pytest.raises(DatabaseError, match="not registered"):
        await temp_db.initialize_schema()


@pytest.mark.unit
def test_a_component_cannot_be_registered_twice() -> None:
    order: list[str] = []
    register_schema_initializer("dup", 1, _initializer(order, "dup"))
    with pytest.raises(ValueError, match="twice"):
        register_schema_initializer("dup", 1, _initializer(order, "dup"))


@pytest.mark.unit
@pytest.mark.parametrize("baseline", [0, 3])
def test_a_baseline_outside_the_versions_is_refused(baseline: int) -> None:
    order: list[str] = []
    with pytest.raises(ValueError, match="between 1 and its version"):
        register_schema_initializer("floored", 2, _initializer(order, "thing"), baseline=baseline)


@pytest.mark.integration
async def test_a_second_boot_changes_nothing(temp_db: Database) -> None:
    order: list[str] = []
    register_schema_initializer("thing", 1, _initializer(order, "thing"))

    await temp_db.initialize_schema()
    await temp_db.initialize_schema()

    assert order == ["thing"], "the initializer ran again on a database that was already current"
    assert await temp_db.schema_version("thing") == 1


@pytest.mark.integration
async def test_a_migration_applies_once_and_only_once(tmp_path: Path) -> None:
    path = tmp_path / "migrate.sqlite3"
    applied: list[int] = []

    async def v1(connection: aiosqlite.Connection, from_version: int) -> None:
        applied.append(from_version)
        await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")

    async def v2(connection: aiosqlite.Connection, from_version: int) -> None:
        applied.append(from_version)
        if from_version < 1:
            await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")
        if from_version < 2:
            await connection.execute("ALTER TABLE notes ADD COLUMN body TEXT")

    first = Database(path)
    await first.connect()
    register_schema_initializer("notes", 1, v1)
    await first.initialize_schema()
    await first.execute("INSERT INTO notes (id) VALUES (?)", ("n1",))
    await first.close()

    import sift.kernel.db as db

    db._REGISTRY.clear()

    db._INVARIANTS.clear()
    register_schema_initializer("notes", 2, v2)

    second = Database(path)
    await second.connect()
    await second.initialize_schema()
    assert await second.schema_version("notes") == 2
    assert applied == [0, 1], "the migration did not see the version it was upgrading from"

    await second.execute("UPDATE notes SET body = ? WHERE id = ?", ("hello", "n1"))
    row = await second.fetch_one("SELECT id, body FROM notes WHERE id = ?", ("n1",))
    assert row is not None and row["body"] == "hello"

    third = Database(path)
    await third.connect()
    await third.initialize_schema()
    assert applied == [0, 1]
    await third.close()
    await second.close()


@pytest.mark.unit
def test_a_dependency_may_be_declared_after_both_are_registered() -> None:
    order: list[str] = []
    register_schema_initializer("parent", 1, _initializer(order, "parent"))
    register_schema_initializer("child", 1, _initializer(order, "child"))

    db_module.add_schema_dependency("child", "parent")

    assert db_module.registered_components()["child"].depends_on == ("parent",)


@pytest.mark.unit
def test_the_same_dependency_declared_twice_is_recorded_once() -> None:
    order: list[str] = []
    register_schema_initializer("parent", 1, _initializer(order, "parent"))
    register_schema_initializer("child", 1, _initializer(order, "child"), depends_on=["parent"])

    db_module.add_schema_dependency("child", "parent")

    assert db_module.registered_components()["child"].depends_on == ("parent",)


@pytest.mark.unit
def test_a_dependency_for_a_component_nobody_registered_is_refused() -> None:
    with pytest.raises(ValueError, match="not registered"):
        db_module.add_schema_dependency("ghost", "parent")


@pytest.mark.unit
def test_an_invariant_cannot_be_registered_twice() -> None:

    async def hold(_connection: Connection) -> None:
        return None

    db_module.register_schema_invariant("one", hold)

    with pytest.raises(ValueError, match="registered twice"):
        db_module.register_schema_invariant("one", hold)

    assert db_module.registered_invariants()["one"] is hold


@pytest.mark.unit
def test_the_invariants_cannot_be_edited_through_the_reader() -> None:
    async def hold(_connection: Connection) -> None:
        return None

    db_module.register_schema_invariant("one", hold)
    db_module.registered_invariants().clear()

    assert db_module.registered_invariants()["one"] is hold


@pytest.mark.unit
async def test_invariants_that_wait_on_each_other_fail_at_boot_with_none_run(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_schema, "_RUNS_AFTER", {})
    ran: list[str] = []

    async def hold(_connection: Connection) -> None:
        ran.append("held")

    db_module.register_schema_invariant("aside", hold)
    db_module.register_schema_invariant("one", hold, after=["two"])
    db_module.register_schema_invariant("two", hold, after=["one"])

    with pytest.raises(ValueError, match="wait on each other: one -> two"):
        await temp_db.initialize_schema()

    assert ran == []


async def _boot(path: Path, name: str, version: int, initialize: Initializer) -> Database:
    import sift.kernel.db as db

    db._REGISTRY.clear()

    db._INVARIANTS.clear()
    register_schema_initializer(name, version, initialize)
    database = Database(path)
    await database.connect()
    await database.initialize_schema()
    return database


@pytest.mark.integration
async def test_a_database_two_versions_behind_gets_every_step_it_missed(tmp_path: Path) -> None:
    path = tmp_path / "two-behind.sqlite3"

    async def v1(connection: aiosqlite.Connection, from_version: int) -> None:
        await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")

    async def v3(connection: aiosqlite.Connection, from_version: int) -> None:
        if from_version < 1:
            await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")
        if 0 < from_version < 2:
            await connection.execute("ALTER TABLE notes ADD COLUMN body TEXT")
        if 0 < from_version < 3:
            await connection.execute("ALTER TABLE notes ADD COLUMN colour TEXT")

    first = await _boot(path, "notes", 1, v1)
    await first.execute("INSERT INTO notes (id) VALUES (?)", ("n1",))
    await first.close()

    upgraded = await _boot(path, "notes", 3, v3)
    try:
        assert await upgraded.schema_version("notes") == 3
        columns = {
            row["name"]
            for row in await upgraded.fetch_all("SELECT name FROM pragma_table_info('notes')")
        }
        assert {"body", "colour"} <= columns, (
            "a step was skipped, and the version was stamped as current anyway, which is exactly "
            f"the failure that leaves no trace. The table has: {sorted(columns)}"
        )
        row = await upgraded.fetch_one("SELECT id FROM notes WHERE id = ?", ("n1",))
        assert row is not None
    finally:
        await upgraded.close()


@pytest.mark.regression
async def test_chaining_the_steps_is_what_loses_one(tmp_path: Path) -> None:
    path = tmp_path / "chained.sqlite3"

    async def v1(connection: aiosqlite.Connection, from_version: int) -> None:
        await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")

    async def chained_v3(connection: aiosqlite.Connection, from_version: int) -> None:
        if from_version < 1:
            await connection.execute("CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY)")
        elif from_version < 2:
            await connection.execute("ALTER TABLE notes ADD COLUMN body TEXT")
        elif from_version < 3:
            await connection.execute("ALTER TABLE notes ADD COLUMN colour TEXT")

    first = await _boot(path, "notes", 1, v1)
    await first.close()

    upgraded = await _boot(path, "notes", 3, chained_v3)
    try:
        assert await upgraded.schema_version("notes") == 3, "the version is stamped either way"
        columns = {
            row["name"]
            for row in await upgraded.fetch_all("SELECT name FROM pragma_table_info('notes')")
        }
        assert "body" in columns, "the first step it reached did apply"
        assert "colour" not in columns, (
            "the chained form applied both steps: if that is now true, the assertion in the test "
            "above is no longer measuring anything and this pair should be reconsidered"
        )
    finally:
        await upgraded.close()


@pytest.mark.integration
async def test_a_database_from_a_newer_sift_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "newer.sqlite3"

    async def initialize(connection: aiosqlite.Connection, from_version: int) -> None:
        await connection.execute("CREATE TABLE IF NOT EXISTS t (id TEXT PRIMARY KEY)")

    import sift.kernel.db as db

    database = Database(path)
    await database.connect()
    register_schema_initializer("t", 5, initialize)
    await database.initialize_schema()
    await database.close()

    db._REGISTRY.clear()

    db._INVARIANTS.clear()
    register_schema_initializer("t", 2, initialize)

    older = Database(path)
    await older.connect()
    with pytest.raises(DatabaseError, match="newer version"):
        await older.initialize_schema()
    await older.close()


@pytest.mark.integration
async def test_a_fresh_boot_records_what_it_applied(temp_db: Database) -> None:
    order: list[str] = []
    register_schema_initializer("recorded", 3, _initializer(order, "recorded"))

    await temp_db.initialize_schema()

    row = await temp_db.fetch_one(
        "SELECT version FROM schema_version WHERE component = ?", ("recorded",)
    )
    assert row is not None and row["version"] == 3
    assert await temp_db.schema_version("never-registered") == 0


@pytest.mark.regression
@pytest.mark.parametrize(
    "payload",
    [
        "'; DROP TABLE assets;--",
        '" OR 1=1 --',
        "1; DELETE FROM assets",
        "' UNION SELECT password_hash FROM users --",
        "\\'; DROP TABLE assets;--",
    ],
)
async def test_an_injection_payload_is_stored_as_text_and_executes_nothing(
    temp_db: Database, payload: str
) -> None:
    await temp_db.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, title TEXT)")
    await temp_db.execute("INSERT INTO assets (id, title) VALUES (?, ?)", ("a1", payload))

    row = await temp_db.fetch_one("SELECT title FROM assets WHERE id = ?", ("a1",))
    assert row is not None
    assert row["title"] == payload, "the value was mangled: it went somewhere other than a bind"

    rows = await temp_db.fetch_all("SELECT id FROM assets")
    assert [r["id"] for r in rows] == ["a1"]

    found = await temp_db.fetch_all("SELECT id FROM assets WHERE title = ?", (payload,))
    assert [r["id"] for r in found] == ["a1"]


@pytest.mark.regression
async def test_an_injection_payload_is_inert_in_full_text_search(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute("CREATE VIRTUAL TABLE assets_fts USING fts5(title)")
        await connection.execute("INSERT INTO assets_fts (title) VALUES (?)", ("a holiday video",))

    payload = '"; DROP TABLE assets_fts;--'
    with contextlib.suppress(sqlite3.OperationalError):
        await temp_db.fetch_all("SELECT title FROM assets_fts WHERE assets_fts MATCH ?", (payload,))

    rows = await temp_db.fetch_all("SELECT title FROM assets_fts")
    assert [r["title"] for r in rows] == ["a holiday video"]


@pytest.mark.unit
def test_in_clause_only_ever_adds_placeholders() -> None:
    query, params = in_clause("SELECT * FROM assets WHERE id IN (?*)", ["a", "b", "c"])
    assert query == "SELECT * FROM assets WHERE id IN (?,?,?)"
    assert params == ["a", "b", "c"]


@pytest.mark.unit
def test_in_clause_cannot_be_used_to_smuggle_sql() -> None:
    query, params = in_clause(
        "SELECT * FROM assets WHERE id IN (?*)", ["'; DROP TABLE assets;--", "x"]
    )
    assert query == "SELECT * FROM assets WHERE id IN (?,?)"
    assert "DROP" not in query
    assert params == ["'; DROP TABLE assets;--", "x"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("sql", "values", "reason"),
    [
        ("SELECT * FROM assets", ["a"], "no marker"),
        ("SELECT * FROM a WHERE x IN (?*) OR y IN (?*)", ["a"], "two markers"),
        ("SELECT * FROM assets WHERE id IN (?*)", [], "no values"),
    ],
)
def test_in_clause_refuses_what_it_cannot_do_safely(
    sql: str, values: list[str], reason: str
) -> None:
    with pytest.raises(ValueError):
        in_clause(sql, values)


@pytest.mark.unit
def test_in_clause_binds_a_long_list_as_one_value() -> None:
    wanted = [f"id-{n}" for n in range(IN_MARKS_MOST + 1)]

    query, params = in_clause("SELECT * FROM assets WHERE id IN (?*)", wanted)

    assert query == "SELECT * FROM assets WHERE id IN (SELECT value FROM json_each(?))"
    assert [json.loads(one) for one in params] == [wanted]


@pytest.mark.unit
def test_in_clause_writes_out_a_list_of_the_most_marks() -> None:
    wanted = [f"id-{n}" for n in range(IN_MARKS_MOST)]

    query, params = in_clause("SELECT * FROM assets WHERE id IN (?*)", wanted)

    assert query.count("?") == IN_MARKS_MOST
    assert params == wanted


@pytest.mark.unit
@pytest.mark.parametrize(
    "values",
    [
        [*(f"id-{n}" for n in range(IN_MARKS_MOST)), 7],
        [*range(IN_MARKS_MOST), True],
        [*(f"id-{n}" for n in range(IN_MARKS_MOST)), None],
        [float(n) for n in range(IN_MARKS_MOST + 1)],
        list(range(IN_MARKS_MOST + 1)),
    ],
    ids=["text and a number", "numbers and a yes", "text and nothing", "fractions", "numbers"],
)
def test_in_clause_writes_out_a_long_list_it_could_compare_differently(
    values: list[object],
) -> None:
    query, params = in_clause("SELECT * FROM assets WHERE id IN (?*)", values)

    assert query.count("?") == len(values)
    assert params == values


@pytest.mark.integration
async def test_in_clause_folds_case_the_same_way_past_the_marks(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE named (name TEXT)")
    await temp_db.execute("INSERT INTO named (name) VALUES ('Nadia Vance'), ('nadia vance')")
    absent = [f"nobody-{n}" for n in range(IN_MARKS_MOST)]

    query, params = in_clause(
        "SELECT COUNT(*) AS n FROM named WHERE name COLLATE NOCASE IN (?*)",
        [*absent, "NADIA VANCE"],
    )
    row = await temp_db.fetch_one(query, params)

    assert row is not None
    assert row["n"] == 2


@pytest.mark.integration
async def test_in_clause_finds_the_same_rows_past_what_one_statement_binds(
    temp_db: Database,
) -> None:
    await temp_db.execute("CREATE TABLE things (id TEXT PRIMARY KEY)")
    held = ["a", "b", "c"]
    for one in held:
        await temp_db.execute("INSERT INTO things (id) VALUES (?)", (one,))
    absent = [f"absent-{n}" for n in range(most_bound_values())]

    query, params = in_clause(
        "SELECT id FROM things WHERE id IN (?*) ORDER BY id", [*absent, *held]
    )
    rows = await temp_db.fetch_all(query, params)

    assert [row["id"] for row in rows] == held


@pytest.mark.integration
async def test_a_long_list_of_text_matches_what_its_marks_match_in_every_kind_of_column(
    temp_db: Database,
) -> None:
    await temp_db.execute(
        "CREATE TABLE kinds (whole INTEGER, words TEXT, bare, part REAL, bytes BLOB, sum NUMERIC)"
    )
    for held in (1, "1", 1.0, "1.0", "one", b"1", None):
        await temp_db.execute("INSERT INTO kinds VALUES (?, ?, ?, ?, ?, ?)", (held,) * 6)
    asked = ["1", "1.0", "one"]
    padded = [*asked, *(f"absent-{n}" for n in range(IN_MARKS_MOST))]

    for column in ("whole", "words", "bare", "part", "bytes", "sum"):
        counts = []
        for values in (asked, padded):
            query, params = in_clause(_COUNT_OF[column], values)
            row = await temp_db.fetch_one(query, params)
            assert row is not None
            counts.append(row["n"])

        assert counts[0] == counts[1], column
    assert "json_each" in in_clause(_COUNT_OF["words"], padded)[0]


_COUNT_OF = {
    "whole": "SELECT COUNT(*) AS n FROM kinds WHERE whole IN (?*)",
    "words": "SELECT COUNT(*) AS n FROM kinds WHERE words IN (?*)",
    "bare": "SELECT COUNT(*) AS n FROM kinds WHERE bare IN (?*)",
    "part": "SELECT COUNT(*) AS n FROM kinds WHERE part IN (?*)",
    "bytes": "SELECT COUNT(*) AS n FROM kinds WHERE bytes IN (?*)",
    "sum": "SELECT COUNT(*) AS n FROM kinds WHERE sum IN (?*)",
}


@pytest.mark.integration
async def test_in_clause_round_trips_through_a_real_query(temp_db: Database) -> None:
    await temp_db.execute("CREATE TABLE assets (id TEXT PRIMARY KEY)")
    for asset_id in ("a", "b", "c"):
        await temp_db.execute("INSERT INTO assets (id) VALUES (?)", (asset_id,))

    query, params = in_clause("SELECT id FROM assets WHERE id IN (?*) ORDER BY id", ["a", "c"])
    rows = await temp_db.fetch_all(query, params)

    assert [row["id"] for row in rows] == ["a", "c"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM face_references WHERE id = ?",
        "delete from t returning id",
        "INSERT INTO t (id) VALUES (?)",
        "UPDATE t SET x = 1",
        "  DROP TABLE t",
    ],
)
def test_a_write_cannot_go_through_a_read_connection(sql: str) -> None:
    with pytest.raises(DatabaseError, match="read connection"):
        _refuse_writes(sql)


@pytest.mark.unit
@pytest.mark.parametrize(
    "sql", ["SELECT 1", "  select * from t", "WITH x AS (SELECT 1) SELECT * FROM x"]
)
def test_ordinary_reads_are_not_refused(sql: str) -> None:
    _refuse_writes(sql)


async def test_the_lane_lets_one_pass_through_at_a_time(tmp_path: Path) -> None:
    database = Database(tmp_path / "lane.sqlite3", readers=4)
    await database.connect()
    try:
        inside = 0
        seen: list[int] = []

        async def pass_through() -> None:
            nonlocal inside
            async with database.sweep("counting"):
                inside += 1
                seen.append(inside)
                await asyncio.sleep(0)
                inside -= 1

        await asyncio.gather(*(pass_through() for _ in range(8)))

        assert seen == [1] * 8, "two passes were in the lane together"
    finally:
        await database.close()


async def test_a_sweep_inside_a_sweep_is_refused_rather_than_hanging(tmp_path: Path) -> None:
    database = Database(tmp_path / "nested.sqlite3", readers=2)
    await database.connect()
    try:
        with pytest.raises(DatabaseError, match="inside another sweep"):
            async with database.sweep("outer"), database.sweep("inner"):
                pass  # pragma: no cover
    finally:
        await database.close()


async def test_a_write_inside_a_write_is_refused_rather_than_hanging(tmp_path: Path) -> None:
    database = Database(tmp_path / "nested-write.sqlite3", readers=2)
    await database.connect()
    try:
        with pytest.raises(DatabaseError, match="inside another write"):
            async with database.write(), database.write():
                pass  # pragma: no cover
    finally:
        await database.close()


async def test_two_tasks_may_both_want_the_same_guard(tmp_path: Path) -> None:
    database = Database(tmp_path / "two-tasks.sqlite3", readers=2)
    await database.connect()
    try:
        await database.execute("CREATE TABLE marks (id INTEGER PRIMARY KEY)")

        async def add(mark: int) -> None:
            async with database.write() as connection:
                await connection.execute("INSERT INTO marks (id) VALUES (?)", (mark,))

        await asyncio.gather(*(add(mark) for mark in range(5)))

        rows = await database.fetch_all("SELECT id FROM marks ORDER BY id")
        assert [row["id"] for row in rows] == [0, 1, 2, 3, 4]
    finally:
        await database.close()


async def test_the_lane_does_not_borrow_from_the_pool(tmp_path: Path) -> None:
    database = Database(tmp_path / "own-connection.sqlite3", readers=1)
    await database.connect()
    try:
        await database.execute("CREATE TABLE marks (id INTEGER PRIMARY KEY)")
        async with database.sweep("holding"):
            answered = await asyncio.wait_for(
                database.fetch_all("SELECT id FROM marks"), timeout=EVENTUALLY_SECONDS
            )
        assert answered == []
    finally:
        await database.close()


async def test_the_lane_says_what_is_holding_it(tmp_path: Path) -> None:
    database = Database(tmp_path / "named.sqlite3", readers=2)
    await database.connect()
    try:
        before = database.sweeping
        async with database.sweep("duplicate fingerprints"):
            during = database.sweeping
        after = database.sweeping

        assert before is None
        assert during == "duplicate fingerprints"
        assert after is None, "a lane nobody holds must not name a pass"
    finally:
        await database.close()


async def test_a_write_through_the_lane_is_refused(tmp_path: Path) -> None:
    database = Database(tmp_path / "lane-write.sqlite3", readers=2)
    await database.connect()
    try:
        with pytest.raises(DatabaseError, match="read connection"):
            await database.sweep_all("DELETE FROM sqlite_master")
    finally:
        await database.close()


async def test_raising_the_worker_count_raises_the_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "grow.sqlite3", readers=readers_for(4))
    await database.connect()
    try:
        assert database.readers == readers_for(4)
        assert database._read_pool.qsize() == DEFAULT_READERS < readers_for(4)
        assert await database.resize_readers(readers_for(12)) is True
        assert database.readers == readers_for(12)
        assert database.readers > 12, "twelve workers must not be able to take every connection"
        async with contextlib.AsyncExitStack() as held:
            take = [held.enter_async_context(database.read()) for _ in range(database.readers)]
            borrowed = await asyncio.wait_for(asyncio.gather(*take), timeout=EVENTUALLY_SECONDS)
            assert len({id(one) for one in borrowed}) == readers_for(12), "each one held together"
        idle = [database._read_pool.get_nowait() for _ in range(readers_for(12))]
        database._readers += 1
        monkeypatch.setattr(database, "_open", lambda: asyncio.wait_for(asyncio.Event().wait(), 0))
        with pytest.raises(TimeoutError):
            await database.fetch_all("SELECT 1")
        assert database._opened == readers_for(12)
        for one in idle:
            database._read_pool.put_nowait(one)
    finally:
        await database.close()


async def test_a_resize_to_the_size_it_already_is_does_nothing(tmp_path: Path) -> None:
    database = Database(tmp_path / "same.sqlite3", readers=6)
    await database.connect()
    try:
        assert await database.resize_readers(6) is False
        assert database.readers == 6
    finally:
        await database.close()


async def test_lowering_it_gives_the_connections_back(tmp_path: Path) -> None:
    database = Database(tmp_path / "shrink.sqlite3", readers=10)
    await database.connect()
    try:
        assert await database.resize_readers(4) is True
        assert database.readers == 4
        rows = await database.fetch_all("SELECT 1 AS one")
        assert [row["one"] for row in rows] == [1]
    finally:
        await database.close()


async def test_a_shrink_waits_for_a_borrowed_connection_rather_than_closing_it(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "inflight.sqlite3", readers=2)
    await database.connect()
    try:
        async with database.read():
            shrinking = asyncio.create_task(database.resize_readers(1))
            await asyncio.sleep(0)
            assert not shrinking.done(), "it closed a connection that was being used"
        assert await asyncio.wait_for(shrinking, timeout=EVENTUALLY_SECONDS) is True
        assert database.readers == 1
    finally:
        await database.close()


async def test_the_pool_never_goes_to_nothing(tmp_path: Path) -> None:
    database = Database(tmp_path / "floor.sqlite3", readers=4)
    await database.connect()
    try:
        with pytest.raises(ValueError):
            await database.resize_readers(0)
        assert database.readers == 4
    finally:
        await database.close()


async def test_a_later_pass_sees_what_was_written_since_the_last_one(tmp_path: Path) -> None:
    database = Database(tmp_path / "snapshot.sqlite3", readers=2)
    await database.connect()
    try:
        await database.execute("CREATE TABLE marks (id INTEGER PRIMARY KEY)")
        await database.execute("INSERT INTO marks (id) VALUES (1)")

        async with database.sweep("first") as connection:
            await connection.execute("CREATE TEMP TABLE scratch (n INTEGER)")
            await connection.execute("INSERT INTO scratch (n) VALUES (1)")
            first = list(await connection.execute_fetchall("SELECT id FROM marks"))
        assert [row["id"] for row in first] == [1]

        await database.execute("INSERT INTO marks (id) VALUES (2)")

        async with database.sweep("second") as connection:
            second = list(await connection.execute_fetchall("SELECT id FROM marks ORDER BY id"))

        assert [row["id"] for row in second] == [1, 2], "the lane handed back a stale snapshot"
    finally:
        await database.close()


async def test_a_pass_that_fails_does_not_leave_a_transaction_open(tmp_path: Path) -> None:
    database = Database(tmp_path / "failed.sqlite3", readers=2)
    await database.connect()
    try:
        await database.execute("CREATE TABLE marks (id INTEGER PRIMARY KEY)")

        with contextlib.suppress(RuntimeError):
            async with database.sweep("doomed") as connection:
                await connection.execute("CREATE TEMP TABLE scratch (n INTEGER)")
                raise RuntimeError("the pass gave up")

        await database.execute("INSERT INTO marks (id) VALUES (7)")
        async with database.sweep("after") as connection:
            rows = list(await connection.execute_fetchall("SELECT id FROM marks"))
        assert [row["id"] for row in rows] == [7]
    finally:
        await database.close()


@pytest.fixture
def clean_extensions() -> Iterator[None]:
    saved = dict(db_module._EXTENSIONS)
    db_module._EXTENSIONS.clear()
    try:
        yield
    finally:
        db_module._EXTENSIONS.clear()
        db_module._EXTENSIONS.update(saved)


@pytest.mark.unit
def test_an_extension_cannot_be_registered_twice(clean_extensions: None) -> None:
    register_connection_extension("one", _nothing_to_load)

    with pytest.raises(ValueError, match="registered twice"):
        register_connection_extension("one", _nothing_to_load)


async def _nothing_to_load(_connection: Connection) -> None:
    return None


@pytest.mark.unit
async def test_nothing_is_loaded_before_the_database_is_open(tmp_path: Path) -> None:
    assert Database(tmp_path / "test.sqlite3").extensions == frozenset()


@pytest.mark.unit
async def test_an_extension_that_loads_is_named_afterwards(
    tmp_path: Path, clean_extensions: None
) -> None:
    loaded: list[str] = []

    async def load(connection: Connection) -> None:
        loaded.append("asked")
        await connection.execute("SELECT 1")

    register_connection_extension("counter", load)
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database.extensions == frozenset({"counter"})
        assert loaded, "the loader was recorded without being run"
    finally:
        await database.close()


@pytest.mark.unit
async def test_one_extension_failing_costs_that_one_and_not_the_boot(
    tmp_path: Path, clean_extensions: None, said: Recorded
) -> None:

    async def angry(_connection: Connection) -> None:
        raise RuntimeError("no such file")

    register_connection_extension("missing", angry)
    register_connection_extension("present", _nothing_to_load)
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database.extensions == frozenset({"present"})
        assert {event for event, _ in said.warnings} == {"db.extension_failed"}
    finally:
        await database.close()


@pytest.mark.unit
async def test_a_sqlite_that_cannot_load_extensions_at_all_loses_all_of_them(
    tmp_path: Path, clean_extensions: None, said: Recorded, monkeypatch: pytest.MonkeyPatch
) -> None:
    register_connection_extension("counter", _nothing_to_load)

    async def refuses(self: object, _enabled: bool) -> None:
        raise sqlite3.OperationalError("not enabled")

    monkeypatch.setattr(aiosqlite.Connection, "enable_load_extension", refuses, raising=False)
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database.extensions == frozenset()
        assert {event for event, _ in said.warnings} == {"db.extensions_unavailable"}
    finally:
        await database.close()


@pytest.mark.unit
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM assets",
        "SELECT a.id FROM assets a JOIN asset_locations l ON l.asset_id = a.id",
        "WITH visible AS (SELECT id FROM assets) SELECT id FROM visible",
        "SELECT id FROM asset_locations WHERE folder_id IS NOT NULL",
        "SELECT folder_id, COUNT(*) FROM asset_locations GROUP BY folder_id",
        "-- LIMIT is what this needs one day\nSELECT id FROM assets",
    ],
)
def test_a_read_of_the_whole_library_is_recognised(sql: str) -> None:
    assert is_whole_library_read(sql) is True


@pytest.mark.unit
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM assets WHERE id = ?",
        "SELECT id FROM assets WHERE id = :asset_id",
        "SELECT id FROM assets ORDER BY id LIMIT 50",
        "SELECT COUNT(*) FROM assets",
        "SELECT MAX(added_at) FROM assets",
        "INSERT INTO assets (id) VALUES ('x')",
        "SELECT key, value FROM app_settings",
    ],
)
def test_a_read_that_is_not_the_whole_library_is_left_alone(sql: str) -> None:
    assert is_whole_library_read(sql) is False


@pytest.mark.unit
def test_a_database_with_no_readers_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least one read connection"):
        Database(tmp_path / "test.sqlite3", readers=0)


@pytest.mark.unit
def test_a_data_directory_names_the_file_inside_it(tmp_path: Path) -> None:
    assert Database.for_data_dir(tmp_path).path == tmp_path / db_module.DATABASE_FILENAME


@pytest.mark.unit
async def test_opening_an_open_database_again_changes_nothing(tmp_path: Path) -> None:
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        writer = database._writer

        await database.connect()

        assert database._writer is writer
    finally:
        await database.close()


@pytest.mark.unit
async def test_a_closed_database_refuses_every_way_in(tmp_path: Path) -> None:
    database = Database(tmp_path / "test.sqlite3", readers=1)

    with pytest.raises(DatabaseError, match="not open"):
        await database.resize_readers(2)
    with pytest.raises(DatabaseError, match="not open"):
        async with database.read():
            pass
    with pytest.raises(DatabaseError, match="not open"):
        async with database.sweep("nothing"):
            pass


@pytest.mark.unit
async def test_a_resize_to_nothing_is_refused(tmp_path: Path) -> None:
    database = Database(tmp_path / "test.sqlite3", readers=2)
    await database.connect()
    try:
        with pytest.raises(ValueError, match="at least one read connection"):
            await database.resize_readers(0)
    finally:
        await database.close()


@pytest.mark.unit
async def test_a_whole_read_through_the_lane_comes_back_with_its_rows(tmp_path: Path) -> None:
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        await database.execute("CREATE TABLE things (id INTEGER PRIMARY KEY)")
        await database.execute("INSERT INTO things (id) VALUES (1), (2)")

        rows = await database.sweep_all("SELECT id FROM things ORDER BY id", what="things")

        assert [row["id"] for row in rows] == [1, 2]
        with pytest.raises(DatabaseError):
            await database.sweep_all("DELETE FROM things")
    finally:
        await database.close()


@pytest.mark.unit
def test_a_component_at_version_zero_is_refused() -> None:
    with pytest.raises(ValueError, match="must be 1 or greater"):
        register_schema_initializer("nothing", 0, _no_migration)


async def _no_migration(_connection: Connection, _on_disk: int) -> None:
    return None


@pytest.mark.unit
def test_the_probe_answers_in_a_shape_a_log_line_can_carry() -> None:
    probed = probe_sqlite()

    assert probed.as_dict() == {
        "version": probed.version,
        "fts5": probed.fts5,
        "load_extension": probed.load_extension,
        "wal_reset_fixed": probed.wal_reset_fixed,
    }


@pytest.mark.unit
def test_declaring_a_statement_a_point_read_hands_it_back_and_records_it() -> None:
    declared = point_read("test.by_id", "SELECT v FROM t WHERE id = ?")

    assert declared.sql == "SELECT v FROM t WHERE id = ?"
    assert registered_point_reads()["test.by_id"] is declared


@pytest.mark.unit
def test_the_same_point_read_name_twice_is_refused() -> None:
    point_read("test.by_id", "SELECT v FROM t WHERE id = ?")

    with pytest.raises(ValueError, match="registered twice"):
        point_read("test.by_id", "SELECT v FROM other WHERE id = ?")


@pytest.mark.unit
def test_a_statement_that_binds_nothing_over_the_library_cannot_be_a_point_read() -> None:
    with pytest.raises(ValueError, match="binds no value"):
        point_read("test.everything", "SELECT id FROM assets")
    with pytest.raises(ValueError, match="binds no value"):
        point_read("test.joined", "SELECT r.id FROM library_roots r JOIN folders f ON 1")


@pytest.mark.unit
def test_a_small_table_read_whole_can_be_a_point_read(clean_registry: None) -> None:
    declared = point_read("test.small", "SELECT v FROM t")
    assert registered_point_reads()["test.small"] is declared


@pytest.mark.unit
def test_a_comment_holding_a_placeholder_does_not_make_a_statement_a_question() -> None:
    with pytest.raises(ValueError, match="binds no value"):
        point_read("test.commented", "SELECT id FROM assets -- takes no ? at all")


@pytest.mark.unit
def test_the_registry_is_copied_rather_than_handed_out(clean_registry: None) -> None:
    point_read("test.by_id", "SELECT v FROM t WHERE id = ?")
    taken = registered_point_reads()
    taken.clear()

    assert "test.by_id" in registered_point_reads()


@pytest.mark.unit
async def test_a_point_read_runs_on_the_loop_when_the_disk_is_fast_enough(tmp_path: Path) -> None:
    declared = point_read("test.by_id", "SELECT v FROM t WHERE id = ?")
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database.point_reads_inline, "a temporary directory should be fast enough"
        async with database.write() as connection:
            await connection.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v INTEGER)")
            await connection.execute("INSERT INTO t VALUES ('a', 1)")

        await until(
            lambda: database._inline(declared) is not None, "the inline connection caught up"
        )
        row = await database.fetch_one(declared, ("a",))
        rows = await database.fetch_all(declared, ("a",))
    finally:
        await database.close()

    assert row is not None
    assert row["v"] == 1
    assert [dict(one) for one in rows] == [{"v": 1}]


@pytest.mark.unit
async def test_a_read_from_another_thread_takes_the_driver_rather_than_the_connection(
    tmp_path: Path,
) -> None:
    declared = point_read("test.by_id", "SELECT v FROM t WHERE id = ?")
    database = Database(tmp_path / "test.sqlite3", readers=1)
    await database.connect()
    try:
        assert database._inline(declared) is not None
        database._point_thread = -1
        assert database._inline(declared) is None

        async with database.write() as connection:
            await connection.execute("CREATE TABLE t (id TEXT PRIMARY KEY, v INTEGER)")
            await connection.execute("INSERT INTO t VALUES ('a', 1)")
        row = await database.fetch_one(declared, ("a",))
    finally:
        await database.close()

    assert row is not None and row["v"] == 1


@pytest.mark.unit
def test_the_probe_measures_a_real_read_of_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_path = tmp_path / "probe.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
    connection.commit()
    connection.close()
    opened: list[str] = []
    ran: list[str] = []
    real_connect = sqlite3.connect

    def connect(target: str, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        opened.append(str(target))
        probe: sqlite3.Connection = real_connect(target, *args, **kwargs)
        probe.set_trace_callback(ran.append)
        return probe

    monkeypatch.setattr(sqlite3, "connect", connect)
    measured = db_module.time_a_point_read(database_path)

    assert 0 < measured < float("inf")
    assert opened == [db_module._read_only_uri(database_path)]
    reads = db_module._PROBE_WARMUP_READS + db_module._PROBE_READS
    assert ran.count(db_module._PROBE_STATEMENT) == reads


@pytest.mark.unit
def test_the_probe_statement_reads_the_database_rather_than_a_constant() -> None:
    read_from: list[str] = []

    def authorizer(action: int, first: str | None, *_rest: object) -> int:
        if action == sqlite3.SQLITE_READ and first is not None:
            read_from.append(first)
        return sqlite3.SQLITE_OK

    connection = sqlite3.connect(":memory:")
    try:
        connection.set_authorizer(authorizer)
        connection.execute(db_module._PROBE_STATEMENT).fetchall()
    finally:
        connection.close()

    assert read_from, (
        "the probe statement reads nothing, so it measures the interpreter rather than the disk "
        "and would allow point reads onto the loop on any machine at all."
    )


async def test_work_registered_in_a_write_runs_once_it_has_committed(tmp_path: Path) -> None:
    done: list[str] = []
    database = Database(tmp_path / "after.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE note (id TEXT)")
            after_commit(lambda: done.append("ran"))
            assert done == []
        assert done == ["ran"]
    finally:
        await database.close()


async def test_work_registered_in_a_write_that_failed_never_runs(tmp_path: Path) -> None:
    done: list[str] = []
    database = Database(tmp_path / "after.sqlite3")
    await database.connect()
    try:
        with pytest.raises(RuntimeError, match="deliberate"):
            async with database.write() as connection:
                await connection.execute("CREATE TABLE note (id TEXT)")
                after_commit(lambda: done.append("ran"))
                raise RuntimeError("deliberate")
        assert done == []
    finally:
        await database.close()


async def test_registering_work_outside_a_write_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DatabaseError, match="outside a write"):
        after_commit(lambda: None)


async def test_the_writer_is_free_before_the_work_runs(tmp_path: Path) -> None:
    database = Database(tmp_path / "after.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE note (id TEXT)")

        held: list[bool] = []
        async with database.write() as connection:
            after_commit(lambda: held.append(database._write_lock.locked()))
        assert held == [False]
    finally:
        await database.close()


async def test_one_failing_piece_of_work_does_not_stop_the_rest(tmp_path: Path) -> None:
    done: list[str] = []

    def explode() -> None:
        raise RuntimeError("deliberate")

    database = Database(tmp_path / "after.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE note (id TEXT)")
            after_commit(explode)
            after_commit(lambda: done.append("ran"))
        assert done == ["ran"]
    finally:
        await database.close()


async def test_two_writes_do_not_see_each_other_s_work(tmp_path: Path) -> None:
    done: list[str] = []
    database = Database(tmp_path / "after.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute("CREATE TABLE note (id TEXT)")
            after_commit(lambda: done.append("first"))
        async with database.write() as connection:
            await connection.execute("INSERT INTO note (id) VALUES ('x')")
        assert done == ["first"]
    finally:
        await database.close()


@pytest.mark.unit
async def test_a_database_with_no_extensions_registered_opens_with_none(
    tmp_path: Path, clean_extensions: None
) -> None:
    database = Database(tmp_path / "plain.sqlite3")
    await database.connect()
    try:
        assert database.extensions == frozenset()
    finally:
        await database.close()


async def test_the_row_of_a_count_is_read_with_no_guard(temp_db: Database) -> None:
    counted = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM sqlite_master")
    assert int(sole_row(counted)["n"]) >= 0

    none = await temp_db.fetch_one("SELECT name FROM sqlite_master WHERE 0")
    with pytest.raises(LookupError, match="always answers one row"):
        sole_row(none)
