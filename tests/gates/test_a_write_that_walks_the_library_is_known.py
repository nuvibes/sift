# SPDX-License-Identifier: AGPL-3.0-or-later
"""A write that reads a library-sized table end to end is priced or has its reason here.

One connection writes, so everything else that saves waits for as long as such a write runs. The
statement ledger prices what a screen or a press asks and never sees a write only a task or a
start makes. This finds those without running them: every whole statement a module holds, a
function hands over or a builder puts together, planned by SQLite over an empty library.

Not found: a statement put together inside a method, one over a table only its feature makes as
it runs, and a trigger's body. Reads are not asked here: one that takes every row goes through the
lane (`test_whole_library_reads_use_the_lane`).
"""

from __future__ import annotations

import ast
import asyncio
import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Iterator, Mapping

import pytest

from sift.kernel.db import statement_name
from sift.kernel.db_functions import register
from sift.kernel.db_held import HeldRead, table_for
from sift.testing import statement_ledger as ledger
from tests.gates import test_every_statement_has_room_on_this_engine as statements

pytestmark = pytest.mark.gate

_WRITES = re.compile(r"\s*(?:WITH\b.*?\b)?(INSERT|REPLACE|UPDATE|DELETE)\b", re.DOTALL)
#: A label's place in a table of statements, and what a builder was asked with.
_AT = re.compile(r"\[.*|\(.*")

_AT_START = "a schema step or a repair at start: it runs once, before anything else saves"
_REBUILT = "the stored answers rebuilt whole by a schema step at start, before anything else saves"
_A_BATCH = "takes a batch a write, from the front of a table that is being emptied"

#: Each such write by where it is and what it writes, with why it may walk.
KNOWN: Mapping[str, str] = {
    "kernel.access.gone_from_hidden._FILES_WITH_NO_PLACE insert:gone_from_hidden": _AT_START,
    "kernel.access.schema._SEED_SEARCH_UNINDEXED insert:search_unindexed": _AT_START,
    "kernel.access.visibility._CLEAR_ROWS delete:viewer_assets": _REBUILT,
    "kernel.access.visibility._FILL_ROWS insert:viewer_assets": _REBUILT,
    "kernel.access.visibility._FILL_EVERY_PLACE insert:visibility_places": (
        "the rebuild at start, and the check of the stored answers, which only tests run"
    ),
    "filled update:viewer_entity_counts": _REBUILT,
    "kernel.content.placeless._FILL insert:placeless_assets": _AT_START,
    "kernel.content.schema._TITLE_REBUILD insert:asset_title_rows": _AT_START,
    "kernel.content.stored_twice._FILL insert:stored_twice": _AT_START,
    "kernel.content.identity_derivatives._DELETE_DERIVATIVES_OF_KIND delete:derivatives": (
        "a cleanup somebody presses, of every converted copy at once: its rows go in one write"
    ),
    "closest_query insert:kept_files": "into a reader's own temporary table: no save waits for it",
    "slices.faces.forget_all.TABLES delete:face_confirmations": _A_BATCH,
    "slices.faces.forget_all.TABLES delete:face_detections": _A_BATCH,
    "slices.faces.forget_all.TABLES delete:face_rejected": _A_BATCH,
    "slices.faces.forget_all.TABLES delete:face_rejections": _A_BATCH,
    "slices.faces.forget_all.TABLES delete:face_scans": _A_BATCH,
    "slices.faces.forget_all.TABLES delete:face_tracks": _A_BATCH,
    "slices.faces.store_tracks.forget_attribution_without_a_person update:face_tracks": (
        "every face once after a person is deleted: no index holds the few it is looking for"
    ),
}


def _handed_over(source: str) -> Iterator[tuple[str, str]]:
    """Each whole statement written inside a function, with the function's name."""
    for one in ast.walk(ast.parse(source)):
        if isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(one):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    yield one.name, node.value


