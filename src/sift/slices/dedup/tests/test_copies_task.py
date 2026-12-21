# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extra copies task: off is nothing at all, and a run after a scan judges only new copies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.dedup.copies_pass import Armed, ExtraCopies, Tally
from sift.slices.dedup.copies_task import EXTRA_COPIES, KEY, extra_copies, register
from sift.testing.fixtures import create_user
from sift.wiring.imports import _extra_copies_on

pytestmark = pytest.mark.unit


@dataclass
class Spy:
    """Removing extra copies, answering `armed` as told and noting every other call."""

    held: Armed | None
    calls: list[str] = field(default_factory=list)
    runs: list[int | None] = field(default_factory=list)

    async def armed(self) -> Armed | None:
        return self.held

    def now(self) -> int:
        return 500

    async def files_stored_twice(self) -> int:
        self.calls.append("files_stored_twice")
        return 1

    async def run(self, *, since: int | None, tally: Tally, **_: Any) -> bool:
        self.calls.append("run")
        self.runs.append(since)
        return True

    async def finish(self, tally: Tally, **_: Any) -> None:
        self.calls.append("finish")

    async def move_since(self, since: int) -> None:
        self.calls.append(f"move_since:{since}")


@dataclass
class Setting:
    value: str

    async def get_app(self, key: str) -> Any:
        assert key == KEY
        return self.value


@dataclass
class Viewers:
    viewer: Viewer | None

    async def load_viewer(self, user_id: str, *, show_hidden: bool = False) -> Viewer | None:
        return self.viewer


async def _claimed(
    job_queue: JobQueue, spy: Spy, setting: str, viewer: Viewer, *, pressed: bool
) -> tuple[JobContext, Any]:
    register(
        copies=cast("ExtraCopies", spy),
        viewers=Viewers(viewer),
        settings=cast("Any", Setting(setting)),
    )
    await job_queue.enqueue(EXTRA_COPIES, {}, requested_by=viewer.id if pressed else None)
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    return JobContext(job=claimed, worker_id="worker-one", queue=job_queue), claimed


async def _run(context: JobContext, spy: Spy, setting: str, viewer: Viewer | None) -> None:
    await extra_copies(
        context,
        copies=cast("ExtraCopies", spy),
        viewers=Viewers(viewer),
        settings=cast("Any", Setting(setting)),
    )


@pytest.fixture
async def admin(temp_db: Database) -> Viewer:
    await temp_db.initialize_schema()
    return await create_user(temp_db, Role.ADMIN)


async def test_off_reads_and_removes_nothing(
    job_queue: JobQueue, admin: Viewer, temp_db: Database, clean_handlers: None
) -> None:
    spy = Spy(held=None)
    context, claimed = await _claimed(job_queue, spy, "off", admin, pressed=True)
    await _run(context, spy, "off", admin)
    assert spy.calls == []
    noted = await temp_db.fetch_one("SELECT note FROM jobs WHERE id = ?", (claimed.id,))
    assert noted is not None and "turned off" in noted["note"]


async def test_a_setting_moved_outside_the_panel_reads_as_off(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "disk", admin, pressed=True)
    await _run(context, spy, "disk", admin)
    assert spy.calls == []


async def test_nothing_runs_once_whoever_turned_it_on_is_not_an_admin(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "sift", admin, pressed=True)
    await _run(context, spy, "sift", None)
    assert spy.calls == []


async def test_the_pressed_pass_judges_every_file(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "sift", admin, pressed=True)
    await _run(context, spy, "sift", admin)
    assert spy.runs == [None]
    assert "move_since:500" not in spy.calls


async def test_the_run_after_a_scan_judges_only_copies_since_and_moves_the_mark(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None
) -> None:
    spy = Spy(held=Armed(mode="disk", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "disk", admin, pressed=False)
    await _run(context, spy, "disk", admin)
    assert spy.runs == [100]
    assert spy.calls[-1] == "move_since:500"


class Hub:
    def __init__(self, value: object) -> None:
        self.value = value

    async def get_app(self, key: str) -> object:
        return self.value


@pytest.mark.parametrize(
    ("stored", "on"), [("off", False), ("sift", True), ("disk", True), (None, False)]
)
async def test_the_switch_refuses_a_run_after_a_scan_unless_it_is_on(
    stored: object, on: bool
) -> None:
    assert await _extra_copies_on(cast("Any", Hub(stored))) is on


async def test_a_library_from_before_gains_the_extra_copies_tables(temp_db: Database) -> None:
    from sift.slices.dedup import schema

    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE dedup_extra_copies")
        await connection.execute("DROP TABLE dedup_extra_copies_left")
        await schema.initialize(connection, on_disk=8)
    rows = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE name LIKE 'dedup_extra_copies%' ORDER BY name"
    )
    assert [row["name"] for row in rows] == ["dedup_extra_copies", "dedup_extra_copies_left"]
