# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Tasks page's first read after a start, which never waits for the first count of what each
pass has left."""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.work_ahead import WorkAhead
from sift.slices.media_jobs.activity_families import CALCULATING_THE_COUNT
from sift.slices.media_jobs.router import JobsPage, _page, _Shown
from sift.testing.eventually import EVENTUALLY_SECONDS


@pytest.mark.integration
async def test_the_first_read_after_a_start_says_calculating_while_the_count_is_held(
    temp_db: Database,
) -> None:
    """Held, the page answers with what the queue knows and every pass says it is calculating;
    once released, the figures are the count's."""

    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("held_kind", nothing, name="A kind counted late")
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db, summary_fresh_for=0)
    ahead = WorkAhead(fresh_for=3600.0)
    held = asyncio.Event()
    walked = 7

    async def left() -> int:
        await held.wait()
        return walked

    ahead.register("held_kind", left)
    viewer = Viewer(id="nobody", role=Role.ADMIN)

    async def page() -> JobsPage:
        return await _page(
            queue,
            ahead,
            None,
            state=None,
            job_type=None,
            parent_id=None,
            limit=10,
            offset=0,
            fold=True,
            shown=_Shown(None, viewer),
        )

    first = await asyncio.wait_for(page(), EVENTUALLY_SECONDS)
    assert "held_kind" not in first.work
    assert first.families
    assert {row.time_unknown for row in first.families.values()} == {CALCULATING_THE_COUNT}
    assert all(row.quick_seconds is None for row in first.families.values())

    held.set()
    for _ in range(20):
        await asyncio.sleep(0)
    settled = await page()
    assert settled.work["held_kind"].waiting == walked
    assert CALCULATING_THE_COUNT not in {row.time_unknown for row in settled.families.values()}
