# SPDX-License-Identifier: AGPL-3.0-or-later
"""The synthetic library is the same shape at every size where a walk's price depends on it, and
is left as a start leaves a library."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sift.kernel.access import gone_from_hidden
from sift.kernel.db import Database
from sift.slices.insights import schema
from sift.testing.fixture_library import PRESS_SHOWN, fixture_library

_SHOWN = (
    "SELECT COUNT(*) AS n FROM viewer_assets"
    " WHERE user_id = ? AND asset_id IN (SELECT value FROM json_each(?))"
)


@pytest.mark.parametrize("files", [2_000, 6_000])
async def test_the_press_files_are_half_shown_to_the_first_guest_at_every_size(
    tmp_path: Path, files: int
) -> None:
    """A press costs by the answers it moves, so the walk's presses move as many at both sizes."""
    lib = await fixture_library(files, 7, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        row = await database.fetch_one(_SHOWN, (lib.guests[0], json.dumps(lib.press_files)))
        async with database.write() as connection:
            every = {**schema._DEPARTS, **gone_from_hidden.TRIGGERS}
            behind = await gone_from_hidden.not_first(connection, every)
    finally:
        await database.close()
    assert len(set(lib.press_files)) == 2 * PRESS_SHOWN
    assert row is not None and row["n"] == PRESS_SHOWN
    # A start over the built library has nothing to put back in its order.
    assert behind == []
