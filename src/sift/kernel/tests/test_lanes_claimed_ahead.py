# SPDX-License-Identifier: AGPL-3.0-or-later
"""A lane's places and the jobs claimed for them: a place is claimed for once, the most urgent
waiter has it, and each one freed while rows wait is said."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import lanes as lanes_module
from sift.kernel.content.mounts import Storage
from sift.kernel.lanes import ORDINARY, ORDINARY_TURN, GaveWay, Lane, StorageLanes
from sift.testing.eventually import EVENTUALLY_SECONDS

NAS = Storage(key="\\\\nas\\photos\\", remote=True)
DISK = Storage(key="D:\\", remote=False)
FILE = Path("/nas/a/x")


@pytest.fixture
def lanes(monkeypatch: pytest.MonkeyPatch) -> Iterator[StorageLanes]:
    monkeypatch.setattr(
        lanes_module, "storage_for", lambda path: NAS if "nas" in path.parts else DISK
    )
    found = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: False)
    lanes_module.install(found)
    yield found
    lanes_module.install(None)


@pytest.fixture
def rooms() -> Iterator[list[str]]:
    heard: list[str] = []
    stop = lanes_module.on_room(heard.append)
    yield heard
    stop()


async def _in_line(lane: Lane, urgencies: list[int], order: list[int]) -> list[asyncio.Task[None]]:
    """A reader for each urgency, waiting in this order; each says its place in it once it reads."""

    async def read(at: int, urgency: int) -> None:
        with lanes_module.may_give_way(f"J{at}", urgency):
            await lane.take(ORDINARY)
        order.append(at)
        lane.give_back()

    tasks = [asyncio.create_task(read(at, one)) for at, one in enumerate(urgencies)]
    await asyncio.sleep(0)
    assert lane.waiting == len(urgencies)
    return tasks


async def test_a_place_goes_to_the_most_urgent_job_waiting_then_the_oldest(
    lanes: StorageLanes,
) -> None:
    lane = lanes.lane_for(FILE)
    await lane.take(ORDINARY)
    order: list[int] = []
    tasks = await _in_line(lane, [100, 200, 48, 100], order)
    lane.give_back()
    await asyncio.wait_for(asyncio.gather(*tasks), EVENTUALLY_SECONDS)
    assert order == [2, 0, 3, 1]


async def test_a_job_passed_over_has_its_turn_whatever_is_more_urgent(lanes: StorageLanes) -> None:
    lane = lanes.lane_for(FILE)
    await lane.take(ORDINARY)
    order: list[int] = []
    tasks = await _in_line(lane, [200] + [100] * 10, order)
    lane.give_back()
    await asyncio.wait_for(asyncio.gather(*tasks), EVENTUALLY_SECONDS)
    assert order.index(0) == ORDINARY_TURN - 1


async def test_each_place_freed_is_said_only_while_rows_wait_for_it(rooms: list[str]) -> None:
    lanes = StorageLanes(network_reads_at_once=3)
    lanes_module.install(lanes)
    try:
        lane = Lane(NAS, 3)
        lanes._lanes = {NAS.key: lane, DISK.key: Lane(DISK, 3)}
        for waiting, said in ((True, 3), (False, 1)):
            for _ in range(3):
                await lane.take(ORDINARY)
            lanes_module.rows_wait({NAS.key} if waiting else set(), nowhere_else=True)
            for _ in range(3):
                lane.give_back()
            assert len(rooms) == said
            rooms.clear()
        lanes_module.rows_wait({NAS.key})
        lanes_module.rows_wait({DISK.key})
        assert lane.rows_wait, "only a claim that found nothing says a storage has none waiting"
    finally:
        lanes_module.install(None)
    lanes_module.rows_wait({NAS.key})
    lanes_module.expect(NAS.key, "J1")


async def test_a_place_is_claimed_for_once_until_its_job_reads_or_ends(
    lanes: StorageLanes, rooms: list[str]
) -> None:
    lane = lanes.lane_for(FILE)
    lane.rows_wait = True
    lanes_module.expect("somewhere never read", "J0")
    lanes_module.expect(NAS.key, "J1")
    assert lanes_module.full_storages() == {NAS.key} and not lane.full, "only the claim counts it"
    with lanes_module.may_give_way("J1"):
        async with lanes.reading(FILE):
            assert lane._expected == {} and lane.active == 1
    rooms.clear()

    lanes_module.expect(NAS.key, "J2")
    with lanes_module.may_give_way("J2"):
        async with lanes.reading(Path("/disk/x")):
            assert lane._expected == {}, "it read elsewhere"
    lanes_module.expect(NAS.key, "J3")
    with lanes_module.may_give_way("J3"):
        pass
    assert rooms == [NAS.key] * 2 and lanes_module.full_storages() == set()


async def test_a_job_that_reads_nothing_for_a_while_holds_no_place(
    lanes: StorageLanes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lanes_module, "EXPECTED_SECONDS", 0.01)
    lane = lanes.lane_for(FILE)
    lanes_module.expect(NAS.key, "J1")
    await asyncio.sleep(0.05)
    assert lane._expected == {} and lanes_module.full_storages() == set()


async def test_where_reads_are_short_one_job_more_waits_for_the_next_place(
    lanes: StorageLanes, monkeypatch: pytest.MonkeyPatch
) -> None:
    lane = lanes.lane_for(FILE)
    for _ in range(12):
        async with lanes.reading(FILE):
            pass
    assert lane.held_for < lanes_module.SHORT_READ_SECONDS
    await lane.take(ORDINARY)
    assert lanes_module.full_storages() == set(), "one more is claimed for the next place"
    lanes_module.expect(NAS.key, "J1")
    assert lanes_module.full_storages() == {NAS.key}, "and only one"

    async def job(job_id: str) -> str:
        with lanes_module.may_give_way(job_id):
            async with lanes.reading(FILE):
                return job_id

    with pytest.raises(GaveWay):
        await asyncio.create_task(job("not claimed for it"))
    ahead = asyncio.create_task(job("J1"))
    await asyncio.sleep(0.01)
    assert lane.waiting == 1
    lane.give_back()
    assert await asyncio.wait_for(ahead, EVENTUALLY_SECONDS) == "J1"

    # A long read after all: it gives way, and none is claimed ahead until reads are short again.
    monkeypatch.setattr(lanes_module, "AHEAD_SECONDS", 0.3)
    await lane.take(ORDINARY)
    lanes_module.expect(NAS.key, "J2")
    with pytest.raises(GaveWay):
        await asyncio.wait_for(asyncio.create_task(job("J2")), EVENTUALLY_SECONDS)
    assert lane.waiting == 0 and lanes_module.full_storages() == {NAS.key}
