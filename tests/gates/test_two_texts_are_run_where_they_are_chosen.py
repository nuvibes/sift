# SPDX-License-Identifier: AGPL-3.0-or-later
"""A statement of two texts (`db_two_texts`) reaches the library through a connection that chooses
between them in the read's own snapshot, and no other connection reads what it reads.

Any other connection refuses such a statement: its marks are no SQL. What could still go round it
is a connection opened without the choice, a mark written by hand, or a choice made apart from the
read, which `test_db_two_texts` holds to one snapshot with a write between the two."""

from __future__ import annotations

import ast
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel.db_two_texts import OPENS, Choosing

pytestmark = [pytest.mark.gate, pytest.mark.unit]

SOURCE = Path(__file__).resolve().parents[2] / "src" / "sift"
THE_DOOR = "kernel/db_two_texts.py"
#: The one module that writes a statement of two texts.
WRITES_THEM = "kernel/access/kept_counts.py"

#: How many connections of a module read none of the kept counts, and what they are for.
OTHERS = {
    "kernel/db_capabilities.py": (1, "what the engine can do, asked in memory"),
    "kernel/db_damage.py": (1, "the check for damage"),
    "kernel/db_library.py": (7, "a file asked whether it is a library, and a copy of one"),
    "kernel/db_memory_counter.py": (1, "the memory counter, asked in memory"),
    "kernel/db_readers.py": (1, "the check of the whole file"),
    "kernel/db_repair.py": (4, "a damaged library written out again"),
    "slices/backup/service.py": (3, "a backup checked, and a copy made of the library"),
    "slices/stash_migration/reader.py": (3, "another application's library"),
    "testing/prepared_steps.py": (1, "the library every test database is given, kept in memory"),
    "testing/statement_asks.py": (1, "the made library given a group and two saved searches"),
    "testing/statement_ledger.py": (1, "the made library given its last rows"),
    "testing/statement_plans.py": (1, "a statement explained as it ran"),
    "testing/writes.py": (1, "how many values a statement binds, asked in memory"),
}


def opened_in(source: str) -> Iterator[tuple[int, bool]]:
    """Each connection a module opens, with its line, and whether it chooses."""
    tree = ast.parse(source)
    from_sqlite = {
        one.asname or one.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module in {"sqlite3", "aiosqlite"}
        for one in node.names
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = ast.unparse(node.func)
        if name in {"sqlite3.connect", "aiosqlite.connect", "sqlite3.Connection"} or (
            name in from_sqlite and name in {"connect", "Connection"}
        ):
            given = {one.arg: ast.unparse(one.value) for one in node.keywords}
            yield node.lineno, given.get("factory") == "Choosing"
        elif name == "aiosqlite.Connection":
            # Given what opens it: a `sqlite3.connect`, which is read above.
            opens = [ast.unparse(one) for one in ast.walk(node) if isinstance(one, ast.Call)]
            if not any(one.startswith("sqlite3.connect(") for one in opens):
                yield node.lineno, False


def _modules() -> Iterator[tuple[str, str]]:
    for path in sorted(SOURCE.rglob("*.py")):
        if "tests" not in path.parts:
            yield path.relative_to(SOURCE).as_posix(), path.read_text(encoding="utf-8")


def test_every_connection_on_a_library_chooses() -> None:
    opened = {name: list(opened_in(source)) for name, source in _modules()}
    guilty = {
        name: [line for line, chooses in found if not chooses]
        for name, found in opened.items()
        if sum(not chooses for _line, chooses in found) != OTHERS.get(name, (0, ""))[0]
    }
    assert not guilty, (
        "these open a connection that cannot read a kept count. Give it `factory=Choosing`"
        f" (kernel/db_two_texts.py), or name it in OTHERS with what it is for: {guilty}"
    )
    choosing = {name for name, found in opened.items() if any(chooses for _line, chooses in found)}
    assert choosing == {"kernel/db.py", "kernel/db_inline_reads.py", "testing/steps.py"}


def test_one_module_writes_a_statement_of_two_texts() -> None:
    guilty = [
        name
        for name, source in _modules()
        if name not in {THE_DOOR, WRITES_THEM}
        and (
            "two_texts(" in source
            or any(
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and any(mark in node.value for mark in (OPENS, "@|", "@>"))
                for node in ast.walk(ast.parse(source))
            )
        )
    ]
    assert guilty == []


def test_what_is_owed_is_read_by_the_module_that_writes_both_texts() -> None:
    reads = {name for name, source in _modules() if "visibility_due_" in source}
    assert reads == {WRITES_THEM, "kernel/access/visibility_due.py"}


def test_only_a_statement_run_by_the_connection_itself_is_chosen() -> None:
    """Every other way a connection runs SQL is SQLite's own, and refuses the marks."""
    own = {name for name in vars(Choosing) if not name.startswith("__")}
    assert own == {"execute", "was_not_empty"}
    assert Choosing.__mro__[1] is sqlite3.Connection


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("import sqlite3\nsqlite3.connect(path)", [False]),
        ("from sqlite3 import connect\nconnect(path)", [False]),
        ("import sqlite3\nsqlite3.connect(path, factory=Choosing)", [True]),
        ("import sqlite3\nsqlite3.connect(path, factory=sqlite3.Connection)", [False]),
        ("import aiosqlite\naiosqlite.connect(path)", [False]),
        ("import aiosqlite\naiosqlite.Connection(opens, 64)", [False]),
        ("import aiosqlite\naiosqlite.Connection(lambda: sqlite3.connect(p), 64)", [False]),
        ("connect(path)", []),
    ],
)
def test_the_gate_sees_a_connection_however_it_is_opened(source: str, found: list[bool]) -> None:
    assert [chooses for _line, chooses in opened_in(source)] == found
