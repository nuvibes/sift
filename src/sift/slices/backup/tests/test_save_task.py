# SPDX-License-Identifier: AGPL-3.0-or-later
"""Save a backup as a task: the press answers immediately, the task writes the same archive the press
used to, counts its bytes, and stops with nothing half-made left behind."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
import zipfile
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.jobs import JobCanceled, JobQueue, JobState
from sift.slices.backup import packing as backup_packing
from sift.slices.backup import service as backup_service
from sift.slices.backup.jobs import BACKUP_RUN, ask_to_save, register_handlers, run_backup
from sift.slices.backup.naming import PARTIAL_SUFFIX
from sift.slices.backup.packing import (
    DATABASE_MEMBER,
    MANIFEST_MEMBER,
    Carried,
    Packing,
    PackingStopped,
    _pack,
    _packed,
)
from sift.slices.backup.service import BACKING_UP, BUSY, FOLDER_KEY, BackupService, Busy
from sift.slices.settings_hub import SettingsService
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS
from sift.testing.fixtures import Actors, FakeClock

pytestmark = pytest.mark.anyio


@pytest.fixture
async def queue(prepared_db: Database, fake_clock: FakeClock) -> JobQueue:
    return JobQueue(prepared_db, clock=fake_clock.now)


class Pressed:
    """A job context for a pressed run that records its progress and can be called off."""

    def __init__(self, by: str | None = None) -> None:
        self.job = SimpleNamespace(timing="now")
        self.pressed_by = by
        self.progress: list[float] = []
        self.notes: list[str] = []
        self.off = False

    async def report_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    async def set_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    async def set_note(self, note: str) -> None:
        self.notes.append(note)

    def called_off(self) -> bool:
        return self.off


def _old_pack(
    destination: Path, snapshot: Path, carried: Sequence[Carried], manifest: dict[str, Any]
) -> None:
    """The archive as the request wrote it before it was a task, kept to compare against."""
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MANIFEST_MEMBER, json.dumps(manifest, indent=1, sort_keys=True))
        archive.write(snapshot, DATABASE_MEMBER)
        for one in carried:
            for file in backup_packing._files_under(one.path):
                archive.write(file, one.name + "/" + file.relative_to(one.path).as_posix())


def _a_library(root: Path) -> tuple[Path, list[Carried]]:
    """A snapshot and two carried folders, with files over and under one copy chunk."""
    snapshot = root / "db.snapshot"
    snapshot.write_bytes(bytes(range(256)) * 300)
    faces = root / "faces"
    (faces / "deep").mkdir(parents=True)
    (faces / "one.jpg").write_bytes(b"F" * 20_000)
    (faces / "deep" / "two.jpg").write_bytes(bytes(reversed(range(256))) * 3)
    covers = root / "covers"
    covers.mkdir()
    (covers / "c.png").write_bytes(b"cover")
    carried = [
        Carried("faces/references", "Confirmed faces", faces, True),
        Carried("covers", "Uploaded covers", covers, True),
    ]
    return snapshot, carried


MANIFEST = {"format": 2, "app_version": "1.0.0", "created_at": 1, "carried": ["covers"]}


async def test_the_archive_is_byte_for_byte_what_the_request_made(tmp_path: Path) -> None:
    snapshot, carried = _a_library(tmp_path)
    _old_pack(tmp_path / "old.zip", snapshot, carried, MANIFEST)

    packing = Packing()
    _pack(tmp_path / "new.zip", snapshot, carried, MANIFEST, packing)

    assert (tmp_path / "new.zip").read_bytes() == (tmp_path / "old.zip").read_bytes()
    # Counted from the sizes it listed before writing, and every byte of them written.
    sizes = [snapshot.stat().st_size, 20_000, 768, 5]
    assert packing.total == sum(sizes)
    assert packing.done == packing.total
    assert packing.fraction() == 1.0


async def test_a_stop_mid_archive_leaves_no_archive_and_no_partial(tmp_path: Path) -> None:
    snapshot, carried = _a_library(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    asked: list[int] = []

    def stopped() -> bool:
        asked.append(1)
        return len(asked) > 3

    with pytest.raises(PackingStopped):
        _pack(out / "b.zip", snapshot, carried, MANIFEST, Packing(stopped))

    assert list(out.iterdir()) == []
    assert not (out / ("b.zip" + PARTIAL_SUFFIX)).exists()


async def test_progress_is_told_as_the_share_of_bytes_packed() -> None:
    packing = Packing()
    packing.total = 100
    told: list[float] = []
    step = asyncio.Event()

    async def writing() -> None:
        for done in (25, 50, 100):
            packing.done = done
            step.clear()
            # Bounded, so a report that never comes fails the test rather than hanging it.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(step.wait(), timeout=EVENTUALLY_SECONDS)

    async def report(fraction: float) -> None:
        told.append(fraction)
        step.set()

    original = backup_packing.REPORT_EVERY
    backup_packing.REPORT_EVERY = 0.01
    try:
        await _packed(writing(), packing, report)
    finally:
        backup_packing.REPORT_EVERY = original
    assert told[:2] == [0.25, 0.5]
    # A whole archive is said by the job once it is renamed into place, never by the count.
    assert max(told) == 0.99

    # With nobody to tell, the archive is still waited for to its end.
    finished: list[bool] = []

    async def unheard() -> None:
        await asyncio.sleep(0.05)
        finished.append(True)

    backup_packing.REPORT_EVERY = 0.01
    try:
        await _packed(unheard(), packing, None)
    finally:
        backup_packing.REPORT_EVERY = original
    assert finished == [True]


async def test_the_press_answers_while_the_archive_writer_is_held(
    backup: BackupService,
    queue: JobQueue,
    preferences: SettingsService,
    actors: Actors,
    elsewhere: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The press queues and answers; the archive is written by the task, and a second press while
    it writes is told a backup is being saved, immediately."""
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    register_handlers(service=backup, queue=queue)
    held = threading.Event()
    entered = threading.Event()
    real = backup_packing._pack

    def held_pack(*args: Any) -> None:
        entered.set()
        held.wait(timeout=HELD_SECONDS)
        real(*args)

    monkeypatch.setattr(backup_service, "_pack", held_pack)

    job_id = await asyncio.wait_for(
        ask_to_save(backup, queue, actors.admin), timeout=EVENTUALLY_SECONDS
    )
    assert not entered.is_set(), "the press wrote nothing itself"
    job = await queue.get(job_id)
    assert job is not None
    assert (job.type, job.timing, job.state) == (BACKUP_RUN, "now", JobState.QUEUED)

    run = asyncio.ensure_future(run_backup(Pressed(actors.admin.id), service=backup, queue=queue))  # type: ignore[arg-type]
    try:
        await asyncio.to_thread(entered.wait, EVENTUALLY_SECONDS)
        with pytest.raises(Busy) as refused:
            await asyncio.wait_for(
                ask_to_save(backup, queue, actors.admin), timeout=EVENTUALLY_SECONDS
            )
        assert str(refused.value) == BUSY[BACKING_UP]
    finally:
        held.set()
        await run
    assert len(list(elsewhere.glob("*-saved.zip"))) == 1


