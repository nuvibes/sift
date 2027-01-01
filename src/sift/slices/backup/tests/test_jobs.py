# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, JobState, registered_handlers, unlisted_job_types
from sift.kernel.jobs.clock import TaskClock
from sift.kernel.jobs.quiet_hours import next_clock_time
from sift.kernel.jobs.schedules import when_key
from sift.slices.backup.jobs import (
    BACKUP_RUN,
    BY_HAND,
    ON_SCHEDULE,
    register_handlers,
    run_backup,
)
from sift.slices.backup.naming import SAVED_MARK, is_backup_filename
from sift.slices.backup.service import (
    AT_KEY,
    DEFAULT_AT,
    EVERY_DAYS_KEY,
    FOLDER_KEY,
    KEEP_KEY,
    BackupService,
)
from sift.slices.settings_hub import SettingsService
from sift.testing.fixtures import Actors, FakeClock

pytestmark = pytest.mark.anyio

WHEN = when_key("backup")

DAY = 24 * 3600


def placed(since: float, days: int, at: str = DEFAULT_AT) -> int:
    every = days * DAY
    return next_clock_time(at, int(since) + every - min(12 * 3600, every // 2))


class Ran:
    def __init__(self, *, pressed: bool = False, by: str | None = None) -> None:
        self.progress: list[float] = []
        self.notes: list[str] = []
        self.job = SimpleNamespace(timing="now" if pressed else None)
        self.pressed_by = by

    async def set_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    async def set_note(self, note: str) -> None:
        self.notes.append(note)

    async def report_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    def called_off(self) -> bool:
        return False


@pytest.fixture
async def queue(prepared_db: Database, fake_clock: FakeClock) -> JobQueue:
    return JobQueue(prepared_db, clock=fake_clock.now)


@pytest.fixture
def clock(queue: JobQueue, preferences: SettingsService, fake_clock: FakeClock) -> TaskClock:

    async def quiet_range() -> tuple[str, str]:
        return "23:00", "07:00"

    return TaskClock(queue, read=preferences.get_app, quiet_range=quiet_range, clock=fake_clock.now)


async def turn_on(
    preferences: SettingsService,
    actors: Actors,
    folder: Path,
    *,
    every: int = 1,
    keep: int = 7,
    when: str = "work",
) -> None:
    await preferences.apply(
        actors.admin,
        {EVERY_DAYS_KEY: every, FOLDER_KEY: str(folder), KEEP_KEY: keep, WHEN: when},
    )


async def test_a_run_writes_a_backup_and_leaves_its_next_run_to_the_scheduler(
    backup: BackupService,
    queue: JobQueue,
    preferences: SettingsService,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere)
    register_handlers(service=backup, queue=queue)

    ran = Ran()
    await run_backup(ran, service=backup)  # type: ignore[arg-type]

    (saved,) = list(elsewhere.iterdir())
    assert (await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)).total == 0
    assert ran.notes == [ON_SCHEDULE, f"Saved {saved.name} on schedule."]


async def test_a_run_nobody_pressed_while_only_a_press_runs_it_backs_nothing_up(
    backup: BackupService,
    queue: JobQueue,
    elsewhere: Path,
    preferences: SettingsService,
    actors: Actors,
) -> None:
    await preferences.apply(actors.admin, {WHEN: "press", FOLDER_KEY: str(elsewhere)})
    register_handlers(service=backup, queue=queue)

    await run_backup(Ran(), service=backup)  # type: ignore[arg-type]

    assert list(elsewhere.iterdir()) == []


async def test_a_pressed_run_backs_up_whatever_the_schedule_says(
    backup: BackupService,
    queue: JobQueue,
    elsewhere: Path,
    preferences: SettingsService,
    actors: Actors,
) -> None:
    await preferences.apply(actors.admin, {WHEN: "press", FOLDER_KEY: str(elsewhere)})
    register_handlers(service=backup, queue=queue)

    ran = Ran(pressed=True)
    await run_backup(ran, service=backup)  # type: ignore[arg-type]

    (saved,) = list(elsewhere.iterdir())
    assert ran.notes == [BY_HAND, f"Saved {saved.name} by hand."]
    assert BACKUP_RUN not in unlisted_job_types()


async def test_a_pressed_run_is_kept_as_a_backup_saved_by_hand_and_deletes_nothing(
    backup: BackupService,
    queue: JobQueue,
    elsewhere: Path,
    preferences: SettingsService,
    actors: Actors,
    fake_clock: FakeClock,
) -> None:
    await turn_on(preferences, actors, elsewhere, keep=1)
    register_handlers(service=backup, queue=queue)
    library = await backup.library_mark()

    await run_backup(Ran(), service=backup)  # type: ignore[arg-type]
    (automatic,) = list(elsewhere.iterdir())
    assert is_backup_filename(automatic.name, library=library)

    fake_clock.advance(60)
    await run_backup(Ran(pressed=True), service=backup)  # type: ignore[arg-type]
    (pressed,) = [one for one in elsewhere.iterdir() if one != automatic]
    assert SAVED_MARK in pressed.name
    assert not is_backup_filename(pressed.name, library=library)
    assert automatic.exists()

    fake_clock.advance(60)
    await run_backup(Ran(), service=backup)  # type: ignore[arg-type]
    left = {one.name for one in elsewhere.iterdir()}
    assert pressed.name in left
    assert automatic.name not in left
    assert len(left) == 2


async def test_run_now_is_said_on_history_as_the_person_s_saved_backup_and_a_schedule_is_not(
    backup: BackupService,
    queue: JobQueue,
    elsewhere: Path,
    preferences: SettingsService,
    actors: Actors,
    prepared_db: Database,
    fake_clock: FakeClock,
) -> None:
    await turn_on(preferences, actors, elsewhere, keep=5)
    register_handlers(service=backup, queue=queue)

    for run in (Ran(), Ran(pressed=True, by="nobody"), Ran(pressed=True, by=actors.admin.id)):
        fake_clock.advance(60)
        await run_backup(run, service=backup)  # type: ignore[arg-type]

    rows = await prepared_db.fetch_all(
        "SELECT d.actor_id AS who, d.payload AS payload, s.kind AS kind, s.subject_id AS id"
        " FROM workbench_decisions d JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'saved'"
    )
    [(who, payload, kind, name)] = [tuple(row) for row in rows]
    assert (who, kind) == (actors.admin.id, "backup")
    assert Path(json.loads(payload)["folder"]).resolve() == elsewhere.resolve()
    assert SAVED_MARK in name and (elsewhere / name).is_file()


async def test_a_backup_missed_while_the_machine_was_off_is_claimable_the_moment_it_is_back(
    backup: BackupService,
    queue: JobQueue,
    clock: TaskClock,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere)
    register_handlers(service=backup, queue=queue)
    moment = await clock.ensure("backup", since=int(fake_clock.now()))
    assert moment == placed(fake_clock.now(), 1)
    assert moment > fake_clock.now()

    assert await queue.claim("a-worker") is None, "nothing claims it while its time is ahead"

    fake_clock.advance(7 * 24 * 3600)
    claimed = await queue.claim("a-worker")

    assert claimed is not None
    assert claimed.type == BACKUP_RUN


async def test_a_second_schedule_is_not_queued_beside_a_pending_one(
    backup: BackupService,
    queue: JobQueue,
    clock: TaskClock,
    preferences: SettingsService,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere)
    register_handlers(service=backup, queue=queue)

    await clock.ensure("backup")
    await clock.ensure("backup")

    assert (await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)).total == 1


