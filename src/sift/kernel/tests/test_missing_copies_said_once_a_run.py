# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run over files whose copies are gone says so in one line with the count; each file's own line
is at debug."""

from __future__ import annotations

import pytest
from structlog.testing import capture_logs

from sift.kernel.db import Database
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
    JobQueue,
    WorkerPool,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.media_sources import CopiesGone
from sift.kernel.tests.jobs_helpers import drain

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


async def test_missing_copies_are_counted_on_the_runs_last_line(
    job_queue: JobQueue, temp_db: Database
) -> None:
    async def read(context: JobContext) -> None:
        if context.payload["n"] == 0:
            raise JobFailedPermanently("the file does not decode")
        raise CopiesGone("none of the 1 known copies of this file is where it was")

    register_handler("probe", read, name="Test job", family=Family.OTHER)
    for n in range(6):
        await job_queue.enqueue("probe", {"n": n})
    ledger = Ledger(temp_db, families_of={"probe": Family.OTHER})
    pool = WorkerPool(job_queue, concurrency=2, ledger=ledger)
    with capture_logs() as logs:
        await pool.start()
        try:
            await drain(job_queue)
        finally:
            await pool.stop()
        await ledger.settle({}, settings={})

    levels = sorted(one["log_level"] for one in logs if one["event"] == "job.failed")
    assert levels == ["debug"] * 5 + ["warning"]
    (ended,) = [one for one in logs if one["event"] == "ledger.run_finished"]
    assert (ended["log_level"], ended["jobs_failed"], ended["gone"]) == ("info", 6, 5)
