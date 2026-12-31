# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the record of saves costs: a page of it, and the delete of a file nobody saved."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.sql_splice import splice
from sift.slices.browse.schema import SAVE_LOG_VERSION, initialize_save_log
from sift.slices.browse.service import _RECENT_SAVES

pytestmark = pytest.mark.anyio

# What a deleted file's own delete asks of the saves, for the key that forgets the file.
_ITS_SAVES = "SELECT 1 FROM save_log WHERE asset_id = :file"


async def _plan(database: Database, statement: str, bound: object) -> str:
    asked = splice("EXPLAIN QUERY PLAN {{ASKED}}", ASKED=statement)
    rows = await database.fetch_all(asked, bound)  # type: ignore[arg-type]
    return " / ".join(str(row["detail"]) for row in rows)


async def _no_save_is_read_for_another(database: Database) -> None:
    page = await _plan(database, _RECENT_SAVES, (50, 0))
    assert "ix_save_recent" in page and "TEMP B-TREE" not in page, page
    its = await _plan(database, _ITS_SAVES, {"file": "A"})
    assert "SEARCH save_log USING" in its and "ix_save_asset" in its, its


async def test_a_page_and_a_deleted_file_read_their_own_saves(temp_db: Database) -> None:
    """Every save was read, and sorted, for one page, and read again for each file deleted."""
    await temp_db.initialize_schema()
    await _no_save_is_read_for_another(temp_db)


async def test_an_older_record_gains_both_and_keeps_its_saves(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX ix_save_recent")
        await connection.execute("DROP INDEX ix_save_asset")
        for at in (1, 3, 2):
            await connection.execute(
                "INSERT INTO save_log (id, saved_at) VALUES (?, ?)", (f"S{at}", at)
            )
        for _ in range(2):
            await initialize_save_log(connection, SAVE_LOG_VERSION - 1)
    await _no_save_is_read_for_another(temp_db)
    rows = await temp_db.fetch_all(_RECENT_SAVES, (2, 0))
    assert [(row["id"], row["total_count"]) for row in rows] == [("S3", 3), ("S2", 3)]
