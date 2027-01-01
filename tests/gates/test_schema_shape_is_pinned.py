# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401
from sift.kernel.db import Database, library_database, registered_components
from sift.kernel.version import app_version

pytestmark = pytest.mark.gate

PIN = Path(__file__).parent / "schema_shape.json"
SETS_OFF = Path(__file__).parent / "what_a_table_sets_off.json"

_FTS5_SHADOWS = ("data", "idx", "content", "docsize", "config")

MADE_ON_FIRST_USE = ("semantic_frames", "semantic_files")

RUNNING_RELEASE_HELD_IN = (("version_booted", "version"),)
RUNNING_RELEASE = "the running release"

_CONSTRAINT_WORDS = frozenset({"constraint", "primary", "unique", "check", "foreign"})

_TWO_CHARACTER_OPERATORS = ("<=", ">=", "<>", "!=", "==", "||", "<<", ">>", "->")


def tokens(sql: str) -> list[str]:
    out: list[str] = []
    at, end = 0, len(sql)
    while at < end:
        char = sql[at]
        if char.isspace():
            at += 1
        elif sql.startswith("--", at):
            newline = sql.find("\n", at)
            at = end if newline < 0 else newline + 1
        elif sql.startswith("/*", at):
            close = sql.find("*/", at + 2)
            at = end if close < 0 else close + 2
        elif char == "'":
            close = at + 1
            while True:
                close = sql.find("'", close)
                if close < 0 or not sql.startswith("''", close):
                    break
                close += 2
            close = end - 1 if close < 0 else close
            out.append(sql[at : close + 1])
            at = close + 1
        elif char in '"`[':
            close = sql.find("]" if char == "[" else char, at + 1)
            out.append(sql[at + 1 : close].lower())
            at = close + 1
        elif char.isalnum() or char == "_":
            stop = at
            while stop < end and (sql[stop].isalnum() or sql[stop] in "_$"):
                stop += 1
            out.append(sql[at:stop].lower())
            at = stop
        elif sql[at : at + 2] in _TWO_CHARACTER_OPERATORS:
            out.append(sql[at : at + 2])
            at += 2
        else:
            out.append(char)
            at += 1
    return out


def _table(sql: str) -> dict[str, Any]:
    words = tokens(sql)
    items: list[list[str]] = [[]]
    depth = 0
    tail: list[str] = []
    for position, word in enumerate(words):
        if word == "(":
            depth += 1
            if depth == 1:
                continue
        elif word == ")":
            depth -= 1
            if depth == 0:
                tail = words[position + 1 :]
                break
        if depth == 1 and word == ",":
            items.append([])
        elif depth >= 1:
            items[-1].append(word)
    columns = {item[0]: " ".join(item[1:]) for item in items if item[0] not in _CONSTRAINT_WORDS}
    constraints = sorted(" ".join(item) for item in items if item[0] in _CONSTRAINT_WORDS)
    return {"columns": columns, "constraints": constraints, "options": " ".join(tail)}


def _rows(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    cursor = connection.execute(f'SELECT * FROM "{table}"')  # noqa: S608  # nosemgrep: sift-no-string-built-sql
    names = [column[0] for column in cursor.description]
    found = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    return sorted(found, key=lambda row: json.dumps(row, sort_keys=True, default=str))


def describe(connection: sqlite3.Connection, *, with_rows: bool = True) -> dict[str, Any]:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master"
        " WHERE name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY type, name"
    ).fetchall()
    virtual = {name for kind, name, _on, sql in rows if kind == "table" and _is_virtual(sql)}
    shadows = {f"{name}_{suffix}" for name in virtual for suffix in _FTS5_SHADOWS}
    first_use = tuple(f"{name}_" for name in MADE_ON_FIRST_USE)
    shape: dict[str, Any] = {
        "tables": {},
        "virtual": {},
        "indexes": {},
        "triggers": {},
        "views": {},
        "rows": {},
    }
    for kind, name, on, sql in rows:
        if name in shadows or name in MADE_ON_FIRST_USE or name.startswith(first_use):
            continue
        if kind == "table" and name in virtual:
            shape["virtual"][name] = " ".join(tokens(sql))
        elif kind == "table":
            shape["tables"][name] = _table(sql)
            held = _rows(connection, name) if with_rows and name != "schema_version" else []
            if held:
                shape["rows"][name] = held
        elif kind == "trigger":
            shape["triggers"][name] = on
        elif kind == "index":
            shape["indexes"][name] = " ".join(tokens(sql))
        else:
            shape["views"][name] = " ".join(tokens(sql))
    return shape


def _is_virtual(sql: str) -> bool:
    return tokens(sql)[:3] == ["create", "virtual", "table"]


