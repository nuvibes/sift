# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each person's reference counts, kept by the writes to `face_references`: equal to a count of
the references after every kind of write; and the boot putting back a kept trigger a table
rebuild dropped, with what it keeps worked out again."""

from __future__ import annotations

from pathlib import Path

import pytest

from sift.kernel.access.merging import CREATE_MERGING
from sift.kernel.db import Connection, Database, in_clause, registered_invariants
from sift.slices.faces import schema as faces_schema
from sift.slices.faces.schema_kept import REFERENCE_COUNTS_NOW
from sift.slices.faces.store import Store
from sift.slices.faces.store_references import GAVE_A_REFERENCE
from sift.slices.faces.store_tracks import PERSON_PAGE
from sift.slices.faces.tests.test_pile_unnamed import _face, _library

pytestmark = pytest.mark.anyio

_KEPT = "SELECT person_id, faces, starters FROM face_reference_counts ORDER BY person_id"
_PRESENT = "SELECT name FROM sqlite_master WHERE type = 'trigger'"


async def _reference(
    connection: Connection, ref: str, person: str, origin: str, retired: int | None = None
) -> None:
    await connection.execute(
        "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
        " recognizer, created_at, retired_at) VALUES (?, ?, ?, x'00', 1.0, ?, 'm', 0, ?)",
        (ref, person, ref, origin, retired),
    )


async def _agree(connection: Connection) -> list[tuple[str, int, int]]:
    kept = [tuple(row) for row in await connection.execute_fetchall(_KEPT)]
    fresh = sorted(tuple(row) for row in await connection.execute_fetchall(REFERENCE_COUNTS_NOW))
    assert kept == fresh
    return [(str(one[0]), int(one[1]), int(one[2])) for one in kept]


async def test_the_kept_counts_follow_every_write(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("INSERT INTO people (id) VALUES ('p2'), ('p3')")
        await _reference(connection, "r1", "p1", "confirmed")
        await _reference(connection, "r2", "p1", "seed")
        await _reference(connection, "r3", "p2", "seed", retired=5)
        await _reference(connection, "r4", "p2", "added")
        assert await _agree(connection) == [("p1", 1, 1), ("p2", 1, 0)]

        # A starter retired, one put back in use, an origin changed, a reference moved.
        await connection.execute("UPDATE face_references SET retired_at = 9 WHERE id = 'r2'")
        await connection.execute("UPDATE face_references SET retired_at = NULL WHERE id = 'r3'")
        await connection.execute("UPDATE face_references SET origin = 'pack' WHERE id = 'r3'")
        await connection.execute("UPDATE face_references SET person_id = 'p3' WHERE id = 'r4'")
        assert await _agree(connection) == [("p1", 1, 0), ("p2", 1, 0), ("p3", 1, 0)]

        # Removed, and a person gone with hers: no row is left at nought.
        await connection.execute("DELETE FROM face_references WHERE id = 'r1'")
        await connection.execute("DELETE FROM people WHERE id = 'p3'")
        assert await _agree(connection) == [("p2", 1, 0)]


async def test_the_counts_are_filled_once_for_references_held_before_them(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _reference(connection, "r1", "p1", "confirmed")
        await connection.execute("DELETE FROM face_reference_counts")
        await faces_schema.initialize(connection, on_disk=47)
        assert await _agree(connection) == [("p1", 1, 0)]


async def test_the_roster_reads_the_kept_counts(temp_db: Database, tmp_path: Path) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute(CREATE_MERGING)
        await connection.execute("ALTER TABLE people ADD COLUMN name TEXT")
        await connection.execute("ALTER TABLE people ADD COLUMN name_sort TEXT")
        await connection.execute("UPDATE people SET name = 'Ada' WHERE id = 'p1'")
        await _reference(connection, "r1", "p1", "confirmed")
        await _reference(connection, "r2", "p1", "seed")
        # The count says what the roster answers, not the references themselves.
        await connection.execute("UPDATE face_reference_counts SET faces = 7")

    assert await Store(temp_db, data_dir=tmp_path).roster() == [("p1", "Ada", 7, 1)]


async def test_the_boot_puts_back_a_kept_trigger_a_rebuild_dropped(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        for name in ("face_reference_counted", "face_pile_unnamed_added"):
            await connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        # Written while they were gone: neither count moved.
        await _reference(connection, "r1", "p1", "confirmed")
        await _face(connection, "t1", "g1", None)
        await faces_schema.keep_the_kept_triggers(connection)

        present = {str(row[0]) for row in await connection.execute_fetchall(_PRESENT)}
        assert set(faces_schema.HELD_TRIGGER_NAMES) <= present
        assert await _agree(connection) == [("p1", 1, 0)]
        unnamed = await connection.execute_fetchall(
            "SELECT pile_id, unnamed FROM face_pile_unnamed"
        )
        assert [tuple(row) for row in unnamed] == [("g1", 1)]


async def test_the_boot_writes_nothing_while_every_kept_trigger_stands(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("INSERT INTO face_reference_counts VALUES ('p9', 3, 0)")
        await faces_schema.keep_the_kept_triggers(connection)
        kept = await connection.execute_fetchall(_KEPT)
        assert [tuple(row) for row in kept] == [("p9", 3, 0)]


async def test_a_persons_page_is_a_seek_with_no_sort_and_no_throwaway_index(
    temp_db: Database,
) -> None:
    """Seeded with the skew of a real library (one person holding most faces, many references),
    then analysed: the page reads her faces in order by an index, and which faces gave a
    reference is a seek per crop, never an index SQLite builds over every reference."""
    async with temp_db.write() as connection:
        await _library(connection)
        for number in range(400):
            await _reference(connection, f"r{number:04d}", "p1", "confirmed")
            await connection.execute(
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " person_id, attribution, attributed_at, created_at)"
                " VALUES (?, 'a1', 0, 0, 1, 1.0, 'p1', 'confirmed', ?, 0)",
                (f"t{number:04d}", number),
            )
        await connection.execute("ANALYZE")
        tracks = [f"t{number:04d}" for number in range(60)]
        gave, values = in_clause(GAVE_A_REFERENCE, tracks)
        plans = {
            "page": await connection.execute_fetchall(
                # nosemgrep: sift-no-string-built-sql
                "EXPLAIN QUERY PLAN " + PERSON_PAGE,
                ("p1", 60),
            ),
            # nosemgrep: sift-no-string-built-sql
            "gave": await connection.execute_fetchall("EXPLAIN QUERY PLAN " + gave, values),
        }
    steps = {name: [str(row[3]) for row in rows] for name, rows in plans.items()}
    assert any("ix_face_tracks_person_page" in one for one in steps["page"]), steps
    assert not any("TEMP B-TREE" in one for one in steps["page"]), steps
    assert any("ix_face_references_digest" in one for one in steps["gave"]), steps
    assert not any("AUTOMATIC" in one for one in steps["gave"]), steps


def test_the_boots_check_is_registered() -> None:
    assert registered_invariants()["faces_kept_triggers"] is faces_schema.keep_the_kept_triggers


def test_every_kept_trigger_is_named_for_the_boots_check() -> None:
    assert len(set(faces_schema.HELD_TRIGGER_NAMES)) == len(faces_schema.HELD_TRIGGER_NAMES)
    assert {
        "face_reference_counted",
        "face_pile_unnamed_moved",
        "face_disagree_filed_added",
    } <= set(faces_schema.HELD_TRIGGER_NAMES)
