# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extra copies task: off is nothing at all, and a run after a scan judges only new copies."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import (
    STOP_TO_CANCEL,
    STOP_TO_HAND_BACK,
    STOP_TO_PAUSE,
    JobCanceled,
    JobContext,
    JobPaused,
    JobQueue,
    SystemCapabilities,
)
from sift.kernel.jobs.registry import registered_handlers
from sift.kernel.jobs.workspaces import Workspaces
from sift.slices.dedup.copies_pass import Armed, ExtraCopies, Mode, Progress, Tally
from sift.slices.dedup.copies_task import (
    EXTRA_COPIES,
    KEY,
    extra_copies,
    note_of,
    register,
    start,
)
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
    job_queue: JobQueue, spy: Spy, setting: str, viewer: Viewer, work: Path, *, pressed: bool
) -> tuple[JobContext, Any]:
    register(
        copies=cast("ExtraCopies", spy),
        viewers=Viewers(viewer),
        settings=cast("Any", Setting(setting)),
    )
    await job_queue.enqueue(EXTRA_COPIES, {}, requested_by=viewer.id if pressed else None)
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    capabilities = SystemCapabilities(
        content=cast("Any", None), library=cast("Any", None), workspaces=Workspaces(work)
    )
    return JobContext(
        job=claimed, worker_id="worker-one", queue=job_queue, capabilities=capabilities
    ), claimed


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
    job_queue: JobQueue, admin: Viewer, temp_db: Database, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Spy(held=None)
    context, claimed = await _claimed(job_queue, spy, "off", admin, tmp_path, pressed=True)
    await _run(context, spy, "off", admin)
    assert spy.calls == []
    noted = await temp_db.fetch_one("SELECT note FROM jobs WHERE id = ?", (claimed.id,))
    assert noted is not None and "turned off" in noted["note"]


async def test_a_setting_moved_outside_the_panel_reads_as_off(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "disk", admin, tmp_path, pressed=True)
    await _run(context, spy, "disk", admin)
    assert spy.calls == []


async def test_nothing_runs_once_whoever_turned_it_on_is_not_an_admin(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=True)
    await _run(context, spy, "sift", None)
    assert spy.calls == []


async def test_the_pressed_pass_judges_every_file(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Spy(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=True)
    await _run(context, spy, "sift", admin)
    assert spy.runs == [None]
    assert "move_since:500" not in spy.calls


async def test_the_run_after_a_scan_judges_only_copies_since_and_moves_the_mark(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Spy(held=Armed(mode="disk", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "disk", admin, tmp_path, pressed=False)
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


@pytest.mark.parametrize(
    ("mode", "title"),
    [("sift", "Remove extra copies from Sift"), ("disk", "Delete extra copies from disk")],
)
async def test_the_pass_a_press_starts_is_titled_in_the_words_of_its_mode(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, mode: Mode, title: str
) -> None:
    register(
        copies=cast("ExtraCopies", Spy(held=None)),
        viewers=Viewers(admin),
        settings=cast("Any", Setting("off")),
    )
    job = await job_queue.get(await start(job_queue, mode, actor=admin))
    assert job is not None
    assert (job.type, job.requested_by) == (EXTRA_COPIES, admin.id)
    assert job.payload == {"mode": mode, "title": title}


_LEFT = {"l1": ("f1", "changed"), "l2": ("f2", "linked")}


@pytest.mark.parametrize(
    ("tally", "mode", "finished", "said"),
    [
        (Tally(), "sift", True, "Sift didn't find any extra copies to remove."),
        (Tally(removed=1), "sift", True, "Removed 1 extra copy from Sift."),
        (Tally(removed=1200), "disk", True, "Deleted 1,200 extra copies from disk."),
        (
            Tally(removed=2, left=dict(list(_LEFT.items())[:1])),
            "sift",
            True,
            "Removed 2 extra copies from Sift. 1 copy stayed.",
        ),
        (
            Tally(left=_LEFT),
            "disk",
            False,
            (
                "Sift didn't find any extra copies to remove. 2 copies stayed. Stopped "
                "before Sift checked every file."
            ),
        ),
    ],
)
def test_a_run_says_what_it_did_and_whether_it_reached_the_end(
    tally: Tally, mode: Mode, finished: bool, said: str
) -> None:
    assert note_of(tally, mode, finished=finished) == said


@dataclass
class Paged(Spy):
    """One copy removed and one page judged, then on only if the task says so."""

    async def run(
        self, *, since: int | None, tally: Tally, progress: Progress | None = None, **_: Any
    ) -> bool:
        self.runs.append(since)
        tally.removed += 1
        tally.after = "f1"
        assert progress is not None
        return await progress(1)


@pytest.mark.parametrize(
    ("why", "raises"), [(STOP_TO_HAND_BACK, JobCanceled), (STOP_TO_PAUSE, JobPaused)]
)
async def test_a_pass_stopped_part_way_carries_what_it_did_and_reports_nothing_yet(
    why: str,
    raises: type[Exception],
    job_queue: JobQueue,
    admin: Viewer,
    clean_handlers: None,
    tmp_path: Path,
) -> None:
    spy = Paged(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, claimed = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=True)
    context.told_to_stop(why)

    with pytest.raises(raises):
        await _run(context, spy, "sift", admin)

    assert "finish" not in spy.calls
    kept = await job_queue.get(claimed.id)
    assert kept is not None and kept.payload == claimed.payload
    carried = Tally.from_carried(json.loads((context.workspace / "tally.json").read_text()))
    assert (carried.removed, carried.after) == (1, "f1")


@pytest.mark.parametrize("kept", ["{cut sho", "[]"])
async def test_a_pass_whose_kept_tally_cannot_be_read_starts_afresh(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path, kept: str
) -> None:
    spy = Paged(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, _ = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=True)
    (context.workspace / "tally.json").write_text(kept)

    await _run(context, spy, "sift", admin)

    assert context.noted == "Removed 1 extra copy from Sift."


async def test_a_cancelled_run_after_a_scan_reports_what_it_did_and_keeps_the_mark(
    job_queue: JobQueue, admin: Viewer, temp_db: Database, clean_handlers: None, tmp_path: Path
) -> None:
    """The copies it had not reached are still new to the next run."""
    spy = Paged(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, claimed = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=False)
    context.told_to_stop(STOP_TO_CANCEL)
    await _run(context, spy, "sift", admin)

    assert spy.calls == ["finish"]
    noted = await temp_db.fetch_one("SELECT note FROM jobs WHERE id = ?", (claimed.id,))
    assert noted is not None
    assert noted["note"] == (
        "Removed 1 extra copy from Sift. Stopped before Sift checked every file."
    )


async def test_the_claimed_task_runs_the_pass_it_was_registered_with(
    job_queue: JobQueue, admin: Viewer, clean_handlers: None, tmp_path: Path
) -> None:
    spy = Paged(held=Armed(mode="sift", by_user=admin.id, since=100))
    context, claimed = await _claimed(job_queue, spy, "sift", admin, tmp_path, pressed=True)

    await registered_handlers()[EXTRA_COPIES](context)

    assert (spy.runs, spy.calls) == ([None], ["files_stored_twice", "finish"])
    done = await job_queue.get(claimed.id)
    assert done is not None and done.progress == 1.0
