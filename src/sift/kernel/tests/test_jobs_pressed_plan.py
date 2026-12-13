# SPDX-License-Identifier: AGPL-3.0-or-later
"""Activity's poll counts pressed work by a seek on the runs since its id, never the finished rows."""

from __future__ import annotations

import json

from sift.kernel.db import Database
from sift.kernel.ids import floor_at
from sift.kernel.jobs import JobQueue
from sift.kernel.jobs.queue_reads import _PRESSED_SINCE


async def test_pressed_work_is_read_from_the_runs_since_never_from_every_row_of_its_types(
    temp_db: Database, job_queue: JobQueue
) -> None:
    async with temp_db.read() as connection:
        rows = await connection.execute_fetchall(
            "EXPLAIN QUERY PLAN " + _PRESSED_SINCE,  # nosemgrep: sift-no-string-built-sql
            ("$.again", json.dumps(["identify_file"]), floor_at(0)),
        )
    steps = [str(row[3]) for row in rows]
    assert steps[0] == "SEARCH top USING INDEX ix_jobs_tops_by_id (id>?)", steps
    assert any(step.startswith("SEARCH j USING INDEX ix_jobs_family") for step in steps), steps
    assert not any(
        "ix_jobs_by_type" in step or step.startswith(("SCAN j ", "SCAN top")) for step in steps
    ), steps
