# SPDX-License-Identifier: AGPL-3.0-or-later
"""Activity says why work waits while the disk Sift works on is nearly full."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from sift.kernel.jobs import WorkKind, WorkSummary, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.room import ROOM_FLOOR_BYTES
from sift.kernel.jobs.switchboard import Switchboard
from sift.kernel.jobs.task_state import HeldBy, HeldWork
from sift.kernel.sizes import size_said
from sift.slices.media_jobs.activity_chores import _housekeeping
from sift.slices.media_jobs.activity_families import NO_ROOM, _families
from sift.slices.media_jobs.activity_wire import KindOfWork
from sift.slices.media_jobs.pooled import FIRST_FILES
from sift.slices.media_jobs.presses import Presses

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("clean_handlers")]


def _board(room: bool) -> Switchboard:
    async def ask() -> bool:
        return room

    made = Switchboard()
    made.declare_room(ask)
    return made


class _Queue:
    switchboard = Switchboard()

    async def live_products(self, job_types: list[str]) -> list[object]:
        return []

    async def held_by_type(self, types: frozenset[str]) -> dict[str, int]:
        return {}

    async def last_finished_runs(self, types: list[str]) -> dict[str, object]:
        return {}


async def test_a_pass_with_work_waiting_says_the_disk_is_full_and_one_running_does_not() -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler("drawing", nothing, name="Drawing", family=Family.GENERATE)
    work = {"drawing": KindOfWork(done=0, outstanding=3, failed=0, left_units=3.0)}

    full = await _families(work, None, _board(False), None, _Queue())  # type: ignore[arg-type]
    assert full["generate"].reason == NO_ROOM
    assert NO_ROOM == "Blocked. The disk Sift uses has less than 5.0 GB of free space."
    running = {"drawing": {"running": 1}}
    pressed = await _families(work, None, _board(False), None, _Queue(), running)  # type: ignore[arg-type]
    assert pressed["generate"].reason is None, "a press running on a full disk is under way"
    room = await _families(work, None, _board(True), None, _Queue())  # type: ignore[arg-type]
    assert room["generate"].reason is None


async def test_a_chore_with_work_waiting_says_the_disk_is_full() -> None:
    summary = WorkSummary(
        states={"dedup_scan": {"queued": 1}}, run={"dedup_scan": WorkKind(outstanding=1)}, since=0
    )

    def reason_of(chores: Sequence[object]) -> object:
        return next(one for one in chores if one.job_type == "dedup_scan").record.held  # type: ignore[attr-defined]

    full = await _housekeeping(_Queue(), summary, None, None, room=False)  # type: ignore[arg-type]
    assert reason_of(full) == HeldWork(by=HeldBy.NO_ROOM, room=size_said(ROOM_FLOOR_BYTES))
    room = await _housekeeping(_Queue(), summary, None, None, room=True)  # type: ignore[arg-type]
    assert reason_of(room) is None


async def test_a_press_a_full_disk_holds_says_so_and_no_time_is_being_worked_out() -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler("drawing", nothing, name="Drawing", family=Family.GENERATE)
    work = {"drawing": KindOfWork(done=0, outstanding=3, failed=0, left_units=3.0)}

    queue: Any = _Queue()

    async def pressed(room: bool) -> tuple[str | None, str | None]:
        presses = {Family.GENERATE: Presses(live=3)}
        rows = await _families(work, None, _board(room), None, queue, presses=presses)
        return rows["generate"].reason, rows["generate"].time_unknown

    assert await pressed(room=False) == (NO_ROOM, None)
    assert await pressed(room=True) == (None, FIRST_FILES)
