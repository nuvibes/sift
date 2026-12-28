# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder reader's faces and scan statuses are read from an index alone (faces version 51).

A page of suggestions asks about every file under its folders; each face read through the narrow
file index fetched its row from the table, three times over. Version 51 widens that index to
everything the read asks and indexes a scan's status by its file; a library behind takes the step.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Connection, Database, in_clause
from sift.slices.faces import evidence, store_tracks
from sift.slices.faces import schema as faces_schema

pytestmark = pytest.mark.anyio

_INDEX = "SELECT sql FROM sqlite_master WHERE type = 'index' AND name = ?"


async def _plan(connection: Connection, statement: str, bound: list[object]) -> list[str]:
    """On the connection that loaded the statistics."""
    return [
        str(row["detail"])
        # nosemgrep: sift-no-string-built-sql
        for row in await connection.execute_fetchall("EXPLAIN QUERY PLAN " + statement, bound)
    ]


#: A real library's statistics for the two tables, as `ANALYZE` wrote them at 309,000 files.
_STATISTICS = (
    ("face_scans", None, "309001"),
    ("face_scans", "sqlite_autoindex_face_scans_1", "309001 1"),
    ("face_scans", "ix_face_scans_status", "309001 1 1"),
    ("face_tracks", None, "353763"),
    ("face_tracks", "ix_face_tracks_asset", "353763 2 2 2 2 1"),
)


async def test_a_folder_reader_s_faces_and_statuses_are_read_from_the_index_alone(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("ANALYZE sqlite_schema")
        for table, index, stat in _STATISTICS:
            await connection.execute(
                "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES (?, ?, ?)", (table, index, stat)
            )
        await connection.execute("ANALYZE sqlite_schema")
        query, bound = in_clause(evidence._FACES_OVER, ["a", "b"])
        faces = await _plan(connection, query, [*evidence._NAMES_THE_FILE, *bound])
        query, bound = in_clause(evidence._LOOKED_AT, ["a", "b"])
        scans = await _plan(connection, query, bound)
    assert any("COVERING INDEX ix_face_tracks_asset" in step for step in faces), faces
    assert any("COVERING INDEX ix_face_scans_status" in step for step in scans), scans


async def test_a_library_at_version_50_takes_the_wider_indexes(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_face_tracks_asset")
        await connection.execute("DROP INDEX ix_face_scans_status")
        await connection.execute("CREATE INDEX ix_face_tracks_asset ON face_tracks(asset_id)")
        await faces_schema.initialize(connection, 50)
    tracks = await temp_db.fetch_one(_INDEX, ("ix_face_tracks_asset",))
    scans = await temp_db.fetch_one(_INDEX, ("ix_face_scans_status",))
    assert tracks is not None and "asset_id, person_id, pile_id, attribution, id" in tracks[0]
    assert scans is not None and "(asset_id, status)" in scans[0]


async def test_the_faces_a_deleted_person_leaves_are_found_in_an_index_and_written_by_id(
    temp_db: Database,
) -> None:
    """The look over every face happens before the write, which everything else that saves waits
    for, and touches only the faces found."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        looked = await _plan(connection, store_tracks._LEFT_BY_A_DELETED_PERSON, [500])
        query, bound = in_clause(store_tracks._LET_GO_OF_NOBODY, ["a", "b"])
        written = await _plan(connection, query, bound)
    assert any("COVERING INDEX ix_face_tracks_asset" in step for step in looked), looked
    assert any(step.startswith("SEARCH face_tracks") for step in written), written
    assert not [step for step in written if step.startswith("SCAN face_tracks")], written