async def test_nothing_is_queued_while_the_schedule_is_off(
    backup: BackupService, queue: JobQueue, clock: TaskClock
) -> None:
    register_handlers(service=backup, queue=queue)

    assert await clock.ensure("backup") is None
    assert (await queue.list(job_type=BACKUP_RUN)).total == 0


async def test_a_weekly_schedule_waits_a_week_from_the_last_run(
    backup: BackupService,
    queue: JobQueue,
    clock: TaskClock,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere, every=7)
    register_handlers(service=backup, queue=queue)
    await clock.ensure("backup", since=int(fake_clock.now()))

    queued = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
    assert queued.jobs[0].run_after == placed(fake_clock.now(), 7)


async def test_changing_the_schedule_moves_the_waiting_run_and_off_takes_it_back(
    backup: BackupService,
    queue: JobQueue,
    clock: TaskClock,
    preferences: SettingsService,
    fake_clock: FakeClock,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere)
    register_handlers(service=backup, queue=queue)
    await queue.enqueue(BACKUP_RUN, {})
    ran = await queue.claim("a-worker")
    assert ran is not None
    await queue.complete(ran.id, "a-worker")
    waiting = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
    assert [one.run_after for one in waiting.jobs] == [placed(fake_clock.now(), 1)]

    await preferences.apply(actors.admin, {EVERY_DAYS_KEY: 7})
    await clock.reschedule("backup")
    waiting = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
    assert [one.run_after for one in waiting.jobs] == [placed(fake_clock.now(), 7)], (
        "moved to a week after the last run, and not doubled"
    )

    await preferences.apply(actors.admin, {AT_KEY: "14:30"})
    await clock.reschedule("backup")
    waiting = await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)
    assert [one.run_after for one in waiting.jobs] == [placed(fake_clock.now(), 7, "14:30")], (
        "a new time of day moves it too"
    )

    await preferences.apply(actors.admin, {WHEN: "press"})
    await clock.reschedule("backup")
    assert (await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)).total == 0

    await preferences.apply(actors.admin, {WHEN: "work"})
    await preferences.apply(actors.admin, {"backup.schedule": "off"})
    assert await preferences.get_app(WHEN) == "press"
    await clock.reschedule("backup")
    assert (await queue.list(job_type=BACKUP_RUN, state=JobState.QUEUED)).total == 0


async def test_the_handler_is_claimed_before_anything_can_queue_one(
    backup: BackupService, queue: JobQueue
) -> None:
    register_handlers(service=backup, queue=queue)
    assert BACKUP_RUN in registered_handlers()


async def test_the_registered_handler_really_takes_a_backup(
    backup: BackupService,
    queue: JobQueue,
    preferences: SettingsService,
    elsewhere: Path,
    actors: Actors,
) -> None:
    await turn_on(preferences, actors, elsewhere)
    register_handlers(service=backup, queue=queue)

    await registered_handlers()[BACKUP_RUN](Ran())  # type: ignore[arg-type]

    assert len(list(elsewhere.iterdir())) == 1
