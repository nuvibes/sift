# SPDX-License-Identifier: AGPL-3.0-or-later
"""The index over every proposed face, surest first, on a library made before it."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.faces import schema as faces_schema
from sift.slices.faces.tests.test_schema_baseline import _parents

pytestmark = pytest.mark.anyio

_INDEX = "ix_face_tracks_suggested"
_HAS_IT = "SELECT name FROM sqlite_master WHERE type = 'index' AND name = ?"


async def test_a_library_before_45_gains_the_index_and_twice_is_once(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _parents(connection)
        await faces_schema.initialize(connection, on_disk=0)
        await connection.execute("DROP INDEX ix_face_tracks_suggested")

        await faces_schema.initialize(connection, on_disk=44)
        await faces_schema.initialize(connection, on_disk=44)

        assert len(list(await connection.execute_fetchall(_HAS_IT, (_INDEX,)))) == 1
