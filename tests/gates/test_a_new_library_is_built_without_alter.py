# SPDX-License-Identifier: AGPL-3.0-or-later
"""A new library's schema is built by CREATE alone: no step alters a table it has just made.

Every `ALTER TABLE` makes SQLite read the whole schema again, well over a megabyte of trigger text
here, so each one costs a new library's first start tens of milliseconds, and every test that
builds a database pays the same. A column a new library needs is written in its table's CREATE;
the step that adds it to a library made before it runs under `if 0 < on_disk < N:`.

`tests/gates/test_schema_shape_is_pinned.py` holds that both roads end in the same schema.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import sift.main  # noqa: F401 (imported so every component registers itself)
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
    # The listener heard the build: a quiet one would pass whatever the steps did.
    assert sum(one.startswith("CREATE TABLE") for one in statements) > 50
    assert [one for one in statements if one.startswith("ALTER TABLE")] == []