def _written_by(body: list[str]) -> list[str]:
    found = set()
    for at, word in enumerate(body):
        before = body[at - 1] if at else ";"
        if word == "into" or (word == "from" and before == "delete"):
            found.add(body[at + 1])
        elif word == "update" and before in ("begin", ";"):
            found.add(body[at + 3] if body[at + 1] == "or" else body[at + 1])
    return sorted(found)


def set_off_by(connection: sqlite3.Connection) -> dict[str, dict[str, dict[str, list[str]]]]:
    found: dict[str, dict[str, dict[str, list[str]]]] = {}
    for name, table, sql in connection.execute(
        "SELECT name, tbl_name, sql FROM sqlite_master WHERE type = 'trigger'"
    ):
        words = tokens(sql)
        begins = words.index("begin")
        head = words[words.index(str(name).lower()) + 1 : begins]
        when = " ".join(head[: head.index("on")]).replace(" , ", ", ")
        found.setdefault(str(table), {}).setdefault(when, {})[str(name)] = _written_by(
            words[begins:]
        )
    return found


def differences(pinned: Any, actual: Any, path: str = "") -> list[str]:
    if isinstance(pinned, dict) and isinstance(actual, dict):
        found: list[str] = []
        for key in sorted(set(pinned) | set(actual)):
            if key not in actual:
                found.append(f"{path}/{key} is pinned and missing: {pinned[key]}")
            elif key not in pinned:
                found.append(f"{path}/{key} is new: {actual[key]}")
            else:
                found.extend(differences(pinned[key], actual[key], f"{path}/{key}"))
        return found
    if pinned != actual:
        return [f"{path} changed\n      pinned: {pinned}\n      actual: {actual}"]
    return []


