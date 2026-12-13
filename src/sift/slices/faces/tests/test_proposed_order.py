# SPDX-License-Identifier: AGPL-3.0-or-later
"""The proposals are read surest first through their own index, never sorted whole.

`Store.proposed` asks for the suggested faces among every named one, and in a large library those
are a few thousand of hundreds of thousands. Read through the person index they are all fetched and
then sorted; the partial index holds exactly them, in the statement's own order.
"""

from __future__ import annotations

import pytest

from sift.kernel.db import Connection, Database
from sift.slices.faces import schema as faces_schema
from sift.slices.faces.store_tracks import PROPOSED
from sift.slices.faces.tests.test_schema_baseline import _parents

pytestmark = pytest.mark.anyio

_INDEX = "ix_face_tracks_suggested"
_HAS_IT = "SELECT name FROM sqlite_master WHERE type = 'index' AND name = ?"


async def _seeded(connection: Connection) -> None:
    """A library shaped like a real one: most faces unnamed, many matched, a few proposed."""
    await _parents(connection)
    await faces_schema.initialize(connection, on_disk=0)
    await connection.execute("INSERT INTO people (id) VALUES ('p1'), ('p2')")
    await connection.execute(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000) "
        "INSERT INTO assets (id) SELECT 'a' || i FROM n"
    )
    await connection.execute(
        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000) "
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id, "
        "confidence, attribution, created_at) "
        "SELECT 't' || i, 'a' || i, 0, 0, 1, 0.5, "
        "CASE WHEN i % 3 = 0 THEN NULL ELSE 'p' || (1 + i % 2) END, "
        "CASE WHEN i % 3 = 0 THEN NULL ELSE (i % 97) / 100.0 END, "
        "CASE WHEN i % 3 = 0 THEN NULL WHEN i % 50 = 1 THEN 'suggested' ELSE 'matched' END, "
        "1700000000 FROM n"
    )
    await connection.execute("ANALYZE")


async def test_the_proposals_are_read_through_their_index_without_a_sort(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await _seeded(connection)
        plan = [
            str(row[3])
            for row in await connection.execute_fetchall(
                # EXPLAIN takes a statement, not a value, so there is no placeholder to pass it in.
                "EXPLAIN QUERY PLAN " + PROPOSED,  # nosemgrep: sift-no-string-built-sql
                (10,),
            )
        ]

    assert any(_INDEX in step for step in plan), plan
    assert not any("TEMP B-TREE" in step for step in plan), plan


async def test_the_proposals_come_surest_first_with_the_unsure_last(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _seeded(connection)
        await connection.execute(
            "UPDATE face_tracks SET confidence = NULL WHERE id IN ('t1', 't2951')"
        )
        rows = list(await connection.execute_fetchall(PROPOSED, (1000,)))

    sure = [float(row["confidence"]) for row in rows if row["confidence"] is not None]
    assert sure == sorted(sure, reverse=True)
    assert [row["id"] for row in rows[-2:]] == ["t2951", "t1"]
    assert all(row["attribution"] == "suggested" for row in rows)


async def test_a_library_before_45_gains_the_index_and_twice_is_once(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _parents(connection)
        await faces_schema.initialize(connection, on_disk=0)
        await connection.execute("DROP INDEX ix_face_tracks_suggested")

        await faces_schema.initialize(connection, on_disk=44)
        await faces_schema.initialize(connection, on_disk=44)

        assert len(list(await connection.execute_fetchall(_HAS_IT, (_INDEX,)))) == 1
