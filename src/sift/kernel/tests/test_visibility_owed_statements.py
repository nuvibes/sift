# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every statement reading a kept count is one the engine takes while a reader is owed a loss."""

from __future__ import annotations

import importlib
import pkgutil
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
from collections.abc import Iterator
from pathlib import Path

import sift
from sift.kernel.access import visibility
from sift.kernel.access.constraints import ENTITY_FACETS
from sift.kernel.access.repository import assets, entities
from sift.kernel.access.repository.read_closest_pages import rest_query
from sift.kernel.access.repository.their_facets import counts_first
from sift.kernel.db import Database
from sift.kernel.db_two_texts import OPENS, _both, _first

#: How deep a statement may be once the engine has written in its views, and each table named in
#: its WITH again at every use. It refuses one deeper than a thousand.
DEEPEST = 850
_HOLDS_A_MARKER = re.compile(r"<<\w+>>|\{\{?\w+\}")
_OWED = "INSERT INTO visibility_owing (user_id) SELECT id FROM users LIMIT 1"
_READER = (
    "INSERT INTO users (id, username, role, password_hash, created_at)"
    " VALUES ('u', 'u', 'guest', '', 0)"
)


class _Nothing(dict[str, None]):
    def __missing__(self, _name: str) -> None:
        return None


def _texts(value: object, depth: int = 0) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif depth < 5 and isinstance(value, dict | list | tuple):
        for one in value.values() if isinstance(value, dict) else value:
            yield from _texts(one, depth + 1)
    elif isinstance(sql := getattr(value, "sql", None), str):
        yield sql


def _statements() -> dict[str, str]:
    """Every whole statement a module holds that reads a kept count, by where it is."""
    for one in pkgutil.walk_packages(sift.__path__, "sift."):
        if ".tests" not in one.name and not one.name.endswith("__main__"):
            importlib.import_module(one.name)
    found: dict[str, str] = {}
    for name, module in sorted(sys.modules.items()):
        if name.startswith("sift.") and ".tests" not in name and "testing" not in name:
            for held, value in vars(module).items():
                for sql in _texts(value) if not isinstance(value, type) else ():
                    starts = sql.lstrip().startswith(("SELECT", "WITH"))
                    if OPENS in sql and starts and not _HOLDS_A_MARKER.search(sql):
                        found.setdefault(sql, f"{name}.{held}")
    return {f"{where} {at}": sql for at, (sql, where) in enumerate(found.items())}


#: A file filter and a row filter, so a builder writes the form that holds them.
_FILES_ASKED, _ROWS_ASKED = "a.size_bytes >= 0", "1 = 1 AND 2 = 2"


def _built() -> dict[str, str]:
    """The statements a function puts together as it is asked, which no module holds."""
    found = {
        "rest_query": rest_query(by_list=False),
        "rest_query by list": rest_query(by_list=True),
        "pile page": assets.waiting_pile_page_query(),
        "pile count": assets.waiting_pile_count_query(),
        "pile position": assets.waiting_pile_position_query(),
    }
    for wall in ("people", "sites", "tags", "collections", "photo_sets", "songs", "usernames"):
        page, position = getattr(entities, f"{wall}_query"), getattr(entities, f"{wall}_position")
        # The Usernames wall has no filter of its rows.
        rows = () if wall == "usernames" else (_ROWS_ASKED,)
        for files in ("1", _FILES_ASKED):
            found[f"{wall} {files}"] = page(files, *rows)
            found[f"{wall} at {files}"] = position(files, *rows)
        found[f"{wall} plain"] = page("1", plain="name_az")
    for subject, facets in ENTITY_FACETS.items():
        for key, facet in facets.items():
            for files in ("1", _FILES_ASKED):
                for how in ({}, {"matched": True}, {"among": True}):
                    if (not how.get("matched") or facet.label) and (
                        not how.get("among") or facet.coded
                    ):
                        found[f"{subject} by {key} {files} {how}"] = entities.entity_facet_query(
                            subject, key, files, _ROWS_ASKED, **how
                        )
    for where, sql in _statements().items():
        if re.search(r"facets(_\w+)?\.", where):
            try:
                found[f"for a guest {where}"] = counts_first(sql)
            except ValueError:
                continue
    return {where: sql for where, sql in found.items() if OPENS in sql}


def _bound(sql: str) -> object:
    bare = re.sub(r"'[^']*'|--[^\n]*", "", sql)
    numbered = [int(one) for one in re.findall(r"\?(\d+)", bare)]
    if numbered or "?" in bare:
        return [None] * (max(numbered, default=0) + len(re.findall(r"\?(?!\d)", bare)))
    return _Nothing()


