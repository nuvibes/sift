# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read is given up when nothing has moved for a while, never because a total has passed: the
first answer has its own allowance, a read moving however slowly completes, one given up keeps its
place and its storage refuses new reads until it returns, and a tool killed while it reads and not
gone does the same."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from sift.kernel import heif, lanes, storage_memory, webp
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.content.mounts import Storage
from sift.testing.eventually import EVENTUALLY_SECONDS

NAS = Storage(key="\\\\nas\\photos\\", remote=True)
DISK = Storage(key="C:\\", remote=False)
HUNG = Path("/nas/day/one.png")

#: Short allowances, so a give-up costs a test a fraction of a second.
FIRST = 0.4
GAP = 0.2


@pytest.fixture(autouse=True)
def _known(monkeypatch: pytest.MonkeyPatch) -> Iterator[lanes.StorageLanes]:
    async def learn(folder: str) -> None:
        return None

    monkeypatch.setattr(lanes, "storage_for", lambda path: NAS if "nas" in path.parts else DISK)
    monkeypatch.setattr(storage_memory, "learn", learn)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", FIRST)
    monkeypatch.setattr(lanes, "NO_PROGRESS_SECONDS", GAP)
    monkeypatch.setattr(lanes, "KILLED_GONE_SECONDS", GAP)
    installed = lanes.StorageLanes(network_reads_at_once=2)
    lanes.install(installed)
    yield installed
    lanes.install(None)


async def _until(done: object) -> None:
    """Wait for `done()` to be true, for at most `EVENTUALLY_SECONDS`."""
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while not done():  # type: ignore[operator]
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)


async def test_a_read_that_stops_moving_is_given_up_once_nothing_moved_for_the_gap() -> None:
    released = threading.Event()
    last_move: list[float] = []

    def stalls(moved: lanes.Moved) -> None:
        for _ in range(3):
            moved()
            last_move.append(time.monotonic())
        released.wait(EVENTUALLY_SECONDS)

    try:
        with pytest.raises(lanes.StoppedAnswering) as stopped:
            await lanes.read_moving(HUNG, stalls)
        assert time.monotonic() - last_move[-1] >= GAP, "given up before the gap had passed"
        assert stopped.value.storage == NAS.key
        assert str(stopped.value) == lanes.STOPPED_ANSWERING
    finally:
        released.set()


async def test_the_first_answer_has_its_own_longer_allowance() -> None:
    released = threading.Event()
    began = time.monotonic()
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read(HUNG, lambda: released.wait(EVENTUALLY_SECONDS))
        assert time.monotonic() - began >= FIRST, "a read that never answered was held to the gap"
    finally:
        released.set()


class _PlayedTime:
    """`time`, its monotonic clock moved only by the read; `looks` counts the waiting side's."""

    def __init__(self) -> None:
        self.now = 0.0
        self.looks = 0
        self._waiting = threading.get_ident()

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)

    def monotonic(self) -> float:
        if threading.get_ident() == self._waiting:
            self.looks += 1
        return self.now