async def test_two_presses_at_once_make_one_task(
    backup: BackupService, queue: JobQueue, actors: Actors
) -> None:
    register_handlers(service=backup, queue=queue)

    answers = await asyncio.gather(
        ask_to_save(backup, queue, actors.admin),
        ask_to_save(backup, queue, actors.admin),
        return_exceptions=True,
    )

    assert sorted(type(one).__name__ for one in answers) == ["Busy", "str"]
    assert (await queue.list(job_type=BACKUP_RUN)).total == 1


async def test_a_schedule_waiting_for_its_moment_does_not_refuse_a_press(
    backup: BackupService, queue: JobQueue, actors: Actors, fake_clock: FakeClock
) -> None:
    register_handlers(service=backup, queue=queue)
    await queue.enqueue(BACKUP_RUN, {}, run_after=int(fake_clock.now()) + 3600)

    assert await ask_to_save(backup, queue, actors.admin)


async def test_a_task_called_off_mid_archive_is_canceled_and_leaves_nothing(
    backup: BackupService,
    queue: JobQueue,
    preferences: SettingsService,
    actors: Actors,
    elsewhere: Path,
) -> None:
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    pressed = Pressed(actors.admin.id)
    pressed.off = True

    with pytest.raises(JobCanceled):
        await run_backup(pressed, service=backup, queue=queue)  # type: ignore[arg-type]

    assert list(elsewhere.iterdir()) == []
    assert backup.working is None


async def test_sift_closing_mid_archive_stops_the_writer_and_leaves_nothing(
    backup: BackupService,
    preferences: SettingsService,
    actors: Actors,
    elsewhere: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The task cancelled while the archive is being written: the writer is told to stop, waited
    for, and its partial file and the snapshot go before the cancel goes on."""
    await preferences.apply(actors.admin, {FOLDER_KEY: str(elsewhere)})
    entered = threading.Event()
    real_step = Packing.step

    def slow_step(self: Packing, written: int) -> None:
        entered.set()
        threading.Event().wait(0.01)
        real_step(self, written)

    monkeypatch.setattr(Packing, "step", slow_step)
    run = asyncio.ensure_future(backup.run_scheduled(pressed=True))
    await asyncio.to_thread(entered.wait, EVENTUALLY_SECONDS)
    run.cancel()

    with pytest.raises(asyncio.CancelledError):
        await run
    assert list(elsewhere.iterdir()) == []
