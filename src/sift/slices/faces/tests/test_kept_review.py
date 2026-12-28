# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the review list keeps equals the rule read fresh after every kind of write, and its reads
take the plans that keep them a page's work on a large library."""

from __future__ import annotations

import re

import pytest

from sift.kernel.content import backlog
from sift.kernel.db import Connection, Database
from sift.kernel.sql_splice import splice
from sift.slices.faces import schema as faces_schema
from sift.slices.faces import schema_kept, store_kept, store_showing_others, tuning

pytestmark = pytest.mark.anyio

_KEPT = (
    "SELECT asset_id, person_id, source, waits FROM face_disagreements ORDER BY asset_id, person_id"
)
_MOVED = "SELECT moved FROM face_near_state WHERE id = 1"
#: What version 47's step creates, by kind and name.
_CREATED_47 = re.findall(r"CREATE (\w+) IF NOT EXISTS (\w+)", "\n".join(schema_kept.KEPT_47))


async def _library(connection: Connection) -> None:
    """The face tables and the narrowest parents they name."""
    for statement in backlog.TABLES:
        await connection.execute(statement)
    await connection.execute("CREATE TABLE people (id TEXT PRIMARY KEY)")
    await connection.execute("CREATE TABLE assets (id TEXT PRIMARY KEY)")
    await connection.execute("CREATE TABLE folders (id TEXT PRIMARY KEY)")
    await connection.execute(
        "CREATE TABLE asset_people (asset_id TEXT NOT NULL, person_id TEXT NOT NULL,"
        " source TEXT, PRIMARY KEY (asset_id, person_id))"
    )
    await faces_schema.initialize(connection, on_disk=0)
    await connection.execute("INSERT INTO assets (id) VALUES ('a1'), ('a2'), ('a3')")
    await connection.execute("INSERT INTO people (id) VALUES ('her'), ('him')")
    await connection.execute("INSERT INTO folders (id) VALUES ('f1')")


async def _face(
    connection: Connection, track: str, asset: str, person: str | None, attribution: str | None
) -> None:
    await connection.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " person_id, attribution, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, ?, 0)",
        (track, asset, person, attribution),
    )


async def _agree(connection: Connection) -> list[tuple[str, ...]]:
    """The kept rows, after checking they are the rule read fresh."""
    kept = [tuple(str(one) for one in row) for row in await connection.execute_fetchall(_KEPT)]
    fresh = sorted(
        tuple(str(one) for one in row)
        for row in await connection.execute_fetchall(schema_kept.DISAGREEMENTS_NOW)
    )
    assert kept == fresh
    return kept


async def test_the_kept_disagreements_follow_every_write(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await _face(connection, "t1", "a1", "him", "matched")
        await _face(connection, "t2", "a2", None, None)
        assert await _agree(connection) == []

        # A pass files her on a file whose face Sift named him.
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id, source) VALUES ('a1', 'her', 'folder')"
        )
        assert await _agree(connection) == [("a1", "her", "folder", "0")]
        # The same values written again move nothing; the word the pass wrote moves the row.
        await connection.execute("UPDATE asset_people SET source = 'folder'")
        await connection.execute("UPDATE asset_people SET source = 'filename'")
        assert await _agree(connection) == [("a1", "her", "filename", "0")]
        # Filed by a person's hand: not a pass's evidence.
        await connection.execute("UPDATE asset_people SET source = NULL")
        assert await _agree(connection) == []
        await connection.execute("UPDATE asset_people SET source = 'folder'")
        assert len(await _agree(connection)) == 1

        # The face only asked about, then confirmed as him, then named as her, then nobody.
        await connection.execute("UPDATE face_tracks SET attribution = 'suggested' WHERE id = 't1'")
        assert await _agree(connection) == []
        await connection.execute("UPDATE face_tracks SET attribution = 'confirmed' WHERE id = 't1'")
        assert len(await _agree(connection)) == 1
        await connection.execute("UPDATE face_tracks SET person_id = 'her' WHERE id = 't1'")
        assert await _agree(connection) == []
        await connection.execute("UPDATE face_tracks SET person_id = 'him' WHERE id = 't1'")
        assert len(await _agree(connection)) == 1

        # A second face: with no name it waits, asked about as her it may be her. Taken away again.
        await _face(connection, "t3", "a1", None, None)
        assert await _agree(connection) == [("a1", "her", "folder", "1")]
        await connection.execute(
            "UPDATE face_tracks SET person_id = 'her', attribution = 'suggested' WHERE id = 't3'"
        )
        assert await _agree(connection) == []
        await connection.execute("DELETE FROM face_tracks WHERE id = 't3'")
        assert len(await _agree(connection)) == 1

        # The face moved to another file, and back.
        await connection.execute("UPDATE face_tracks SET asset_id = 'a2' WHERE id = 't1'")
        assert await _agree(connection) == []
        await connection.execute("UPDATE face_tracks SET asset_id = 'a1' WHERE id = 't1'")
        assert len(await _agree(connection)) == 1

        # A face with no name says nothing, until it is refused as her; the refusal taken back.
        await connection.execute(
            "UPDATE face_tracks SET person_id = NULL, attribution = NULL WHERE id = 't1'"
        )
        assert await _agree(connection) == []
        await connection.execute(
            "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES ('t1', 'her', 0)"
        )
        assert await _agree(connection) == [("a1", "her", "folder", "1")]
        await connection.execute("DELETE FROM face_rejections")
        assert await _agree(connection) == []
        await connection.execute(
            "UPDATE face_tracks SET person_id = 'him', attribution = 'matched' WHERE id = 't1'"
        )
        assert len(await _agree(connection)) == 1

        # The filing moved to another file, taken off, put back, and the file removed.
        await connection.execute("UPDATE asset_people SET asset_id = 'a2' WHERE asset_id = 'a1'")
        assert await _agree(connection) == []
        await connection.execute("UPDATE asset_people SET asset_id = 'a1' WHERE asset_id = 'a2'")
        assert len(await _agree(connection)) == 1
        await connection.execute("DELETE FROM asset_people")
        assert await _agree(connection) == []
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id, source) VALUES ('a1', 'her', 'folder')"
        )
        assert len(await _agree(connection)) == 1
        await connection.execute("DELETE FROM asset_people WHERE asset_id = 'a1'")
        await connection.execute("DELETE FROM assets WHERE id = 'a1'")
        assert await _agree(connection) == []


