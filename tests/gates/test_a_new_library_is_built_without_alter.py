# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest

import sift.main  # noqa: F401
from sift.kernel.db import Database

pytestmark = pytest.mark.gate


async def test_a_new_library_is_built_without_altering_a_table(tmp_path: Path) -> None:
    database = Database(tmp_path / "new.sqlite3")
    await database.connect()
    said: list[str] = []
    try:
        async with database.write() as connection:
            await connection.set_trace_callback(said.append)
        await database.initialize_schema()
    finally:
        await database.close()

    statements = [" ".join(one.split()).upper() for one in said]
    assert sum(one.startswith("CREATE TABLE") for one in statements) > 50
    assert [one for one in statements if one.startswith("ALTER TABLE")] == []