def _writes() -> tuple[set[tuple[str, str]], list[HeldRead]]:
    """Every whole write in the source with where it is, and the held reads a few fill."""
    modules = statements._modules()
    made, tables = statements.built(modules)
    found = {(_AT.sub("", at), sql) for at, sql in (statements.held(modules) | made).items()}
    for path in statements.SOURCE.rglob("*.py"):
        if "tests" in path.parts or "testing" in path.parts:
            continue
        module = ".".join(path.relative_to(statements.SOURCE).with_suffix("").parts)
        for name, sql in _handed_over(path.read_text(encoding="utf-8")):
            found.add((f"{module}.{name}", sql.replace("(?*)", "(?)")))
    whole = {
        (at, sql)
        for at, sql in found
        if _WRITES.match(sql) and not statements._UNFILLED.search(sql)
    }
    return whole, list(tables.values())


def _walked(connection: sqlite3.Connection, sql: str) -> list[str]:
    """The library-sized tables a write reads end to end; none where it compiles on no library."""
    # Sift's own text: compiled, never run.
    try:
        plan = connection.execute(
            "EXPLAIN QUERY PLAN " + sql,  # nosemgrep: sift-no-string-built-sql
            statements._bound(sql),  # type: ignore[arg-type]
        ).fetchall()
        program = connection.execute(
            "EXPLAIN " + sql,  # nosemgrep: sift-no-string-built-sql
            statements._bound(sql),  # type: ignore[arg-type]
        ).fetchall()
    except sqlite3.Error:
        return []
    pages = connection.execute("SELECT rootpage, tbl_name FROM sqlite_schema").fetchall()
    ends = ledger.from_an_end(program, pages)
    return ledger.scanned([str(row[3]) for row in plan], sql, ends)


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sqlite3.Connection]:
    """An empty library, open to compile statements on."""
    path = asyncio.run(statements._library(tmp_path_factory.mktemp("writes")))
    connection = sqlite3.connect(path, cached_statements=0)
    register(connection)
    yield connection
    connection.close()


def test_a_write_that_walks_a_library_sized_table_is_priced_or_known(
    library: sqlite3.Connection,
) -> None:
    writes, tables = _writes()
    assert len(writes) > 1_000, "the source no longer holds its writes where this looks"
    priced = {name for record in ledger.read_record().values() for name in record}
    for one in tables:
        table_for(library, one)
    walking = {
        f"{at} {statement_name(sql).partition('#')[0]}": tuple(walks)
        for at, sql in writes
        if statement_name(sql) not in priced
        for text in statements.forms(sql)
        if (walks := _walked(library, text))
    }
    new = {at: walks for at, walks in walking.items() if at not in KNOWN}
    assert not new, (
        "these writes read a library-sized table end to end while every other save waits, and no"
        " screen or press of the statement ledger runs them:\n  "
        + "\n  ".join(f"{at}: {', '.join(walks)}" for at, walks in sorted(new.items()))
        + "\nSeek the rows or take a page a write, or say in KNOWN why it may walk."
    )
    gone = sorted(KNOWN.keys() - walking.keys())
    assert not gone, f"these walk nothing any more, so their reasons go: {gone}"


@pytest.mark.parametrize(
    ("sql", "walks"),
    [
        ("UPDATE face_tracks SET quality = 0 WHERE quality < ?", ["face_tracks"]),
        ("DELETE FROM face_scans WHERE status = 'failed'", ["face_scans"]),
        ("INSERT INTO people (id, name, created_at) SELECT id, id, 0 FROM assets", ["assets"]),
        ("UPDATE face_tracks SET quality = 0 WHERE asset_id = ?", []),
        ("DELETE FROM face_scans WHERE asset_id IN (SELECT value FROM json_each(?))", []),
    ],
)
def test_a_walk_is_told_from_a_seek(
    library: sqlite3.Connection, sql: str, walks: list[str]
) -> None:
    assert _walked(library, sql) == walks


def test_a_statement_inside_a_function_is_found() -> None:
    source = 'async def f(c):\n    await c.execute("DELETE FROM t " "WHERE x")\n'
    assert list(_handed_over(source)) == [("f", "DELETE FROM t WHERE x")]
