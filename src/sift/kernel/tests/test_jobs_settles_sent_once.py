# SPDX-License-Identifier: AGPL-3.0-or-later
"""One act of many steps asks for each whole-library pass once, at its end."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler

pytestmark = pytest.mark.usefixtures("clean_handlers")


@pytest.mark.integration
async def test_settles_asked_for_inside_one_act_are_sent_once_each_at_its_end(
    job_queue: JobQueue, temp_db: Database
) -> None:
    from sift.kernel.jobs.queue_enqueue import HELD, settles_sent_once

    async def handler(_context: JobContext) -> None:
        return None

    register_handler("sweeping", handler, name="Sweeping", alone=True)
    register_handler("tidying", handler, name="Tidying")

    async def waiting() -> list[str]:
        rows = await temp_db.fetch_all("SELECT type FROM jobs ORDER BY type", ())
        return [str(row["type"]) for row in rows]

    with pytest.raises(RuntimeError):
        async with settles_sent_once():
            for _step in range(3):
                assert await job_queue.enqueue_when_settled("sweeping", delay=0) == HELD
            async with settles_sent_once():
                await job_queue.enqueue_when_settled("tidying", {"full": True}, delay=0)
            await job_queue.enqueue_when_settled("tidying", delay=0)
            assert await waiting() == []
            raise RuntimeError("a step failed")

    assert await waiting() == ["sweeping", "tidying", "tidying"]
    assert await job_queue.enqueue_when_settled("sweeping", delay=0) != HELD