async def test_a_slow_read_that_keeps_moving_completes_past_both_allowances(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _PlayedTime()
    monkeypatch.setattr(lanes, "time", clock)

    def trickles(moved: lanes.Moved) -> str:
        # Past both allowances by its own clock, and until the waiting side has looked past them.
        looked = clock.looks
        while clock.now < 3 * (FIRST + GAP) or clock.looks < looked + 4:
            clock.now += GAP / 4
            moved()
            time.sleep(0.001)
        return "read"

    assert await lanes.read_moving(HUNG, trickles) == "read"
    assert not lanes.stuck()


async def test_a_read_given_up_holds_its_place_and_its_storage_until_it_returns(
    _known: lanes.StorageLanes,
) -> None:
    released = threading.Event()
    asked: list[str] = []
    rooms: list[str] = []
    stop_hearing = lanes.on_room(rooms.append)
    lane = _known.lane_for(HUNG)
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read_moving(HUNG, lambda moved: released.wait(EVENTUALLY_SECONDS))
        assert lane.active == 1, "the thread still out keeps its place"
        assert NAS.key in lanes.full_storages(), "work that gave way on it is passed over"

        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read(Path("/nas/day/two.png"), lambda: asked.append("nas"))
        with pytest.raises(lanes.StoppedAnswering):
            async with lanes.reading(Path("/nas/day/three.png")):
                asked.append("tool")
        assert asked == [], "refused before anything was asked of the storage"

        assert await lanes.read(Path("/disk/day/one.png"), lambda: "read") == "read"
    finally:
        released.set()
    await _until(lambda: lane.active == 0)
    assert not lanes.stuck()
    assert NAS.key in rooms, "the work held for it is told it answers again"
    stop_hearing()
    assert await lanes.read(Path("/nas/day/two.png"), lambda: "read") == "read"


async def test_a_read_cancelled_while_out_keeps_its_place_but_marks_nothing(
    _known: lanes.StorageLanes,
) -> None:
    released = threading.Event()
    started = threading.Event()

    def blocks(moved: lanes.Moved) -> None:
        started.set()
        released.wait(EVENTUALLY_SECONDS)

    reading = asyncio.create_task(lanes.read_moving(HUNG, blocks))
    await _until(started.is_set)
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    lane = _known.lane_for(HUNG)
    assert lane.active == 1
    assert not lanes.stuck()
    released.set()
    await _until(lambda: lane.active == 0)


async def test_a_read_inside_a_place_already_held_takes_no_second(
    _known: lanes.StorageLanes,
) -> None:
    lane = _known.lane_for(HUNG)
    async with lanes.reading(HUNG):
        assert await lanes.read(HUNG, lambda: lane.active) == 1


async def test_a_tool_killed_and_still_there_holds_what_it_read_until_it_is_gone(
    _known: lanes.StorageLanes,
) -> None:
    gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    lane = _known.lane_for(HUNG)
    with pytest.raises(lanes.StoppedAnswering) as stopped:
        async with lanes.reading(HUNG):
            await lanes.outlasting(gone)
            raise tools.TookTooLong("the tool took too long and was stopped")
    assert isinstance(stopped.value.__cause__, tools.TookTooLong)
    assert lane.active == 1
    assert NAS.key in lanes.stuck()
    gone.set_result(None)
    await _until(lambda: lane.active == 0)
    assert not lanes.stuck()


async def test_a_tool_gone_at_its_kill_leaves_nothing_held(
    _known: lanes.StorageLanes, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    gone.set_result(None)
    with pytest.raises(tools.TookTooLong):
        async with lanes.reading(HUNG):
            await lanes.outlasting(gone)
            raise tools.TookTooLong("the tool took too long and was stopped")
    assert _known.lane_for(HUNG).active == 0
    assert not lanes.stuck()


@pytest.mark.integration
async def test_a_real_tool_past_its_limit_is_killed_and_its_storage_held_until_it_is_reaped(
    _known: lanes.StorageLanes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Python child sleeping stands in for a tool blocked in a read; with no time allowed for it
    to be gone, the storage is held from its kill until it is reaped."""
    monkeypatch.setattr(lanes, "KILLED_GONE_SECONDS", 0.0)
    let_it_be_reaped = asyncio.Event()
    reaped = tools._reaped

    async def later(process: Any) -> None:
        await let_it_be_reaped.wait()
        await reaped(process)

    monkeypatch.setattr(tools, "_reaped", later)
    marks: list[dict[str, int]] = []
    lane = _known.lane_for(HUNG)
    with pytest.raises(lanes.StoppedAnswering):
        async with lanes.reading(HUNG):
            try:
                await tools.run(
                    [sys.executable, "-c", "import time; time.sleep(30)"], time_limit=0.3
                )
            finally:
                marks.append(lanes.stuck())
    assert marks == [{NAS.key: 1}]
    assert lane.active == 1
    let_it_be_reaped.set()
    await _until(lambda: not lanes.stuck() and lane.active == 0)


async def test_a_read_given_up_names_what_it_was_reading_when_it_stopped() -> None:
    released = threading.Event()
    folder = Path("/nas/day")

    def walks(moved: lanes.Moved) -> None:
        moved(folder)
        released.wait(EVENTUALLY_SECONDS)

    try:
        with pytest.raises(lanes.StoppedAnswering) as stopped:
            await lanes.read_moving(Path("/nas/walk"), walks, gap=FIRST)
        assert stopped.value.path == folder
    finally:
        released.set()
    await _until(lambda: not lanes.stuck())


async def test_two_reads_out_hold_their_storage_until_the_last_returns(
    _known: lanes.StorageLanes,
) -> None:
    first, second = threading.Event(), threading.Event()
    both = [
        asyncio.create_task(lanes.read(HUNG, lambda: first.wait(EVENTUALLY_SECONDS))),
        asyncio.create_task(lanes.read(HUNG, lambda: second.wait(EVENTUALLY_SECONDS))),
    ]
    try:
        given_up = await asyncio.gather(*both, return_exceptions=True)
        assert all(isinstance(one, lanes.StoppedAnswering) for one in given_up)
        assert lanes.stuck() == {NAS.key: 2}
        first.set()
        await _until(lambda: lanes.stuck() == {NAS.key: 1})
    finally:
        first.set()
        second.set()
    await _until(lambda: not lanes.stuck())


async def test_an_uncapped_storage_given_up_is_refused_without_a_place_to_hold() -> None:
    released = threading.Event()
    local = Path("/disk/day/one.png")
    rooms: list[str] = []
    stop_hearing = lanes.on_room(rooms.append)
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.read(local, lambda: released.wait(EVENTUALLY_SECONDS))
        assert lanes.stuck() == {DISK.key: 1}
    finally:
        released.set()
    await _until(lambda: not lanes.stuck())
    # No lane to give a place back to: only the clearing tells the work held for it.
    await _until(lambda: set(rooms) == {DISK.key})
    stop_hearing()


async def test_a_stream_s_read_outside_the_lane_is_given_up_and_holds_its_storage() -> None:
    released = threading.Event()

    async def blocks() -> None:
        await asyncio.to_thread(released.wait, EVENTUALLY_SECONDS)

    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.answer(HUNG, blocks)
        assert lanes.stuck() == {NAS.key: 1}
        assert await lanes.answer(Path("/disk/clip.mp4"), lambda: asyncio.sleep(0, "read")) == (
            "read"
        )
    finally:
        released.set()
    await _until(lambda: not lanes.stuck())


async def test_a_tool_killed_outside_every_read_holds_nothing() -> None:
    gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    await lanes.outlasting(gone)
    assert not lanes.stuck()
    gone.set_result(None)


async def test_a_wait_for_a_killed_tool_cancelled_keeps_its_place_and_marks_nothing(
    _known: lanes.StorageLanes,
) -> None:
    gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    lane = _known.lane_for(HUNG)
    entered = asyncio.Event()

    async def waits() -> None:
        async with lanes.reading(HUNG):
            entered.set()
            await lanes.outlasting(gone)

    task = asyncio.create_task(waits())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert lane.active == 1
    assert not lanes.stuck()
    gone.set_result(None)
    await _until(lambda: lane.active == 0)


async def test_a_wait_for_a_killed_tool_outside_every_read_cancelled_holds_nothing() -> None:
    gone: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(lanes.outlasting(gone))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not lanes.stuck()
    gone.set_result(None)


@pytest.mark.parametrize("tool", [heif, webp], ids=["heif", "webp"])
async def test_a_readable_copy_reads_its_original_from_a_place(
    tool: ModuleType, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    held: list[bool] = []

    async def reads(*_args: object, **_kwargs: object) -> object:
        held.append(lanes.holding(HUNG))
        if len(held) == len(readers):
            raise tools.TookTooLong("enough")
        return None

    class Store:
        async def derivatives(self, asset_id: str) -> list[object]:
            return []

    readers = ["decode"] if tool is heif else ["inspect", "dump_frames"]
    for name in readers:
        monkeypatch.setattr(tool, name, reads)
    with pytest.raises(tools.TookTooLong):
        await tool.readable_copy(Store(), SimpleNamespace(id="a"), HUNG, settings=settings)
    assert held == [True] * len(readers)


async def test_a_short_question_waits_behind_nobody_and_is_given_up(
    _known: lanes.StorageLanes,
) -> None:
    released = threading.Event()
    lane = _known.lane_for(HUNG)
    async with lanes.reading(HUNG), lanes.reading(HUNG):
        assert lane.active == 2
        assert await lanes.ask(HUNG, lambda: "there") == "there", "every place is taken"
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await lanes.ask(HUNG, lambda: released.wait(EVENTUALLY_SECONDS))
    finally:
        released.set()
    await _until(lambda: not lanes.stuck())