def _versions(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute("SELECT component, version FROM schema_version").fetchall()
    return {str(name): int(version) for name, version in rows}


async def _new_library(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    target = tmp_path / "new.sqlite3"
    database = Database(target)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    connection = sqlite3.connect(f"{target.absolute().as_uri()}?mode=ro", uri=True)
    try:
        shape = {"versions": _versions(connection), **describe(connection)}
        set_off = set_off_by(connection)
    finally:
        connection.close()
    for table, column in RUNNING_RELEASE_HELD_IN:
        for row in shape["rows"].get(table, []):
            if row.get(column) == app_version():
                row[column] = RUNNING_RELEASE
    return shape, set_off


def _pinned() -> dict[str, Any]:
    pinned: dict[str, Any] = json.loads(PIN.read_text(encoding="utf-8"))
    return pinned


def written(shape: dict[str, Any]) -> str:
    return json.dumps(shape, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def unversioned(pinned: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    return differences(pinned, actual) if pinned["versions"] == actual["versions"] else []


@pytest.mark.regression
async def test_a_new_library_has_the_pinned_schema(tmp_path: Path) -> None:
    shape, set_off = await _new_library(tmp_path)
    found = differences(_pinned(), shape)
    registered = {name: one.version for name, one in registered_components().items()}
    assert not found, (
        "the schema a new library gets is not the pinned one. An existing library will NOT get a "
        "change to a CREATE, because CREATE ... IF NOT EXISTS does not look inside a table it "
        "finds.\n\n  "
        + "\n  ".join(found)
        + "\n\nTo fix: raise the version of the component that owns it, add an independent "
        "`if 0 < on_disk < N:` step that brings an existing library across, and write the pin with "
        "`python -m tests.gates.test_schema_shape_is_pinned` (the versions registered now are "
        f"{json.dumps(registered, sort_keys=True)})."
    )
    moved = differences(json.loads(SETS_OFF.read_text(encoding="utf-8")), set_off)
    assert not moved, (
        f"{SETS_OFF.name} says what each change of a table sets off, and no longer does:\n  "
        + "\n  ".join(moved)
        + "\n\nWrite it with `python -m tests.gates.test_schema_shape_is_pinned`."
    )


LIBRARY_TO_READ = "PYTEST_SIFT_LIBRARY"


@pytest.mark.regression
def test_the_library_here_has_the_pinned_schema() -> None:
    named = os.environ.get(LIBRARY_TO_READ, "")
    if not named:
        pytest.skip(f"{LIBRARY_TO_READ} names no library, so no library is opened")
    database = library_database(Path(named))
    if not database.is_file():
        pytest.skip(f"no library at {database}, so nothing to compare")
    connection = sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro", uri=True)
    try:
        versions = _versions(connection)
        if versions != _pinned()["versions"]:
            pytest.skip(
                "the installed library is at other versions than the pin, so its next start brings "
                "it forward and there is nothing to compare yet"
            )
        here = describe(connection, with_rows=False)
    finally:
        connection.close()
    pinned = {key: value for key, value in _pinned().items() if key not in ("versions", "rows")}
    found = differences(pinned, {key: value for key, value in here.items() if key != "rows"})
    assert not found, (
        "the installed library is at the pinned versions and does not have the pinned schema. A "
        "step is owed that brings a library at these versions to the shape a new one gets:\n  "
        + "\n  ".join(found)
    )


def _described(*statements: str) -> dict[str, Any]:
    connection = sqlite3.connect(":memory:")
    try:
        for statement in statements:
            connection.execute(statement)
        return describe(connection)
    finally:
        connection.close()


def test_column_order_quoting_and_comments_do_not_count() -> None:
    made = _described(
        "CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT NOT NULL, added INTEGER,"
        " CHECK (added >= 0))"
    )
    altered = _described(
        'CREATE TABLE "t" (\n  id TEXT PRIMARY KEY, -- the key\n  added INTEGER,\n'
        "  CHECK (added >= 0)\n)",
        "ALTER TABLE t ADD COLUMN name TEXT NOT NULL DEFAULT ''",
    )
    assert differences(made, made) == []
    assert differences(made, altered) == [
        "/tables/t/columns/name changed\n      pinned: text not null\n"
        "      actual: text not null default ''"
    ], "only the default a column added by ALTER must carry may differ"


def test_the_pin_notices_a_renamed_column_and_a_changed_constraint() -> None:
    pinned = _described("CREATE TABLE face_scans (id TEXT PRIMARY KEY, recognizer TEXT)")
    renamed = _described("CREATE TABLE face_scans (id TEXT PRIMARY KEY, recogniser TEXT)")
    checked = _described(
        "CREATE TABLE face_scans (id TEXT PRIMARY KEY,"
        " recognizer TEXT CHECK (recognizer IN ('a','b')))"
    )
    assert differences(pinned, renamed) == [
        "/tables/face_scans/columns/recogniser is new: text",
        "/tables/face_scans/columns/recognizer is pinned and missing: text",
    ]
    assert [line.split(" changed")[0] for line in differences(pinned, checked)] == [
        "/tables/face_scans/columns/recognizer"
    ]
    held_once = _described(
        "CREATE TABLE face_scans (id TEXT PRIMARY KEY, recognizer TEXT, UNIQUE (recognizer))"
    )
    assert [line.split(" changed")[0] for line in differences(pinned, held_once)] == [
        "/tables/face_scans/constraints"
    ]


def test_a_trigger_is_pinned_by_its_table_and_not_its_body() -> None:
    table = "CREATE TABLE t (id TEXT PRIMARY KEY, n INTEGER)"
    one = _described(table, "CREATE TRIGGER t_in AFTER INSERT ON t BEGIN SELECT 1; END")
    other_body = _described(table, "CREATE TRIGGER t_in AFTER INSERT ON t BEGIN SELECT 2; END")
    extra = _described(
        table,
        "CREATE TRIGGER t_in AFTER INSERT ON t BEGIN SELECT 1; END",
        "CREATE TRIGGER t_out AFTER DELETE ON t BEGIN SELECT 1; END",
    )
    assert differences(one, other_body) == []
    assert differences(one, extra) == ["/triggers/t_out is new: t"]


def test_what_a_trigger_writes_is_read_from_its_body() -> None:
    connection = sqlite3.connect(":memory:")
    for statement in (
        "CREATE TABLE t (id, n, m)",
        "CREATE TABLE u (id)",
        "CREATE TABLE v (id)",
        "CREATE TRIGGER follows AFTER UPDATE OF n, m ON t WHEN NEW.n > 1 BEGIN"
        " DELETE FROM u WHERE id = OLD.id; INSERT OR IGNORE INTO v SELECT id FROM u;"
        " UPDATE OR REPLACE u SET id = 1; END",
        "CREATE TRIGGER refuses BEFORE DELETE ON t BEGIN SELECT RAISE(ABORT, 'no'); END",
    ):
        connection.execute(statement)
    found = set_off_by(connection)
    connection.close()
    assert found == {
        "t": {
            "after update of n, m": {"follows": ["u", "v"]},
            "before delete": {"refuses": []},
        }
    }


def test_the_pin_is_written_in_one_order_and_only_with_a_version() -> None:
    assert PIN.read_text(encoding="utf-8") == written(_pinned())
    before = {"versions": {"faces": 1}, "tables": {"t": "one"}}
    assert unversioned(before, before | {"tables": {"t": "two"}})
    assert not unversioned(before, {"versions": {"faces": 2}, "tables": {"t": "two"}})


def main() -> str | None:
    with tempfile.TemporaryDirectory() as folder:
        actual, set_off = asyncio.run(_new_library(Path(folder)))
    SETS_OFF.write_text(written(set_off), encoding="utf-8", newline="\n")
    if found := unversioned(_pinned(), actual):
        return "The schema changed and no component's version moved:\n  " + "\n  ".join(found)
    PIN.write_text(written(actual), encoding="utf-8", newline="\n")
    return None


if __name__ == "__main__":
    sys.exit(main())
