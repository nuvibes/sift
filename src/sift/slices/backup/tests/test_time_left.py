# SPDX-License-Identifier: AGPL-3.0-or-later
"""A backup on Activity: one row for every run, pressed or on its schedule, whose Time left comes
from this run's own measured pace and from nothing before it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest

from sift.kernel.jobs.families import HOUSEKEEPING, OwnEstimate, own_estimate
from sift.slices.backup.jobs import BACKUP_RUN, Pace, register_handlers, run_backup
from sift.slices.backup.service import TASK_ID
from sift.slices.backup.tests.test_jobs import Ran

pytestmark = pytest.mark.anyio


class Clock:
    def __init__(self) -> None:
        self.at = 100.0

    def __call__(self) -> float:
        return self.at


def test_backups_are_one_row_on_activity_tied_to_their_task() -> None:
    (chore,) = [one for one in HOUSEKEEPING if one.job_type == BACKUP_RUN]
    assert chore.task == TASK_ID
    # Priced by its own run, never by the runs before it.
    assert not chore.priced


async def test_time_left_is_measured_in_this_run_and_calculating_until_then() -> None:
    clock = Clock()
    pace = Pace(clock)
    assert pace.time_left() == OwnEstimate(), "nothing running"
    pace.started()
    await pace.heard(0.0)
    assert pace.time_left() == OwnEstimate(), "nothing written yet"
    await pace.heard(0.1)
    clock.at += 1
    await pace.heard(0.12)
    assert pace.time_left() == OwnEstimate(), "too short a stretch to measure"
    clock.at += 9
    await pace.heard(0.3)
    # 0.2 of it in 10 seconds: the 0.7 left takes 35.
    assert pace.time_left() == OwnEstimate(seconds=35)
    pace.ended()
    assert pace.time_left() == OwnEstimate()


async def test_a_run_tells_its_pace_and_activity_reads_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    pace = Pace(clock)
    seen: list[OwnEstimate] = []

    async def run_scheduled(
        *, pressed: bool, report: Callable[[float], Awaitable[None]], stopped: object
    ) -> SimpleNamespace:
        del pressed, stopped
        await report(0.2)
        clock.at += 4
        await report(0.6)
        seen.append(own_estimate(BACKUP_RUN) or OwnEstimate(waiting=True))
        return SimpleNamespace(name="library-backup.zip")

    service = SimpleNamespace(
        run_scheduled=run_scheduled, starts_on_its_own=lambda: _true(), record_saved=None
    )
    monkeypatch.setattr("sift.slices.backup.jobs.register_handler", lambda *a, **k: None)
    register_handlers(service=service, queue=None, pace=pace)  # type: ignore[arg-type]
    ran = Ran(pressed=True)
    await run_backup(ran, service=service, queue=None, pace=pace)  # type: ignore[arg-type]

    # 0.4 in 4 seconds: the 0.4 left takes 4 more.
    assert seen == [OwnEstimate(seconds=4)]
    assert ran.progress[:2] == [0.2, 0.6], "the job's own progress is still told"
    assert own_estimate(BACKUP_RUN) == OwnEstimate(), "a finished run says no time"


async def _true() -> bool:
    return True
