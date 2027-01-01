# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.auth.schema import SESSIONS_VERSION, initialize_sessions

pytestmark = pytest.mark.integration


async def test_a_database_that_already_has_the_table_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await initialize_sessions(connection, on_disk=SESSIONS_VERSION)

        rows = list(
            await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'sessions'"
            )
        )

    assert rows == []


async def test_a_fresh_database_gets_the_table_and_its_indexes(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await initialize_sessions(connection, on_disk=0)

        tables = list(
            await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'sessions'"
            )
        )
        indexes = list(
            await connection.execute_fetchall(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'sessions' "
                "AND name LIKE 'ix_%'"
            )
        )

    assert [row["name"] for row in tables] == ["sessions"]
    assert len(indexes) == 2
