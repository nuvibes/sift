# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task parked on models that are not here waits for them, never for its turn."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobState, Readiness, Switchboard
from sift.kernel.jobs.families import Family, ModelsOf
from sift.kernel.jobs.queue import PressedWork
from sift.kernel.jobs.queue_rows import LiveWork
from sift.kernel.jobs.task_state import TaskRecord
from sift.slices.media_jobs.activity_families import _families
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.presses import read_presses
from sift.slices.media_jobs.tests.test_api import app, client

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]

MISSING = "The recognition models haven't been downloaded yet."


@pytest.fixture(autouse=True)
def _registered(client: TestClient) -> TestClient:
    """The app's own types: one task makes a file's faces and its description."""
    return client


class _Queue:
    def __init__(self, line: LiveWork) -> None:
        self.line = line

    async def live_by_press(self, _types: list[str]) -> list[LiveWork]:
        return [self.line]

    async def live_tops(self, _types: list[str]) -> list[dict[str, object]]:
        return [{"roots": ["r-1"], "each": {"faces": 3, "meaning": 3}}]

    async def pressed_since(self, _types: list[str], _since: int) -> list[PressedWork]:
        one = self.line
        states = {JobState.BLOCKED: one.parked, JobState.QUEUED: one.count - one.parked}
        return [
            PressedWork(one.type, state, one.products, n, folders=one.folders)
            for state, n in states.items()
            if n
        ]


async def _rows(
    count: int, parked: int, *, undescribed: int = 0, **of: Any
) -> dict[str, TaskRecord]:
    """The rows of three files with `count` Identify tasks, `parked` of them: Smart Search is
    here and recognition is not, so no file has its faces and all but some are described."""

    async def lacking() -> Readiness:
        return Readiness(ready=False, problem=MISSING, lacks=ModelsOf.FACES)

    board = Switchboard()
    board.declare_ready(Family.IDENTIFY, lacking)
    queue = _Queue(
        LiveWork(
            "identify_file",
            of.pop("pressed", False),
            ("faces", "meaning"),
            count,
            10,
            parked=parked,
            **of,
        )
    )
    work = {
        "identify_file": KindOfWork(done=0, outstanding=count, failed=0),
        "face_scan": KindOfWork(done=0, outstanding=0, failed=0, waiting=3, total=3),
        "semantic_describe": KindOfWork(
            done=3 - undescribed, outstanding=0, failed=0, waiting=undescribed, total=3
        ),
    }
    presses, live = await read_presses(queue, {"face_scan", "semantic_describe"})  # type: ignore[arg-type]
    answer = await _families(work, None, board, None, queue, {}, presses=presses, live=live)  # type: ignore[arg-type]
    return {key: one.record for key, one in answer.items()}


@pytest.mark.parametrize("of", [{}, {"pressed": True}, {"folders": True}])
async def test_a_file_described_before_its_task_was_parked_is_done(of: dict[str, bool]) -> None:
    """The task describes the file and waits for its faces alone: Smart Search said Queued, and
    of three files somebody pressed it said none was done."""
    rows = await _rows(3, 3, **of)
    said = rows["semantic"]
    assert (said.state, said.done, said.total, said.left.total) == ("idle", 3, 3, 0)
    assert (said.waiting, said.parked, said.problem, said.lacks) == (0, 3, None, None)
    identify = rows["identify"]
    assert (identify.state, identify.parked) == ("cannot_run", 3)
    assert (identify.problem, identify.lacks) == (MISSING, "faces")


async def test_files_left_whose_every_task_is_parked_say_what_they_wait_for() -> None:
    said = (await _rows(3, 3, undescribed=2))["semantic"]
    assert (said.state, said.problem, said.lacks) == ("cannot_run", MISSING, "faces")
    assert (said.waiting, said.left.queued, said.ends) == (0, 2, None)


async def test_a_task_with_its_turn_to_come_is_queued_beside_parked_ones() -> None:
    said = (await _rows(3, 2, undescribed=1))["semantic"]
    assert (said.state, said.waiting, said.parked, said.lacks) == ("due", 1, 2, None)
    pressed = (await _rows(3, 2, undescribed=1, pressed=True))["semantic"]
    assert (pressed.state, pressed.total) == ("due", 1), "the press is what has its turn to come"
    folders = (await _rows(3, 2, undescribed=1, folders=True))["semantic"]
    assert folders.left.total == 1


async def test_a_pass_of_its_own_tasks_counts_the_parked_ones_apart() -> None:
    work = {"face_scan": KindOfWork(done=0, outstanding=5, failed=0, waiting=5, total=5)}
    states = {"face_scan": {"blocked": 3, "queued": 2}}
    row = (await _families(work, None, Switchboard(), states=states))["identify"].record
    assert (row.waiting, row.parked) == (2, 3)
