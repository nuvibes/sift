# SPDX-License-Identifier: AGPL-3.0-or-later
"""The titles' trigram index: built new, written whole by the version 36 step, kept equal to the
table by its triggers after every kind of write, read by a title term of three characters or more,
and answering exactly what the LIKE alone answers."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.kernel.access.constraints import (
    TITLE_INDEXED,
    AssetFilter,
    Not,
    Where,
    like_anywhere,
    title_filter,
)
from sift.kernel.content import schema as content_schema
from sift.kernel.db import Connection, Database

pytestmark = pytest.mark.anyio

_KEPT = (
    "SELECT m.asset_id, t.title FROM asset_title_rows m"
    " JOIN asset_titles_fts t ON t.rowid = m.fts_rowid ORDER BY m.asset_id"
)
_FRESH = "SELECT id, title FROM assets WHERE COALESCE(title, '') <> '' ORDER BY id"
_ORPHANS = (
    "SELECT COUNT(*) FROM asset_titles_fts"
    " WHERE rowid NOT IN (SELECT fts_rowid FROM asset_title_rows)"
)
_ADD = (
    "INSERT INTO assets (id, identity, identity_version, media_type, added_at, title)"
    " VALUES (?, ?, 1, 'video', ?, ?)"
)

_TITLES = (
    "Harbour Lights at Dusk",
    "harbour lights, part 2",
    "HARBOUR",
    "100% Real_Name",
    "back\\slash and 100%",
    "Caf\u00e9 Morning",
    "CAF\u00c9 evening",
    "\u00e7a va",
    "Kelvin \u212a scale",
    'say "hi"',
    "",
    None,
)


async def _library(connection: Connection) -> None:
    await content_schema.initialize_library(connection, on_disk=0)
    await content_schema.initialize_content(connection, on_disk=0)


async def _fill(connection: Connection, titles: tuple[str | None, ...] = _TITLES) -> None:
    await connection.executemany(
        _ADD, [(f"t{n:03}", f"title-{n}", n, title) for n, title in enumerate(titles)]
    )


async def _same(connection: Connection) -> None:
    kept = [tuple(row) for row in await connection.execute_fetchall(_KEPT)]
    fresh = [tuple(row) for row in await connection.execute_fetchall(_FRESH)]
    assert kept == fresh
    assert next(iter(await connection.execute_fetchall(_ORPHANS)))[0] == 0


async def test_a_new_library_keeps_it_through_every_write(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _fill(connection)
        await _same(connection)
        for statement, bound in (
            ("UPDATE assets SET title = 'Night Drive' WHERE id = 't000'", ()),
            ("UPDATE assets SET title = NULL WHERE id = 't001'", ()),
            ("UPDATE assets SET title = '' WHERE id = 't002'", ()),
            ("UPDATE assets SET title = 'Now named' WHERE id = 't011'", ()),
            ("UPDATE assets SET title = title WHERE id = 't003'", ()),
            ("UPDATE assets SET added_at = 99 WHERE id = 't004'", ()),
            ("UPDATE assets SET id = 't900' WHERE id = 't005'", ()),
            ("DELETE FROM assets WHERE id = 't006'", ()),
            (
                _ADD + " ON CONFLICT(id) DO UPDATE SET title = excluded.title",
                ("t007", "title-7", 7, "Upserted harbour"),
            ),
            (_ADD, ("t950", "title-950", 950, "Added later")),
            ("DELETE FROM assets WHERE id IN ('t008', 't009')", ()),
        ):
            await connection.execute(statement, bound)  # nosemgrep: sift-no-string-built-sql
            await _same(connection)


async def test_a_library_at_version_35_gets_it_written_whole(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _fill(connection)
        for name in ("asset_titles_added", "asset_titles_moved", "asset_titles_removed"):
            await connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        await connection.execute("DROP TABLE asset_titles_fts")
        await connection.execute("DROP TABLE asset_title_rows")
        await content_schema.initialize_content(connection, on_disk=35)
        await _same(connection)
        await connection.execute("UPDATE assets SET title = 'Moved on' WHERE id = 't000'")
        await _same(connection)


async def test_a_library_at_version_36_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP TABLE asset_title_rows")
        await content_schema.initialize_content(connection, on_disk=36)
        tables = await connection.execute_fetchall(
            "SELECT 1 FROM sqlite_master WHERE name = 'asset_title_rows'"
        )
        assert not list(tables)


_LIKE_ALONE = "SELECT id FROM assets a WHERE LOWER(COALESCE(a.title, '')) LIKE LOWER(?) ESCAPE '\\'"


async def _ids(connection: Connection, asset_filter: AssetFilter) -> list[str]:
    where, bound = asset_filter.predicate()
    rows = await connection.execute_fetchall(
        # nosemgrep: sift-no-string-built-sql
        "SELECT a.id FROM assets a WHERE " + where + " ORDER BY a.id",  # noqa: S608
        bound,
    )
    return [str(row[0]) for row in rows]


@pytest.mark.parametrize(
    "word",
    [
        "harbour",
        "HARBOUR LIGHTS",
        "lights, p",
        "100%",
        "l_n",
        "real_name",
        "h\\s",
        "caf\u00e9",
        "CAF\u00c9",
        "\u00c7a ",
        "kelvin k",
        '"hi"',
        "ar",
        "a",
        "nowhere at all",
    ],
)
async def test_the_answer_is_the_like_alone(temp_db: Database, word: str) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _fill(connection)
        rows = await connection.execute_fetchall(
            # nosemgrep: sift-no-string-built-sql
            _LIKE_ALONE + " ORDER BY id",
            (like_anywhere(word),),
        )
        alone = [str(row[0]) for row in rows]
        assert await _ids(connection, title_filter(word)) == alone
        every = [str(row[0]) for row in await connection.execute_fetchall("SELECT id FROM assets")]
        negated = AssetFilter(where=Not(title_filter(word).where))
        assert await _ids(connection, negated) == sorted(set(every) - set(alone))


def test_only_a_plain_term_of_three_characters_reads_the_index() -> None:
    def emitted(pattern: str) -> str:
        return AssetFilter(where=Where("title", (pattern,))).predicate()[0]

    assert "asset_titles_fts" in emitted(like_anywhere("abc"))
    assert "asset_titles_fts" in emitted(like_anywhere("a%c"))
    for pattern in (like_anywhere("ab"), "abc%", "%abc", "%a_c%", "%a%c%", "%abc\\%", "%", 7):
        assert "asset_titles_fts" not in emitted(str(pattern)), pattern
    assert TITLE_INDEXED.count("{0}") == 1 and TITLE_INDEXED.count("{1}") == 1


def _steps(path: Path, sql: str, bound: dict[str, object] | tuple[object, ...]) -> int:
    """SQLite's steps for one statement, on a connection of its own."""
    connection = sqlite3.connect(path)
    try:
        taken = [0]

        def count() -> int:
            taken[0] += 1
            return 0

        connection.set_progress_handler(count, 10)
        connection.execute(sql, bound).fetchall()
        return taken[0]
    finally:
        connection.close()