async def test_a_library_at_version_46_gets_the_disagreements_worked_out(
    temp_db: Database,
) -> None:
    """The step creates what is kept and fills it from what is there, and a second boot changes
    nothing."""
    async with temp_db.write() as connection:
        await _library(connection)
        await _face(connection, "t1", "a1", "him", "matched")
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id, source) VALUES ('a1', 'her', 'folder')"
        )
        for kind in ("TRIGGER", "INDEX", "TABLE"):
            for name in [name for one, name in _CREATED_47 if one == kind]:
                await connection.execute(
                    # nosemgrep: sift-no-string-built-sql (module constants)
                    splice("DROP {{KIND}} IF EXISTS {{NAME}}", KIND=kind, NAME=name)
                )
        await faces_schema.initialize(connection, on_disk=46)
        assert len(await _agree(connection)) == 1
        assert await _moved(connection) > 0
        await faces_schema.initialize(connection, on_disk=47)
        assert len(await _agree(connection)) == 1


async def _moved(connection: Connection) -> int:
    rows = list(await connection.execute_fetchall(_MOVED))
    return int(rows[0][0])


async def test_every_write_the_likenesses_rest_on_marks_them_moved(temp_db: Database) -> None:
    """A reference, a group's middle, status or model, a group crossing the line of faces it must
    hold to be compared, and a folder's proposal each move the mark; other writes do not."""
    at_least = tuning.GROUP_AT_LEAST
    async with temp_db.write() as connection:
        await _library(connection)
        start = await _moved(connection)

        async def moves(statement: str, values: tuple[str, ...] = (), *, by: bool = True) -> None:
            before = await _moved(connection)
            await connection.execute(statement, values)
            assert (await _moved(connection) > before) is by, statement

        await moves(
            "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
            " VALUES ('g1', 'open', x'00', 0, 0, 0)"
        )
        await moves("UPDATE face_piles SET centroid = x'01' WHERE id = 'g1'")
        await moves("UPDATE face_piles SET status = 'ignored' WHERE id = 'g1'")
        await moves("UPDATE face_piles SET recognizer = 'r1' WHERE id = 'g1'")
        await moves("UPDATE face_piles SET size = 9 WHERE id = 'g1'", by=False)
        for one in range(at_least - 1):
            await moves(
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " pile_id, created_at) VALUES (?, 'a1', 0, 0, 1, 1.0, 'g1', 0)",
                (f"u{one}",),
                by=False,
            )
        await moves(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " pile_id, created_at) VALUES ('u-last', 'a1', 0, 0, 1, 1.0, 'g1', 0)"
        )
        # Named out of the group below the line, then put back over it.
        await moves("UPDATE face_tracks SET person_id = 'her' WHERE id = 'u-last'")
        await moves("UPDATE face_tracks SET person_id = NULL WHERE id = 'u-last'")
        # A face gone takes it under the line; the next one changes nothing.
        await moves("DELETE FROM face_tracks WHERE id = 'u0'")
        await moves("UPDATE face_tracks SET person_id = 'her' WHERE id = 'u-last'", by=False)
        await moves("DELETE FROM face_tracks", by=False)
        await moves(
            "INSERT INTO face_references (id, person_id, crop_digest, recognizer, embedding,"
            " quality, origin, created_at) VALUES ('r1', 'her', 'c', 'r1', x'00', 1.0, 'added', 0)"
        )
        await moves("UPDATE face_references SET retired_at = 1 WHERE id = 'r1'")
        await moves("DELETE FROM face_references")
        await moves(
            "INSERT INTO face_pile_proposals (pile_id, person_id, reason, folder_id, files,"
            " of_files, state, created_at, updated_at)"
            " VALUES ('g1', 'her', 'folder', 'f1', 1, 1, 'pending', 0, 0)"
        )
        await moves("UPDATE face_pile_proposals SET state = 'refused'")
        await moves("DELETE FROM face_pile_proposals")
        await moves("DELETE FROM face_piles")
        assert await _moved(connection) > start


