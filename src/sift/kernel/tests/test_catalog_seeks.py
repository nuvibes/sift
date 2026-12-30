# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two lookups cost the same however full their table is: the songs a deleted file's own was the
source of, and the people of one name."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.access.alias_sources import reader
from sift.kernel.access.catalog.people import _PEOPLE_NAMED
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.testing.steps import Counted

pytestmark = pytest.mark.anyio

_MANY = 400
_FILE = "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)"
_SONG = "INSERT INTO songs (id, name, created_at) VALUES (?, 'Harbour Lights', 0)"
_NAMED = (
    "INSERT INTO song_files (asset_id, song_id, source, from_asset_id) VALUES (?, ?, 'shared', ?)"
)


async def _files(connection: Connection, count: int) -> list[str]:
    ids = [new_id() for _ in range(count)]
    await connection.executemany(_FILE, [(one, one) for one in ids])
    return ids


async def _steps_to_delete(database: Database, asset: str) -> int:
    taken = 0

    def step() -> int:
        nonlocal taken
        taken += 1
        return 0

    async with database.write() as connection:
        # The first statement after a change to the schema reads it whole; not this delete's work.
        await connection.execute_fetchall("SELECT COUNT(*) FROM sqlite_schema")
        await connection.set_progress_handler(step, 1)
        await connection.execute("DELETE FROM assets WHERE id = ?", (asset,))
        await connection.set_progress_handler(step, 0)
    return taken


async def test_a_deleted_file_reads_no_song_that_came_from_another(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    song = new_id()
    async with temp_db.write() as connection:
        warmed, first, second, source, origin, named = await _files(connection, 6)
        await connection.execute(_SONG, (song,))
        await connection.execute(_NAMED, (source, song, None))
        await connection.execute(_NAMED, (named, song, origin))
    # The first delete of a connection compiles the triggers.
    await _steps_to_delete(temp_db, warmed)
    before = await _steps_to_delete(temp_db, first)
    async with temp_db.write() as connection:
        await connection.executemany(
            _NAMED, [(one, song, source) for one in await _files(connection, _MANY)]
        )
    after = await _steps_to_delete(temp_db, second)

    assert after - before < _MANY

    await _steps_to_delete(temp_db, origin)
    kept = await temp_db.fetch_one(
        "SELECT song_id, from_asset_id FROM song_files WHERE asset_id = ?", (named,)
    )
    assert kept is not None and tuple(kept) == (song, None)


async def test_a_person_is_found_by_name_without_reading_everybody(temp_db: Database) -> None:
    async def called(term: str) -> tuple[int, list[str]]:
        counted = Counted(Path(temp_db.path))
        try:
            rows = await counted.fetch_all(_PEOPLE_NAMED, {"term": term, **reader(None)})
            return counted.steps, [str(row["id"]) for row in rows]
        finally:
            counted.connection.close()

    await temp_db.initialize_schema()
    person = new_id()
    add = "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)"
    await temp_db.execute(add, (person, "Esme Wrenfield"))
    alone = await called("esme WRENFIELD")
    async with temp_db.write() as connection:
        await connection.executemany(add, [(new_id(), f"Person {n}") for n in range(_MANY)])
    among = await called("esme WRENFIELD")

    assert among[1] == alone[1] == [person]
    # An index a level deeper adds a step or two.
    assert among[0] - alone[0] < 10
