# SPDX-License-Identifier: AGPL-3.0-or-later
"""New background work waits while the disk Sift works on is nearly full; a press still runs."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from structlog.testing import capture_logs

from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.kernel.jobs.room import READ_EVERY_SECONDS, ROOM_FLOOR_BYTES, RoomOnDisk

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("clean_handlers")]

WORKER = "worker-one"


class Disk:
    """A disk the test fills and empties, counting every read of it."""

    def __init__(self) -> None:
        self.free = ROOM_FLOOR_BYTES - 1
        self.reads = 0
        self.now = 1000.0

    def free_bytes(self, _folder: Path) -> int:
        self.reads += 1
        return self.free

    def clock(self) -> float:
        return self.now


async def _noop(context: JobContext) -> None:
    return None


@pytest.fixture
async def queue_and_disk(temp_db: Database, tmp_path: Path) -> tuple[JobQueue, Disk]:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    disk = Disk()
    room = RoomOnDisk((tmp_path,), free_bytes=disk.free_bytes, clock=disk.clock)
    queue.switchboard.declare_room(room.has_room)
    register_handler("background_work", _noop, name="Test job")
    return queue, disk


async def _claim(queue: JobQueue) -> str | None:
    queue.forget_quiet_hours()
    job = await queue.claim(WORKER)
    return None if job is None else job.type


async def test_below_the_floor_only_a_press_is_claimed_and_room_again_resumes_without_a_restart(
    queue_and_disk: tuple[JobQueue, Disk],
) -> None:
    queue, disk = queue_and_disk
    await queue.enqueue("background_work", {"n": 1})
    await queue.enqueue("background_work", {"n": 2})

    assert await _claim(queue) is None, "nothing nobody pressed starts on a full disk"
    pressed = await queue.enqueue("background_work", {"n": 3}, requested_by="someone")
    claimed = await queue.claim(WORKER)
    assert claimed is not None and claimed.id == pressed, "a press still runs"
    assert await _claim(queue) is None

    disk.free = ROOM_FLOOR_BYTES
    assert await _claim(queue) is None, "the last reading stands until the next read is due"
    disk.now += READ_EVERY_SECONDS
    assert await _claim(queue) == "background_work", "space freed: work starts again"


async def test_the_disk_is_read_at_most_once_in_its_interval_however_often_work_is_claimed(
    queue_and_disk: tuple[JobQueue, Disk],
) -> None:
    queue, disk = queue_and_disk
    await queue.enqueue("background_work", {})
    for _ in range(200):
        await _claim(queue)
    assert disk.reads == 1
    disk.now += READ_EVERY_SECONDS - 1
    await _claim(queue)
    assert disk.reads == 1
    disk.now += 1
    await _claim(queue)
    assert disk.reads == 2


async def test_the_floor_is_read_from_the_fullest_disk_the_working_folders_are_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, cache = tmp_path / "data", tmp_path / "cache"
    data.mkdir()
    cache.mkdir()
    free = {data: ROOM_FLOOR_BYTES, cache: ROOM_FLOOR_BYTES}
    monkeypatch.setattr("shutil.disk_usage", lambda folder: SimpleNamespace(free=free[folder]))
    folders = (data, cache / "not made yet")
    assert await RoomOnDisk(folders).has_room()
    free[cache] -= 1
    assert not await RoomOnDisk(folders).has_room()


async def test_a_disk_that_cannot_be_read_holds_nothing_back(tmp_path: Path) -> None:
    def unreadable(_folder: Path) -> int:
        raise OSError("gone")

    assert await RoomOnDisk((tmp_path,), free_bytes=unreadable).has_room()
    # A folder not made yet is read on the disk it will be made on.
    assert isinstance(await RoomOnDisk((tmp_path / "not" / "made",)).has_room(), bool)


async def test_a_check_for_room_that_fails_holds_nothing_back(
    queue_and_disk: tuple[JobQueue, Disk],
) -> None:
    queue, _disk = queue_and_disk

    async def broken() -> bool:
        raise RuntimeError("no thread to ask on")

    await queue.enqueue("background_work", {})
    assert await _claim(queue) is None, "the disk is full"
    queue.switchboard.declare_room(broken)
    with capture_logs() as logs:
        assert await _claim(queue) == "background_work"
    assert [(one["event"], one["error"]) for one in logs if one["log_level"] == "warning"] == [
        ("switchboard.room_unreadable", "no thread to ask on")
    ]
