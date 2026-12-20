# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a swap's Undo lets go: only what the swap made and nothing holds, asked as every other
door that lets a row go asks it (`catalog.held_among`)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

import sift.main  # noqa: F401 (imported for its side effect: every component registers its schema)
from sift.kernel.access import Role
from sift.kernel.db import Database
from sift.slices.swap import receipt
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.anyio


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "library.sqlite3")
    await database.connect()
    await database.initialize_schema()
    yield database
    await database.close()


async def _count(db: Database, sql: str) -> int:
    row = await db.fetch_one(sql, ())
    assert row is not None
    return int(row["n"])


async def test_a_site_or_a_person_a_grant_names_is_kept(library: Database) -> None:
    async with library.write() as connection:
        await connection.execute(
            "INSERT INTO sites (id, name, name_sort, created_at) VALUES"
            " ('s-shared', 'Clipyard', 'clipyard', 1), ('s-free', 'Northlight', 'northlight', 1)"
        )
        await connection.execute(
            "INSERT INTO people (id, name, name_sort, created_at) VALUES"
            " ('p-shared', 'Wren Halloway', 'wren', 1), ('p-free', 'Bryn Calloway', 'bryn', 1)"
        )
    guest = await create_user(library, Role.GUEST)
    async with library.write() as connection:
        await connection.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES ('g-1', 'site', 's-shared', ?, 'share', 1),"
            " ('g-2', 'person', 'p-shared', ?, 'restrict', 1)",
            (guest.id, guest.id),
        )

    made = receipt._Made(people=("p-shared", "p-free"), sites=("s-shared", "s-free"))
    assert await receipt._let_go(library, made) == (1, 1)

    assert await _count(library, "SELECT COUNT(*) AS n FROM sites WHERE id = 's-shared'") == 1
    assert await _count(library, "SELECT COUNT(*) AS n FROM people WHERE id = 'p-shared'") == 1
    assert await _count(library, "SELECT COUNT(*) AS n FROM sites WHERE id = 's-free'") == 0
    assert await _count(library, "SELECT COUNT(*) AS n FROM people WHERE id = 'p-free'") == 0
