# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel import benchmarks
from sift.kernel.db import Database, registered_components

pytestmark = pytest.mark.anyio

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'scan_runs'"
_EVERYTHING = "SELECT type, name FROM sqlite_master ORDER BY type, name"


async def _everything(database: Database) -> list[tuple[str, str]]:
    return [(str(row["type"]), str(row["name"])) for row in await database.fetch_all(_EVERYTHING)]


async def test_a_fresh_library_never_makes_it(temp_db: Database) -> None:
    await temp_db.initialize_schema()

    assert await temp_db.fetch_all(_TABLES) == []


async def test_the_step_creates_nothing_at_any_version(temp_db: Database) -> None:
    before = await _everything(temp_db)
    async with temp_db.write() as connection:
        await benchmarks.initialize_benchmarks(connection, 0)
        await benchmarks.initialize_benchmarks(connection, benchmarks.VERSION)

    assert await _everything(temp_db) == before


def test_the_component_is_registered_where_a_library_records_it() -> None:
    component = registered_components()[benchmarks.COMPONENT]

    assert (component.version, component.baseline) == (benchmarks.VERSION, benchmarks.VERSION)