async def test_every_statement_compiles_while_a_reader_is_owed(tmp_path: Path) -> None:
    # Every module is read first, so the library has every table they name.
    held, built = _statements(), _built()
    database = Database(tmp_path / "library.sqlite3", readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        refused = await _refused(database, held | built)
    finally:
        await database.close()
    assert len(held) > 450 and any("history_feed" in where for where in held)
    assert len(built) > 150
    assert refused == {}


def test_no_page_of_history_adds_up_what_is_owed() -> None:
    """A line asks whether a thing is all in Hidden, never how many files it has: summed, one page
    read every file a large hide took. A Site's usernames say how many."""
    of_history = {
        where: sql
        for where, sql in ((where, _both(sql)[2]) for where, sql in _statements().items())
        if re.search(r"access\.(history_|group_things)", where)
    }
    assert len(of_history) > 25
    assert not [
        where
        for where, sql in of_history.items()
        if "visibility_due_" in sql and "history_usernames" not in where
    ]


async def _refused(database: Database, found: dict[str, str]) -> dict[str, str]:
    """What the engine will not compile, with room to spare."""
    refused: dict[str, str] = {}

    def explained(connection: sqlite3.Connection) -> None:
        before = connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, DEEPEST)
        for where, sql in found.items():
            sql = sql.replace("(?*)", "(SELECT ?)")
            for owed in (_both(sql)[2], *(asked for _, asked in _first(sql))):
                try:
                    # nosemgrep: sift-no-string-built-sql (a statement of the source's own)
                    connection.execute("EXPLAIN " + owed, _bound(owed))  # type: ignore[arg-type]
                except sqlite3.Error as error:
                    # A piece another module ends.
                    if str(error) != "incomplete input":
                        refused[where] = str(error)
        connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, before)

    async with database.read() as connection:
        await connection._execute(explained, connection._conn)  # type: ignore[no-untyped-call]
    return refused


_THERE = (
    "SELECT name FROM sqlite_master WHERE name LIKE 'visibility_due_%' OR name = 'visibility_owing'"
)


async def test_a_library_at_version_forty_gains_what_is_owed_without_a_rebuild(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    made = {str(row["name"]) for row in await temp_db.fetch_all(_THERE)}
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        for name in made - {"visibility_owing"}:
            # A name read from the schema just above.
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(f"DROP VIEW {name}")
        await connection.execute("DROP TABLE visibility_owing")
        await visibility.initialize(connection, 40)
        assert await visibility.differences(connection) == []
    assert {str(row["name"]) for row in await temp_db.fetch_all(_THERE)} == made
    assert len(made) > 40


async def test_a_view_of_another_build_is_written_again_as_the_library_opens(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    asked = "SELECT sql FROM sqlite_master WHERE name = 'visibility_due_tag'"
    [made] = await temp_db.fetch_all(asked)
    async with temp_db.write() as connection:
        await connection.execute("DROP VIEW visibility_due_tag")
        await connection.execute("CREATE VIEW visibility_due_tag AS SELECT 1 AS user_id")
        await connection.execute("CREATE VIEW visibility_due_gone AS SELECT 1 AS user_id")
        await visibility.keep_true(connection)
    [again] = await temp_db.fetch_all(asked)
    assert again["sql"] == made["sql"]
    assert "visibility_due_gone" not in {
        str(row["name"]) for row in await temp_db.fetch_all(_THERE)
    }


_STEPS = re.compile(r";\s*(?=(?:INSERT|UPDATE|DELETE|SELECT|REPLACE|WITH)\b|$)")
_OF_THE_ROW = re.compile(r"\b(?:OLD|NEW)\.\w+", re.IGNORECASE)
_INDEXED = re.compile(r"SEARCH (\w+) USING AUTOMATIC")
#: What a trigger may index as it runs: a list the statement itself works out, which has no key. Each
#: is as long as said, on a library of 318,067 files.
_WORKED_OUT = {
    "reach_up": "each Site with the Sites above it, 1.1 ms of a removed copy's 3.3",
    "then_up": "the same, as the Sites stood before a move",
    "above": "the Sites above the one that moved",
    "l": "the places of the files the write touches",
}


async def test_no_trigger_indexes_a_table_for_a_row(tmp_path: Path) -> None:
    """A trigger runs for each row a write touches. A plan that indexes a table there says its key is
    missing or unused, and indexes it again for every row: over what was owed, the removal of a
    folder of 7,579 files held the library for 31 minutes."""
    _statements()  # Every module read, so the library has every trigger they declare.
    path = tmp_path / "library.sqlite3"
    database = Database(path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    tables, worked_out, read, unread = [], set(), 0, []
    connection = sqlite3.connect(path)
    try:
        for name, body in connection.execute(
            "SELECT name, substr(sql, instr(sql, 'BEGIN') + 5) FROM sqlite_master"
            " WHERE type = 'trigger'"
        ).fetchall():
            for step in filter(None, map(str.strip, _STEPS.split(body[: body.rindex("END")]))):
                try:
                    # nosemgrep: sift-no-string-built-sql (the library's own triggers)
                    plan = connection.execute(
                        # nosemgrep: sift-no-string-built-sql (the library's own triggers)
                        "EXPLAIN QUERY PLAN " + _OF_THE_ROW.sub("NULL", step)
                    ).fetchall()
                except sqlite3.Error as refused:
                    unread.append(f"{name}: {refused}")
                    continue
                read += 1
                for asked in filter(None, (_INDEXED.match(row[3]) for row in plan)):
                    said = asked.group(1)
                    if re.search(rf"\)\s+(?:AS\s+)?{said}\b|\b{said}\s*\([^)]*\)\s+AS\s*\(", step):
                        worked_out.add(said)
                    else:
                        tables.append(f"{name}: {asked.string}")
    finally:
        connection.close()
    assert read > 1_500, "the steps of the triggers were not found"
    assert unread == [], "a step this cannot read is a step it does not check"
    assert tables == []
    assert worked_out <= _WORKED_OUT.keys()