async def test_a_title_term_reads_its_matches_not_the_library(
    temp_db: Database, tmp_path: Path
) -> None:
    """The same three matches among four times as many files cost the same steps."""
    where, bound = title_filter("harbour").predicate()
    sql = "SELECT a.id FROM assets a WHERE " + where  # noqa: S608
    taken: list[int] = []
    async with temp_db.write() as connection:
        await _library(connection)
        await _fill(connection, ("Harbour one", "the harbour", "HARBOUR"))
        for size in (2_000, 8_000):
            await connection.execute("DELETE FROM assets WHERE id LIKE 'f%'")
            await connection.executemany(
                _ADD,
                [(f"f{n:06}", f"filler-{n}", n, f"Evening walk {n}") for n in range(size)],
            )
            await connection.commit()
            taken.append(_steps(tmp_path / "test.sqlite3", sql, bound))
            # nosemgrep: sift-no-string-built-sql
            rows = await connection.execute_fetchall(sql, bound)
            assert len(list(rows)) == 3
        scan = _steps(tmp_path / "test.sqlite3", _LIKE_ALONE, (like_anywhere("harbour"),))
    # The index's own pages deepen a little; a walk would cost four times as much, and does.
    assert taken[1] < 2 * taken[0], taken
    assert taken[1] * 20 < scan, (taken, scan)
