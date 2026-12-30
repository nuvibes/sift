# SPDX-License-Identifier: AGPL-3.0-or-later
"""While what is left is counted again after a task has ended, only that task's pass is still said
to be under way."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.jobs.work_ahead import WorkAhead
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.activity_wire import KindOfWork


async def _nothing(_context: object) -> None:
    return None


@pytest.mark.parametrize(
    ("ended", "state"), [("flashing", "working"), ("stash_arrived", "idle"), (None, "working")]
)
async def test_another_task_s_end_leaves_a_pass_at_rest_as_it_is(
    temp_db: Database, ended: str | None, state: str
) -> None:
    """Generate, Fingerprint and Identify each flashed In progress for a second when what Stash
    kept was imported, their own runs over and waiting out the gap that closes them."""
    register_handler("flashing", _nothing, name="Flashing", family=Family.GENERATE)
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={"flashing": Family.GENERATE})
    book.finished("flashing", duration_ms=1000, ok=True, media_type="image")
    row = (
        await _families(
            {"flashing": KindOfWork(done=7, outstanding=0, failed=0, waiting=3, total=10)},
            book,
            Switchboard(),
            standing={"flashing": 3},
            recount=1.0,
            ended=None if ended is None else {ended},
        )
    )["generate"]
    assert row.record.state == state


async def test_the_kinds_that_ended_since_the_count_are_named() -> None:
    ahead = WorkAhead()

    async def seven() -> int:
        return 7

    ahead.register("thumbnail", seven)
    ahead.observe([], {"thumbnail": 1, "stash_arrived": 4})
    assert (await ahead.counted()).ended == frozenset()
    ahead.observe([], {"thumbnail": 1, "stash_arrived": 5})
    assert (await ahead.counted()).ended == {"stash_arrived"}
