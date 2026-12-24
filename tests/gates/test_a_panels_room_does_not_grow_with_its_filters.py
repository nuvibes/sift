# SPDX-License-Identifier: AGPL-3.0-or-later
"""The filter panel's columns are read under as many filters as a query may carry.

SQLite refuses a statement once it holds `SQLITE_LIMIT_EXPR_DEPTH` cursors, at most 1,000, when it
meets a table named in a WITH, and writes such a table in again at every use. The panel's columns
each read the files the filter keeps, so a filter written among them is spent once a column. Read
from a table those files are held in, the columns take the room they take, whatever is filtered by,
and the filter is spent once, where the files are held.
"""

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Sequence
from typing import Any

import pytest

import sift.main  # noqa: F401 (every feature's tables, which a column may read)
from sift.kernel.access import AllOf, AssetFilter, Not, Repository, Viewer, Where
from sift.kernel.access.repository.asset_facets import ADMIN_FACETS, FACETS
from sift.kernel.db import Database, HeldRead
from sift.kernel.db_functions import register
from sift.kernel.db_held import table_for
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _ways, library
from sift.slices.browse.router import MAX_FACET_COLUMNS
from sift.slices.search.filter_fields import MAX_TERMS
from sift.testing.fixtures import Actors, World

pytestmark = [pytest.mark.gate, pytest.mark.anyio]

#: What the engine is built with, and the most the files' own part may need of it.
CEILING, MOST = 1_000, 500

#: The five columns the panel shows, the ones that read the most, and as many as one request names.
FIVE = ("tags", "people", "sites", "collections", "photo_sets")
SIXTEEN = (
    *FIVE,
    *("usernames", "songs", "in", "media", "filetype", "resolution"),
    *("duration", "size", "orientation", "fav", "viewed"),
)


def _filter(count: int, world: World) -> AssetFilter:
    """`count` conditions of every shape a filter takes, a word and a folder among them, no two
    answered from a stored count, that keep most of the library."""
    kinds: list[Any] = [
        Not(Where("orientation", ("portrait",))),
        Not(Where("tags", (new_id(),))),
        Not(Where("folder", (0,))),
        Not(Where("people", (new_id(),))),
        Not(Where("rating_min", (9,))),
        Not(Where("sites", (new_id(),))),
        Not(Where("collections", (new_id(),))),
        Not(Where("title", ("%nowhere%",))),
        Not(Where("text_match")),
    ]
    named = ("tags", "people", "sites", "collections", "photo_sets")
    more = [Not(Where(named[n % 5], (new_id(),))) for n in range(max(0, count - len(kinds)))]
    where = AllOf(tuple((kinds + more)[:count]))
    return AssetFilter(where=where, text="zqxr", folder_scope=((world.other,),))


async def _held(
    database: Database,
    access: Repository,
    viewer: Viewer,
    columns: Sequence[str],
    asked: AssetFilter,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[HeldRead, Any, list[Any]]]:
    """The held reads one panel makes, with their binds and rows."""
    heard: list[tuple[HeldRead, Any, list[Any]]] = []
    fetch_held = database.fetch_held

    async def kept(held: HeldRead, params: Any) -> Any:
        rows = await fetch_held(held, params)
        heard.append((held, params, [tuple(row) for row in rows]))
        return rows

    with monkeypatch.context() as patched:
        patched.setattr(database, "fetch_held", kept)
        await access.facet_columns(viewer, columns, asset_filter=asked, limit=200)
    return heard


def _fits(connection: sqlite3.Connection, sql: str, limit: int) -> bool:
    connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, limit)
    try:
        # nosemgrep: sift-no-string-built-sql (compiled, never run)
        connection.execute("EXPLAIN " + sql, dict.fromkeys(re.findall(r":(\w+)", sql)))
    except sqlite3.OperationalError as error:
        assert "too deep" in str(error) or "too large" in str(error), error
        return False
    finally:
        connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, CEILING)
    return True


def room(connection: sqlite3.Connection, sql: str) -> int:
    """The least limit this statement compiles under, or one past the ceiling."""
    low, high = 1, CEILING + 1
    while low < high:
        middle = (low + high) // 2
        if _fits(connection, sql, middle):
            high = middle
        else:
            low = middle + 1
    return low


async def test_the_columns_take_the_same_room_under_any_number_of_filters(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert len(SIXTEEN) == MAX_FACET_COLUMNS
    await library(temp_db, access, world, actors)
    connection = sqlite3.connect(temp_db.path, cached_statements=0)
    register(connection)
    try:
        for viewer in _ways(actors):
            spent: dict[int, dict[int, int]] = {}
            for columns in (FIVE, SIXTEEN):
                reads: dict[int, int] = {}
                for count in (1, 5, 10, 20, MAX_TERMS):
                    asked = _filter(count, world)
                    heard = await _held(temp_db, access, viewer, columns, asked, monkeypatch)
                    [(held, _, _)] = heard
                    table_for(connection, held)
                    reads[count] = room(connection, held.read)
                    spent.setdefault(count, {})[len(columns)] = room(connection, held.fill)
                assert len(set(reads.values())) == 1, (viewer.role, len(columns), reads)
            # The filter is spent once, whatever columns read it, and as many filters as a query
            # may carry fit.
            assert all(len(set(by.values())) == 1 for by in spent.values()), (viewer.role, spent)
            assert spent[MAX_TERMS][len(FIVE)] <= MOST, (viewer.role, spent)
    finally:
        connection.close()


async def test_every_column_answers_as_the_one_statement_did(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each column over the held files, for every viewer, against the statement that kept them in
    a WITH of its own, under filters few enough for that one to compile. A guest's are the guest's:
    the files are held by their own verdicts."""
    await library(temp_db, access, world, actors)
    connection = sqlite3.connect(temp_db.path)
    register(connection)
    compared = 0
    try:
        for viewer in _ways(actors):
            for facet in sorted(FACETS):
                if facet in ADMIN_FACETS and not viewer.is_admin:
                    continue
                for count in (1, 3):
                    asked = _filter(count, world)
                    for held, params, rows in await _held(
                        temp_db, access, viewer, (facet, "tags"), asked, monkeypatch
                    ):
                        # nosemgrep: sift-no-string-built-sql
                        once = connection.execute(held.sql, params).fetchall()
                        assert rows == once, (facet, viewer.role, count)
                        compared += len(rows)
    finally:
        connection.close()
    assert compared > 300, compared
