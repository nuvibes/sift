# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

import sift.main  # noqa: F401
from sift.kernel import settings_registry
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.clock import TaskClock
from sift.slices import update_notify
from sift.testing.fixtures import FakeClock
from sift.wiring.tasks import check_for_an_update_at_start

pytestmark = pytest.mark.integration

HOUR = 3600


async def _declared(key: str) -> object:
    declared = settings_registry.get_registered(key)
    return None if declared is None else declared.default


async def _day_range() -> tuple[str, str]:
    return "23:00", "07:00"


async def _nothing(context: JobContext) -> None:
    return None


async def _waiting_checks(queue: JobQueue) -> list[int | None]:
    return [one.run_after for one in await queue.waiting_unpressed(update_notify.UPDATE_CHECK)]


async def test_a_start_leaves_one_update_check_waiting_and_it_is_due_now(
    temp_db: Database, fake_clock: FakeClock
) -> None:
    await temp_db.initialize_schema()
    register_handler(update_notify.UPDATE_CHECK, _nothing, name="Checking for a new version")
    queue = JobQueue(temp_db, clock=fake_clock.now)
    clock = TaskClock(queue, read=_declared, quiet_range=_day_range, clock=fake_clock.now)
    now = int(fake_clock.now())

    await clock.reschedule("update-check")
    assert await _waiting_checks(queue) == [now]
    await check_for_an_update_at_start(clock)
    assert await _waiting_checks(queue) == [now]

    await clock.ensure("update-check", since=now - HOUR, move=True)
    assert await _waiting_checks(queue) == [now - HOUR + update_notify.CHECK_INTERVAL_SECONDS]
    await check_for_an_update_at_start(clock)
    assert await _waiting_checks(queue) == [now]
