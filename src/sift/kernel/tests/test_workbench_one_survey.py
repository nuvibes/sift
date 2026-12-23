# SPDX-License-Identifier: AGPL-3.0-or-later
"""One survey of a queue at a time, and never a survey that began before a change a read must see."""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.changes import About, ChangeBus
from sift.kernel.tests.test_workbench import Gated, Narrow, _told, admin, bus, summary
from sift.kernel.workbench import Queue, Summary, Workbench
from sift.testing.eventually import until

pytestmark = pytest.mark.unit

__all__ = ["admin", "bus"]


class Counted(Gated):
    """A gated queue counting how many of its surveys run at the same time."""

    def __init__(self, name: str, **kwargs: object) -> None:
        super().__init__(name, **kwargs)
        self.inflight = 0
        self.most = 0

    async def survey(self, viewer: Viewer) -> Summary:
        self.inflight += 1
        self.most = max(self.most, self.inflight)
        try:
            return await super().survey(viewer)
        finally:
            self.inflight -= 1


class ReadsFirst(Narrow):
    """An unmarked queue that reads its pile as a survey begins and answers once let go."""

    def __init__(self, name: str, **kwargs: object) -> None:
        super().__init__(name, None, **kwargs)
        self.gate = asyncio.Event()

    async def survey(self, viewer: Viewer) -> Summary:
        self.surveys += 1
        seen = self._count
        await self.gate.wait()
        return summary(self.name, seen)


async def test_reads_while_a_survey_runs_start_no_second_survey(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    slow = Counted("faces", count=3)
    bench.register(slow)
    await bench.at_once(admin, wait=0.01)
    _told(bus, About.LIBRARY)
    await bench.at_once(admin, wait=0.01)
    _told(bus, About.LIBRARY)
    await bench.at_once(admin, wait=0.01)
    await asyncio.sleep(0)
    assert (slow.surveys + slow.inflight, slow.most) == (1, 1)
    slow.gate.set()
    await bench.board(admin)
    assert (slow.surveys, slow.most) == (2, 1)


async def test_two_viewers_take_turns_on_one_queue(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    slow = Counted("faces", count=3)
    bench.register(slow)
    other = Viewer(id="other", role=Role.ADMIN)
    first = asyncio.ensure_future(bench.board(admin))
    second = asyncio.ensure_future(bench.board(other))
    await asyncio.sleep(0.01)
    slow.gate.set()
    a, b = await first, await second
    assert slow.most == 1
    assert ([one.count for one in a], [one.count for one in b]) == ([3], [3])


async def test_a_marked_read_at_the_running_mark_shares_its_survey(
    admin: Viewer, bus: ChangeBus
) -> None:
    _ = bus
    bench = Workbench()
    slow = Counted("faces", count=2)
    bench.register(slow)
    first = asyncio.ensure_future(bench.board(admin))
    second = asyncio.ensure_future(bench.board(admin))
    await asyncio.sleep(0.01)
    slow.gate.set()
    assert ([one.count for one in await first], [one.count for one in await second]) == ([2], [2])
    assert slow.surveys == 1


async def test_an_unmarked_read_sees_a_change_made_during_the_running_survey(
    admin: Viewer, bus: ChangeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The running survey read the pile before the change; a read after the change waits for a
    survey begun after it, and every read arriving meanwhile shares that one."""
    _ = bus
    bench = Workbench()
    quarantine = ReadsFirst("quarantine", count=1)
    bench.register(quarantine)
    asking, reads = bench._asked, 0

    def asked(queue: Queue, viewer: Viewer) -> Summary | asyncio.Future[Summary]:
        nonlocal reads
        reads += 1
        return asking(queue, viewer)

    monkeypatch.setattr(bench, "_asked", asked)
    before = asyncio.ensure_future(bench.board(admin))
    await until(lambda: quarantine.surveys, "the first survey reading its pile")
    quarantine._count = 4
    after = [asyncio.ensure_future(bench.board(admin)) for _ in range(3)]
    await until(lambda: reads == 4, "every read asked")
    assert quarantine.surveys == 1
    quarantine.gate.set()
    assert [one.count for one in await before] == [1]
    assert [[one.count for one in await read] for read in after] == [[4], [4], [4]]
    assert quarantine.surveys == 2


async def test_a_finish_from_a_survey_no_longer_running_leaves_the_running_one_in_place(
    admin: Viewer, bus: ChangeBus
) -> None:
    _ = bus
    bench = Workbench()
    slow = Counted("faces", count=3)
    bench.register(slow)
    running = bench._asked(slow, admin)
    assert isinstance(running, asyncio.Future)
    _who, mark, _task = bench._asking["faces"]

    stale: asyncio.Future[Summary] = asyncio.get_running_loop().create_future()
    stale.set_result(summary("faces", 9))
    bench._landed(("faces", admin), mark, stale)
    assert bench._asking["faces"][2] is running

    slow.gate.set()
    assert (await running).count == 3
    await asyncio.sleep(0)
    assert "faces" not in bench._asking
