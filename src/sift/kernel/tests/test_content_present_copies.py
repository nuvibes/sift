# SPDX-License-Identifier: AGPL-3.0-or-later
"""The present copies' index: built new, added by the version 33 step, and the one the files stored
more than once are listed from, so that statement walks the index and never the location rows."""

from __future__ import annotations

import pytest

from sift.kernel.content import schema as content_schema
from sift.kernel.content import stored_twice
from sift.kernel.db import Connection, Database

pytestmark = pytest.mark.anyio

_INDEXES = "SELECT name FROM sqlite_master WHERE type = 'index'"


async def _indexes(connection: Connection) -> set[str]:
    return {str(row[0]) for row in await connection.execute_fetchall(_INDEXES)}


async def _library(connection: Connection) -> None:
    await content_schema.initialize_library(connection, on_disk=0)
    await content_schema.initialize_content(connection, on_disk=0)


async def test_a_new_library_has_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        assert "ix_loc_present" in await _indexes(connection)


async def test_a_library_at_version_32_gets_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP INDEX ix_loc_present")
        await content_schema.initialize_content(connection, on_disk=32)
        assert "ix_loc_present" in await _indexes(connection)


async def test_a_library_at_version_33_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP INDEX ix_loc_present")
        await content_schema.initialize_content(connection, on_disk=33)
        assert "ix_loc_present" not in await _indexes(connection)


async def test_the_files_stored_twice_are_listed_from_the_index_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        plan = " ".join(
            str(row[3])
            for row in await connection.execute_fetchall(
                # nosemgrep: sift-no-string-built-sql
                "EXPLAIN QUERY PLAN " + stored_twice.FILLED
            )
        )
    assert "COVERING INDEX ix_loc_present" in plan
