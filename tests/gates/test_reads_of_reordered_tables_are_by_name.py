# SPDX-License-Identifier: AGPL-3.0-or-later
"""An all-column read of a table whose columns sit in another order in an older library is looked at.

A column an existing library gains by `ALTER TABLE` lands at the end of its table, while a new
library's CREATE names it where it reads best. The tests run on new libraries and people run
libraries brought forward, so a `SELECT *` whose row is read by position would pass every test and
read the wrong column in a library made by an earlier release.

For each release kept beside the upgrade test, this brings its library forward and finds the tables
whose column order differs from a new library's. Every `SELECT * FROM` such a table in the product
must be counted in `BY_NAME`, where an entry means a person read what is done with its rows and
found them read by name.

This forces the look; it does not replace it. Nothing here follows a row to the code that reads it.
"""

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections import Counter
from pathlib import Path

import pytest

import sift.main  # noqa: F401 (imported so every component registers itself)
from sift.kernel.db import Database
from tests.integration.test_a_library_from_the_last_release_comes_forward import (
    RELEASED,
    _the_last_release,
)

pytestmark = pytest.mark.gate

SOURCE = Path(__file__).parents[2] / "src" / "sift"

#: (file, table): how many all-column reads of the table the file holds, each read by name.
BY_NAME: dict[tuple[str, str], int] = {
    # `_decision` makes a mapping of the row and takes each field by its name.
    ("slices/workbench/store.py", "workbench_decisions"): 2,
}

_ALL_COLUMNS = re.compile(r"SELECT\s+(?:\w+\.)?\*\s+FROM\s+(\w+)", re.IGNORECASE)


def all_column_reads(source: Path = SOURCE) -> Counter[tuple[str, str]]:
    """Every `SELECT * FROM table` in the product, counted by file and table."""
    found: Counter[tuple[str, str]] = Counter()
    for path in sorted(source.rglob("*.py")):
        inside = path.relative_to(source)
        if "tests" in inside.parts or inside.parts[0] == "testing":
            continue
        for table in _ALL_COLUMNS.findall(path.read_text(encoding="utf-8")):
            found[(inside.as_posix(), table)] += 1
    return found


def _column_order(path: Path) -> dict[str, list[str]]:
    connection = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
    try:
        tables = [
            str(name)
            for (name,) in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        ]
        return {
            table: [
                str(row[1])
                for row in connection.execute("SELECT * FROM pragma_table_xinfo(?)", (table,))
            ]
            for table in tables
        }
    finally:
        connection.close()


async def _booted(path: Path) -> dict[str, list[str]]:
    database = Database(path)
    await database.connect()
    try:
        await database.initialize_schema()
    finally:
        await database.close()
    return _column_order(path)


def reordered(new: dict[str, list[str]], older: dict[str, list[str]]) -> set[str]:
    """The tables both hold whose columns sit in another order."""
    return {table for table, columns in new.items() if older.get(table, columns) != columns}


async def test_every_all_column_read_of_a_reordered_table_is_counted(tmp_path: Path) -> None:
    new = await _booted(tmp_path / "new.sqlite3")
    moved: set[str] = set()
    for released in RELEASED:
        path = tmp_path / f"{released.name}.sqlite3"
        _the_last_release(path, released)
        moved |= reordered(new, await _booted(path))

    reads = {key: count for key, count in all_column_reads().items() if key[1] in moved}
    unread = {key: count for key, count in reads.items() if BY_NAME.get(key) != count}
    assert unread == {}, "read what is done with these rows, then count them in BY_NAME"
    assert {key for key in BY_NAME if key not in reads} == set(), "no longer a read to count"


def test_a_read_is_found_whatever_its_spacing_and_alias(tmp_path: Path) -> None:
    (tmp_path / "slices").mkdir()
    (tmp_path / "slices" / "one.py").write_text(
        'A = "SELECT * FROM plays WHERE id = ?"\nB = """\nselect p.*\n  from plays p\n"""\n'
        'C = "SELECT COUNT(*) FROM plays"\n',
        encoding="utf-8",
    )
    (tmp_path / "slices" / "tests").mkdir()
    (tmp_path / "slices" / "tests" / "test_one.py").write_text(
        'D = "SELECT * FROM plays"\n', encoding="utf-8"
    )
    assert all_column_reads(tmp_path) == {("slices/one.py", "plays"): 2}


def test_a_table_is_reordered_only_where_both_hold_it_in_another_order() -> None:
    new = {"plays": ["id", "about", "at"], "songs": ["id"], "made_later": ["id"]}
    older = {"plays": ["id", "at", "about"], "songs": ["id"]}
    assert reordered(new, older) == {"plays"}
