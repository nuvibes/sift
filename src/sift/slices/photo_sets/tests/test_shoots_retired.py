# SPDX-License-Identifier: AGPL-3.0-or-later
"""The step that retires proposing shoots: their tables and the pass's jobs go, every Photo Set a
shoot became stays exactly as it was."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.db import Connection, Database
from sift.slices.photo_sets import shoots_retired

pytestmark = pytest.mark.integration

#: The tables as the last build that proposed shoots created them.
_OLD_TABLES = (
    "CREATE TABLE shoot_proposals (id TEXT PRIMARY KEY,"
    " person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,"
    " name TEXT NOT NULL, found_at INTEGER NOT NULL)",
    "CREATE TABLE shoot_proposal_items ("
    " proposal_id TEXT NOT NULL REFERENCES shoot_proposals(id) ON DELETE CASCADE,"
    " asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,"
    " position INTEGER NOT NULL, named INTEGER NOT NULL, PRIMARY KEY (proposal_id, asset_id))",
    "CREATE TABLE shoot_refusals ("
    " asset_id TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,"
    " created_at INTEGER NOT NULL)",
    "CREATE TABLE shoot_sets (proposal_id TEXT PRIMARY KEY, photo_set_id TEXT NOT NULL,"
    " decision_id TEXT, made_at INTEGER NOT NULL)",
    "CREATE INDEX ix_shoot_proposals_found ON shoot_proposals(found_at DESC, id DESC)",
    "CREATE INDEX ix_shoot_items_order ON shoot_proposal_items(proposal_id, position)",
    "CREATE INDEX ix_shoot_sets_made ON shoot_sets(photo_set_id)",
)

_ASSET = (
    "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at)"
    " VALUES (?, ?, 'image', 1, ?, 0)"
)
_JOB = (
    "INSERT INTO jobs (id, type, state, payload, created_at, updated_at)"
    " VALUES (?, ?, ?, '{}', 0, 0)"
)


async def _library_from_before(connection: Connection, waiting: int = 1) -> None:
    """Shoots waiting and filed, a set one became with its pictures and cover, the pass's jobs."""
    for statement in _OLD_TABLES:
        await connection.execute(statement)
    await connection.execute(
        "INSERT INTO people (id, name, created_at) VALUES ('person-1', 'Juno Marsh', 0)"
    )
    for n in range(3):
        await connection.execute(_ASSET, (f"asset-{n}", f"digest-{n}", f"{n}.jpg"))
    await connection.execute(
        "INSERT INTO photo_sets (id, name, cover_asset_id, origin, created_at,"
        " created_by_kind, created_by_via) VALUES ('set-1', 'Beach', 'asset-1', 'shoot', 1,"
        " 'sift', 'shoot')"
    )
    for n in range(2):
        await connection.execute(
            "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
            " VALUES ('set-1', ?, ?, 1)",
            (f"asset-{n}", n),
        )
    await connection.execute("INSERT INTO shoot_sets VALUES ('filed-1', 'set-1', 'decision-1', 1)")
    await connection.execute("INSERT INTO shoot_refusals VALUES ('asset-2', 1)")
    for n in range(waiting):
        await connection.execute(
            "INSERT INTO shoot_proposals VALUES (?, 'person-1', 'Juno Marsh', ?)", (f"p-{n}", n)
        )
        await connection.execute(
            "INSERT INTO shoot_proposal_items VALUES (?, 'asset-0', 0, 0)", (f"p-{n}",)
        )
    for state in ("queued", "running", "done"):
        await connection.execute(_JOB, (f"job-{state}", "shoots_look", state))
    await connection.execute(_JOB, ("job-other", "photo_sets_floor", "queued"))
    await connection.execute("INSERT INTO job_holds (kind, name) VALUES ('type', 'shoots_look')")


async def _every_row(database: Database) -> dict[str, list[tuple[Any, ...]]]:
    """Every table but the retired ones and the job rows, whole, in a fixed order."""
    names = await database.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        " AND name NOT LIKE 'shoot_%' AND name NOT IN ('jobs', 'job_tallies', 'job_family_tallies', 'job_holds')"
        " AND name NOT LIKE '%_fts%' ORDER BY name"
    )
    whole: dict[str, list[tuple[Any, ...]]] = {}
    for row in names:
        table = str(row["name"])
        rows = await database.fetch_all(f'SELECT * FROM "{table}"')  # noqa: S608  # nosemgrep: sift-no-string-built-sql
        whole[table] = sorted((tuple(one) for one in rows), key=repr)
    return whole


async def _tables(database: Database) -> set[str]:
    rows = await database.fetch_all(
        "SELECT name FROM sqlite_master WHERE name LIKE 'shoot_%' OR name LIKE 'ix_shoot_%'"
    )
    return {str(row["name"]) for row in rows}


async def test_the_step_drops_the_shoots_and_keeps_every_set(temp_db: Database) -> None:
    """Twice is once; every other table is the same row for row."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await _library_from_before(connection)
    before = await _every_row(temp_db)

    for _ in range(2):
        async with temp_db.write() as connection:
            await shoots_retired.initialize(connection, 1)

    assert await _every_row(temp_db) == before
    assert await _tables(temp_db) == set()
    jobs = await temp_db.fetch_all("SELECT id FROM jobs WHERE id LIKE 'job-%' ORDER BY id")
    assert [row["id"] for row in jobs] == ["job-other"]
    assert await temp_db.fetch_all("SELECT * FROM job_holds WHERE name = 'shoots_look'") == []
    # The set a shoot became, its pictures and its cover.
    kept = await temp_db.fetch_all("SELECT cover_asset_id, origin FROM photo_sets")
    assert [(row["cover_asset_id"], row["origin"]) for row in kept] == [("asset-1", "shoot")]


async def test_a_new_library_has_no_shoots_tables(temp_db: Database) -> None:
    await temp_db.initialize_schema()

    assert await _tables(temp_db) == set()
    version = await temp_db.fetch_all(
        "SELECT version FROM schema_version WHERE component = 'shoots'"
    )
    assert [row["version"] for row in version] == [shoots_retired.VERSION]