async def _plan(connection: Connection, statement: str, values: object) -> list[str]:
    rows = await connection.execute_fetchall(
        # EXPLAIN takes a statement, not a value, so there is no placeholder to pass it in.
        "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
        values,
    )
    return [str(row[3]) for row in rows]


async def test_the_kept_reads_take_the_plans_a_large_library_needs(temp_db: Database) -> None:
    """Seeded as a real library is skewed: a viewer row for every file and few disagreements,
    many faces in groups and few refusals, the few unmeasured. The few drive each join, and a group's first faces and
    a group's status are each one range of an index."""
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute(
            "CREATE TABLE viewer_assets (user_id TEXT NOT NULL, asset_id TEXT NOT NULL,"
            " concealed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, asset_id))"
            " WITHOUT ROWID"
        )
        await connection.execute(
            "CREATE TABLE viewer_entity_counts (user_id TEXT NOT NULL, kind TEXT NOT NULL,"
            " object_id TEXT NOT NULL, permitted INTEGER NOT NULL DEFAULT 0,"
            " concealed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, kind, object_id))"
            " WITHOUT ROWID"
        )
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 4000)"
            " INSERT INTO viewer_assets (user_id, asset_id) SELECT 'u', 'x' || i FROM n"
        )
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 300)"
            " INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
            " SELECT 'g' || i, 'open', x'00', 0, 0, 0 FROM n"
        )
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000)"
            " INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " pile_id, created_at) SELECT 'f' || i, 'a1', 0, 0, 1, (i % 7) / 7.0,"
            " 'g' || (1 + i % 300), 0 FROM n"
        )
        await connection.execute(
            "INSERT INTO viewer_entity_counts (user_id, kind, object_id, permitted)"
            " SELECT 'u', 'pile', id, 10 FROM face_piles"
        )
        # Measured while the kept rows and the refusals were none, as a library is after the step
        # that made them: the planner then guesses them large.
        await connection.execute("ANALYZE")
        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 40)"
            " INSERT INTO face_disagreements SELECT 'x' || i, 'her', 'folder', 0 FROM n"
        )
        await connection.execute(
            "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES ('f1', 'her', 0)"
        )

        await connection.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 40)"
            " UPDATE face_tracks SET person_id = 'her', attribution = 'suggested'"
            " WHERE id IN (SELECT 'f' || (i + 100) FROM n)"
        )

        disagreeing = await _plan(connection, store_showing_others._SHOWN, {"viewer": "u"})
        refusals = await _plan(
            connection,
            store_kept._REFUSALS_BY_PILE,
            {"viewer": "u", "reveal": 0, "piles": '["g1"]'},
        )
        asked = await _plan(
            connection, store_kept._PILE_ASKED, {"pairs": '[["g1", "her"]]', "each": 3}
        )
        heads = await _plan(connection, store_kept._PILE_HEADS, ('["g1"]', 3))
        from sift.kernel.access.repository import read_waiting

        asking = await _plan(
            connection, store_kept._ASKED_BY, {"viewer": "u", "reveal": 0, "people": '["her"]'}
        )
        sizes = await _plan(
            connection,
            read_waiting._SIZES,
            {"viewer": "u", "reveal": 0, "pile_status": "open", "at_least": 5},
        )

    assert disagreeing[0].startswith("SCAN d"), disagreeing
    assert refusals[0].startswith("SCAN r"), refusals
    assert any("ix_face_tracks_pile_heads" in step for step in heads), heads
    assert not any("TEMP B-TREE" in step for step in heads), heads
    assert any("ix_face_tracks_pile_heads" in step for step in asked), asked
    assert not any("TEMP B-TREE" in step for step in asked), asked
    assert any("ix_face_tracks_person_suggested" in step for step in asking), asking
    assert not any(step.startswith("SCAN t") or step.startswith("SCAN va") for step in asking)
    # The kept sizes, sought by viewer, status and vault: one row a group size, never a group.
    assert sizes == [
        "SEARCH face_pile_sizes USING PRIMARY KEY (user_id=? AND status=? AND revealed=?)"
    ], sizes
