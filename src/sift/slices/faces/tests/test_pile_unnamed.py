# SPDX-License-Identifier: AGPL-3.0-or-later
"""The unnamed faces each group holds, kept by the face writes: equal to a count of the faces
after every kind of write, and filled once for a library that had faces before it was kept."""

from __future__ import annotations

import pytest

from sift.kernel.content import backlog
from sift.kernel.db import Connection, Database
from sift.slices.faces import schema as faces_schema

pytestmark = pytest.mark.anyio

_KEPT = "SELECT pile_id, unnamed FROM face_pile_unnamed ORDER BY pile_id"
_COUNTED = (
    "SELECT pile_id, COUNT(*) FROM face_tracks"
    " WHERE pile_id IS NOT NULL AND person_id IS NULL GROUP BY pile_id ORDER BY pile_id"
)


async def _library(connection: Connection) -> None:
    for statement in backlog.TABLES:
        await connection.execute(statement)
    await connection.execute("CREATE TABLE people (id TEXT PRIMARY KEY)")
    await connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY)")
    # The files' people, which the kept disagreements are worked out from.
    await connection.execute(
        "CREATE TABLE asset_people (asset_id TEXT NOT NULL, person_id TEXT NOT NULL,"
        " source TEXT, PRIMARY KEY (asset_id, person_id))"
    )
    await connection.execute("CREATE TABLE folders (id TEXT PRIMARY KEY)")
    await connection.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
    await faces_schema.initialize(connection, on_disk=0)
    await connection.execute("INSERT INTO assets (id) VALUES ('a1'), ('a2')")
    await connection.execute("INSERT INTO people (id) VALUES ('p1')")
    for pile in ("g1", "g2"):
        await connection.execute(
            "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
            " VALUES (?, 'open', x'00', 0, 0, 0)",
            (pile,),
        )


async def _face(connection: Connection, track: str, pile: str | None, person: str | None) -> None:
    await connection.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " person_id, pile_id, created_at) VALUES (?, 'a1', 0, 0, 1, 1.0, ?, ?, 0)",
        (track, person, pile),
    )


async def _agree(connection: Connection) -> list[tuple[str, int]]:
    kept = [(str(row[0]), int(row[1])) for row in await connection.execute_fetchall(_KEPT)]
    counted = [(str(row[0]), int(row[1])) for row in await connection.execute_fetchall(_COUNTED)]
    assert kept == counted
    return kept


async def test_the_kept_count_follows_every_write(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        for track, pile, person in (
            ("t1", "g1", None),
            ("t2", "g1", None),
            ("t3", "g1", "p1"),
            ("t4", "g2", None),
            ("t5", None, None),
        ):
            await _face(connection, track, pile, person)
        assert await _agree(connection) == [("g1", 2), ("g2", 1)]

        # Named, then named again as the same nobody: one fewer, then no change.
        await connection.execute("UPDATE face_tracks SET person_id = 'p1' WHERE id = 't1'")
        await connection.execute("UPDATE face_tracks SET person_id = NULL WHERE id = 't2'")
        assert await _agree(connection) == [("g1", 1), ("g2", 1)]

        # Moved between groups, out of any group, and into one.
        await connection.execute("UPDATE face_tracks SET pile_id = 'g2' WHERE id = 't2'")
        await connection.execute("UPDATE face_tracks SET pile_id = 'g1' WHERE id = 't5'")
        assert await _agree(connection) == [("g1", 1), ("g2", 2)]

        # A name taken off, a face gone, a whole group gone and its file gone.
        await connection.execute("UPDATE face_tracks SET person_id = NULL WHERE id = 't3'")
        await connection.execute("DELETE FROM face_tracks WHERE id = 't4'")
        assert await _agree(connection) == [("g1", 2), ("g2", 1)]
        await connection.execute("DELETE FROM face_piles WHERE id = 'g2'")
        assert await _agree(connection) == [("g1", 2)]
        await connection.execute("DELETE FROM assets WHERE id = 'a1'")
        assert await _agree(connection) == []


async def test_a_library_at_version_45_gets_the_count_filled(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _face(connection, "t1", "g1", None)
        await _face(connection, "t2", "g1", None)
        for name in ("added", "removed", "moved"):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(f"DROP TRIGGER face_pile_unnamed_{name}")
        await connection.execute("DROP TABLE face_pile_unnamed")

        await faces_schema.initialize(connection, on_disk=45)

        assert await _agree(connection) == [("g1", 2)]
        await _face(connection, "t3", "g2", None)
        assert await _agree(connection) == [("g1", 2), ("g2", 1)]


async def test_a_library_at_version_46_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("INSERT INTO face_pile_unnamed VALUES ('g9', 7)")
        await faces_schema.initialize(connection, on_disk=46)
        rows = await connection.execute_fetchall(_KEPT)
        assert [(str(row[0]), int(row[1])) for row in rows] == [("g9", 7)]
