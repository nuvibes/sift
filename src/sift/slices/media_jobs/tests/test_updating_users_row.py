# SPDX-License-Identifier: AGPL-3.0-or-later
"""Activity's row for the pages a large change to what Users see leaves, which are no task."""

from __future__ import annotations

import pytest

from sift.kernel.access.visibility_deferred import _UPDATING, Updating
from sift.kernel.db import Database
from sift.kernel.jobs.task_state import Doing
from sift.slices.media_jobs.activity_chores import updating_users


@pytest.mark.parametrize(
    ("going", "done", "total"),
    [(Updating(3_000, 4_000, filing=False), 1_000, 4_000), (Updating(500, 500, filing=True), 0, 0)],
    ids=["counted", "still finding files"],
)
async def test_its_row_says_how_many_files_are_left(
    temp_db: Database, going: Updating, done: int, total: int
) -> None:
    assert updating_users(None) == updating_users(temp_db) == []
    _UPDATING[temp_db] = going
    [row] = updating_users(temp_db)
    assert row.record.state is Doing.WORKING
    assert (row.record.done, row.record.total) == (done, total)
    # No run of it is queued, so there is none to cancel.
    assert row.record.running == row.record.waiting == row.record.left.queued == 0
    assert row.task is None and row.label == "Update what Users see"
