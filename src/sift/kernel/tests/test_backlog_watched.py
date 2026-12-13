# SPDX-License-Identifier: AGPL-3.0-or-later
"""A kept count reads only columns a mark watches, and a write that changes none leaves no mark."""

from __future__ import annotations

import pytest

from sift.kernel.content import ContentStore, backlog
from sift.kernel.content.backlog import Term, unwatched
from sift.kernel.content.identity_counts import (
    _IN_ROOTS,
    _LACKS_DERIVATIVE_OF,
    _NOT_VERDICTED,
    _OUTSIDE_REFUSING_ROOTS,
    LACKS_FINGERPRINT,
)
from sift.kernel.content.presence import HAS_A_PRESENT_COPY
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces.store_found import _LACKS_SCAN, _NEVER_SCANNED
from sift.slices.music.store import LACKS_AUDIO_FINGERPRINT
from sift.slices.semantic.records import _LACKS_DESCRIPTION
from sift.slices.watermarks.store import _LACKS_READING

#: Every condition the passes' kept counts are made of.
_EVERY_LACK = (
    HAS_A_PRESENT_COPY,
    _IN_ROOTS,
    _OUTSIDE_REFUSING_ROOTS,
    _NOT_VERDICTED,
    LACKS_FINGERPRINT,
    *_LACKS_DERIVATIVE_OF.values(),
    _LACKS_SCAN,
    _NEVER_SCANNED,
    LACKS_AUDIO_FINGERPRINT,
    _LACKS_DESCRIPTION,
    _LACKS_READING,
)


@pytest.mark.parametrize("condition", _EVERY_LACK)
def test_every_pass_count_reads_only_watched_columns(condition: str, temp_db: Database) -> None:
    assert unwatched(Term(condition)) == set()


@pytest.mark.parametrize(
    ("condition", "missing"),
    [
        ("a.title IS NULL", {"assets.title"}),
        (
            "NOT EXISTS (SELECT 1 FROM derivatives x WHERE x.asset_id = a.id AND x.created_at > 0)",
            {"derivatives.created_at"},
        ),
        (
            "EXISTS (SELECT 1 FROM file_verdicts AS q WHERE q.asset_id = a.id AND q.at > 0)",
            {"file_verdicts.at"},
        ),
        ("EXISTS (SELECT 1 FROM asset_tags t WHERE t.asset_id = a.id)", {"asset_tags.asset_id"}),
        (
            "EXISTS (SELECT 1 FROM derivatives d JOIN loops p ON p.asset_id = d.asset_id"
            " WHERE d.asset_id = a.id)",
            {"loops.asset_id"},
        ),
        ("z.id IS NULL", {"z.id"}),
    ],
)
def test_a_column_no_mark_watches_through_any_alias_is_never_kept(
    condition: str, missing: set[str], temp_db: Database
) -> None:
    assert unwatched(Term(condition)) == missing


def test_an_alias_is_read_in_the_bracket_that_gives_it(temp_db: Database) -> None:
    both = (
        "NOT EXISTS (SELECT 1 FROM face_scans s WHERE s.asset_id = a.id AND s.coverage >= 1.0)"
        " OR EXISTS (SELECT 1 FROM watermark_reads s WHERE s.asset_id = a.id"
        " AND s.matcher_version IS NOT ?)"
    )
    assert unwatched(Term(both)) == set()
    assert unwatched(Term(both.replace("s.matcher_version", "s.coverage"))) == {
        "watermark_reads.coverage"
    }


async def _marks(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM backlog_moved")
    assert row is not None
    return int(row["n"])


async def test_a_picture_or_verdict_written_again_unchanged_leaves_no_mark(
    temp_db: Database, content_store: ContentStore
) -> None:
    asset_id = new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, 'image', 1)",
        (asset_id, f"digest-{asset_id}"),
    )
    await temp_db.execute(
        "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, recipe_version,"
        " created_at) VALUES (?, ?, 'thumb', 'p', '', 1, 1)",
        (new_id(), asset_id),
    )
    await temp_db.execute(
        "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
        " VALUES (?, 'previews', 'unreadable', 'r', 0, 1)",
        (asset_id,),
    )
    await temp_db.execute("DELETE FROM backlog_moved")
    await temp_db.execute(
        "UPDATE derivatives SET created_at = 2, rel_cache_path = 'q', size_bytes = 5"
        " WHERE asset_id = ?",
        (asset_id,),
    )
    await temp_db.execute(
        "UPDATE file_verdicts SET at = 2, reason = 'again', code = 'too_short' WHERE asset_id = ?",
        (asset_id,),
    )
    assert await _marks(temp_db) == 0
    await temp_db.execute(
        "UPDATE derivatives SET recipe_version = 2 WHERE asset_id = ?", (asset_id,)
    )
    assert await _marks(temp_db) == 1
    await temp_db.execute("DELETE FROM backlog_moved")
    await temp_db.execute("UPDATE file_verdicts SET transient = 1 WHERE asset_id = ?", (asset_id,))
    assert await _marks(temp_db) == 1


def test_every_marking_table_is_known_to_the_door(temp_db: Database) -> None:
    for table in ("assets", "asset_locations", "derivatives", "file_verdicts", "face_scans"):
        assert table in backlog.WATCHED


async def test_a_library_at_content_version_38_gets_the_narrowed_marks(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.content import schema

    # The old triggers are made here, which would register their tables as watching every column.
    monkeypatch.setattr(backlog, "WATCHED", dict(backlog.WATCHED))
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        await connection.execute("DROP TRIGGER backlog_derivatives_moved")
        await connection.execute("DROP TRIGGER backlog_file_verdicts_moved")
        for table in ("derivatives", "file_verdicts"):
            await connection.execute(backlog.marks(table)[2])
        await schema.initialize_content(connection, on_disk=38)
        rows = await connection.execute_fetchall(
            "SELECT name, sql FROM sqlite_master WHERE name IN"
            " ('backlog_derivatives_moved', 'backlog_file_verdicts_moved')"
        )
    found = {str(row[0]): str(row[1]) for row in rows}
    assert "AFTER UPDATE OF asset_id, kind, recipe_version" in found["backlog_derivatives_moved"]
    assert "AFTER UPDATE OF asset_id, product, transient" in found["backlog_file_verdicts_moved"]
