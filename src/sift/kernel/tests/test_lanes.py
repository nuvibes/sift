# SPDX-License-Identifier: AGPL-3.0-or-later
"""The storage lanes: a network share admits as many readers as the setting says, a local disk any.

The property that matters is the cap holding under real concurrency, so the tests here run real
coroutines through a real lane and count how many were inside together.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel import lanes as lanes_module
from sift.kernel import storage_memory
from sift.kernel.content.mounts import Storage
from sift.kernel.lanes import StorageLanes, reading, reading_if, storage_for
from sift.kernel.log import configure_logging
from sift.testing.eventually import EVENTUALLY_SECONDS, until

NAS = Storage(key="\\\\nas\\photos\\", remote=True)
DISK = Storage(key="C:\\", remote=False)


@pytest.fixture(autouse=True)
def _known_storages(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A path under `nas` is the share; anything else is the local disk. The operating system is
    not asked, so the tests say the same thing on every machine."""

    def storage_for(path: Path) -> Storage:
        return NAS if "nas" in path.parts else DISK

    monkeypatch.setattr(lanes_module, "storage_for", storage_for)
    lanes_module.install(None)
    yield
    lanes_module.install(None)


_inside_now = 0


async def _read(
    lanes: StorageLanes, path: Path, inside: list[int], hold: float | asyncio.Event = 0.02
) -> None:
    """Read for a moment, noting how many readers were inside together, counted here rather than
    read off the lane, because an uncapped lane counts nobody."""
    global _inside_now
    async with lanes.reading(path):
        _inside_now += 1
        inside.append(_inside_now)
        await (hold.wait() if isinstance(hold, asyncio.Event) else asyncio.sleep(hold))
        _inside_now -= 1


async def test_a_network_share_admits_only_as_many_readers_as_the_setting_says() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    inside: list[int] = []

    await asyncio.gather(*(_read(lanes, Path("/nas/a") / str(i), inside) for i in range(8)))

    assert max(inside) == 2
    lane = lanes.lane_for(Path("/nas/a/x"))
    assert lane.waits == 6 and lane.active == 0 and lane.waiting == 0


async def test_a_reader_that_asked_to_go_first_is_admitted_before_the_others() -> None:
    """On one share the scan's reads go ahead of the probes of the files it took in."""
    lanes = StorageLanes(network_reads_at_once=1)
    order: list[str] = []
    holder = asyncio.Event()

    async def hold() -> None:
        async with lanes.reading(Path("/nas/a/held")):
            await holder.wait()

    async def ordinary() -> None:
        async with lanes.reading(Path("/nas/a/probe")):
            order.append("ordinary")

    async def scan() -> None:
        async with lanes_module.first(), lanes.reading(Path("/nas/a/scan")):
            order.append("first")

    holding = asyncio.create_task(hold())
    await asyncio.sleep(0)
    waiting = asyncio.create_task(ordinary())
    await asyncio.sleep(0)
    first = asyncio.create_task(scan())
    await asyncio.sleep(0)
    assert lanes.lane_for(Path("/nas/a/x")).urgent_waiting == 1
    holder.set()
    await asyncio.gather(holding, waiting, first)

    assert order == ["first", "ordinary"]
    assert lanes.lane_for(Path("/nas/a/x")).urgent_waiting == 0


async def test_an_ordinary_reader_has_every_fourth_place_while_readers_that_go_first_wait() -> None:
    """A swap asks for places without a break for as long as it runs, and goes first. Strictly
    first, a picture being made on the same share would wait behind the whole swap; so of the
    places handed on while both kinds wait, every fourth goes to the oldest ordinary reader."""
    lanes = StorageLanes(network_reads_at_once=1)
    order: list[str] = []

    async def swap(name: str) -> None:
        async with lanes_module.first():
            for _ in range(4):
                async with lanes.reading(Path("/nas/a") / name):
                    order.append("swap")
                    await asyncio.sleep(0.005)

    async def picture(name: str) -> None:
        await asyncio.sleep(0.001)
        async with lanes.reading(Path("/nas/a") / name):
            order.append(name)

    await asyncio.gather(swap("s1"), swap("s2"), picture("p1"), picture("p2"))

    # The first place is taken immediately; of the ones handed on while pictures wait, every fourth
    # is a picture's, the older picture first, and each picture is in long before the swaps end.
    assert order.index("p1") == 4 and order.index("p2") == 8
    assert order.count("swap") == 8
    lane = lanes.lane_for(Path("/nas/a/x"))
    assert (lane.active, lane.waiting, lane.urgent_waiting) == (0, 0, 0)


async def test_a_reader_back_for_its_next_block_goes_behind_whoever_was_waiting() -> None:
    """A place let go goes to the reader that has waited longest, not to the one that let it go.

    A whole-file digest read a block at a time takes its place again for each block. Were the
    place a reader let go free for it to take back immediately, two digests would hold both places
    of a two-place share for their whole files, and every read queued behind them would wait for a
    whole file (a swap's first pieces, many seconds at a time)."""
    lanes = StorageLanes(network_reads_at_once=1)
    order: list[str] = []

    async def digest() -> None:
        for _ in range(4):
            async with lanes.reading(Path("/nas/a/whole")):
                order.append("digest")
                await asyncio.sleep(0.01)

    async def chunk(name: str, after: float) -> None:
        await asyncio.sleep(after)
        async with lanes.reading(Path("/nas/a") / name):
            order.append(name)

    await asyncio.gather(digest(), chunk("piece-1", 0.004), chunk("piece-2", 0.006))

    # Oldest first: both pieces before the digest's next block, the one that asked first first.
    assert order == ["digest", "piece-1", "piece-2", "digest", "digest", "digest"]
    lane = lanes.lane_for(Path("/nas/a/x"))
    assert (lane.active, lane.waiting) == (0, 0)


async def test_a_reader_given_up_while_waiting_hands_its_turn_on() -> None:
    """A waiter cancelled in its queue holds nothing, and the next waiter is not skipped for it."""
    lanes = StorageLanes(network_reads_at_once=1)
    order: list[str] = []
    holder = asyncio.Event()

    async def hold() -> None:
        async with lanes.reading(Path("/nas/a/held")):
            await holder.wait()

    async def read(name: str) -> None:
        async with lanes.reading(Path("/nas/a") / name):
            order.append(name)

    holding = asyncio.create_task(hold())
    await asyncio.sleep(0)
    given_up = asyncio.create_task(read("given-up"))
    after = asyncio.create_task(read("after"))
    await asyncio.sleep(0)
    given_up.cancel()
    await asyncio.sleep(0)
    holder.set()
    await asyncio.gather(holding, after)

    assert given_up.cancelled() and order == ["after"]
    lane = lanes.lane_for(Path("/nas/a/x"))
    assert (lane.active, lane.waiting, lane.urgent_waiting) == (0, 0, 0)


async def test_a_reader_given_up_before_a_place_is_handed_on_is_passed_over() -> None:
    """Given up and let go in the same moment, before the given-up reader has run: the place
    goes to the next waiter, and nothing is handed to a reader that is no longer there."""
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(False)
    given_up = asyncio.create_task(lane.take(False))
    after = asyncio.create_task(lane.take(False))
    await asyncio.sleep(0)
    given_up.cancel()
    lane.give_back()
    await asyncio.wait_for(after, EVENTUALLY_SECONDS)
    assert lane.active == 1
    lane.give_back()

    await lane.take_whole()
    whole_given_up = asyncio.create_task(lane.take_whole())
    whole_after = asyncio.create_task(lane.take_whole())
    await asyncio.sleep(0)
    whole_given_up.cancel()
    lane.give_back_whole()
    await asyncio.wait_for(whole_after, EVENTUALLY_SECONDS)
    assert lane.whole == 1
    with pytest.raises(asyncio.CancelledError):
        await given_up
    with pytest.raises(asyncio.CancelledError):
        await whole_given_up


async def test_a_place_on_a_storage_nothing_caps_is_taken_immediately() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    assert await lanes.lane_for(Path("/disk/a")).take(False) is None


async def test_a_reader_given_up_as_its_place_arrives_passes_the_place_on() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    order: list[str] = []

    async def read(name: str) -> None:
        async with lanes.reading(Path("/nas/a") / name):
            order.append(name)

    await lane.take(False)
    given_up = asyncio.create_task(read("given-up"))
    after = asyncio.create_task(read("after"))
    await asyncio.sleep(0)
    lane.give_back()  # handed to the first waiter, which has not run yet
    given_up.cancel()
    await asyncio.gather(after)

    assert given_up.cancelled() and order == ["after"]
    assert (lane.active, lane.waiting) == (0, 0)


async def test_a_whole_file_read_leaves_the_others_a_place_on_a_share() -> None:
    """Two stream copies on a two-place share: the second waits for the first, and a read that
    lets go block by block is never behind both."""
    lanes = StorageLanes(network_reads_at_once=2)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/a/x"))
    order: list[str] = []
    copies_go = asyncio.Event()

    async def copy(name: str) -> None:
        async with lanes_module.whole_file(Path("/nas/a") / name), reading(Path("/nas/a") / name):
            order.append(name)
            await copies_go.wait()

    async def block() -> None:
        async with reading(Path("/nas/a/block")):
            order.append("block")

    first = asyncio.create_task(copy("copy-1"))
    second = asyncio.create_task(copy("copy-2"))
    await asyncio.sleep(0.01)
    await asyncio.wait_for(block(), EVENTUALLY_SECONDS)

    assert order == ["copy-1", "block"] and lane.whole == 1
    copies_go.set()
    await asyncio.gather(first, second)
    assert order == ["copy-1", "block", "copy-2"]
    assert (lane.whole, lane.active) == (0, 0)


async def test_a_whole_file_read_on_a_one_place_share_or_a_disk_still_reads() -> None:
    """Never none: a one-place share lets one whole-file read in, a disk any number, and with no
    lanes installed it costs nothing."""
    async with lanes_module.whole_file(Path("/nas/a/x")):
        pass
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    share = lanes.lane_for(Path("/nas/a/x"))
    assert share.whole_limit == 1
    async with lanes_module.whole_file(Path("/nas/a/x")):
        assert share.whole == 1
    async with (
        lanes_module.whole_file(Path("/disk/a")),
        lanes_module.whole_file(Path("/disk/b")),
    ):
        assert lanes.lane_for(Path("/disk/a")).whole == 2


async def test_a_whole_file_read_waiting_is_let_in_by_a_wider_setting_or_gives_up_cleanly() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take_whole()

    given_up = asyncio.create_task(lane.take_whole())
    await asyncio.sleep(0)
    given_up.cancel()
    await asyncio.sleep(0)
    assert given_up.cancelled() and not lane._whole_waiters

    handed = asyncio.create_task(lane.take_whole())
    waiting = asyncio.create_task(lane.take_whole())
    await asyncio.sleep(0)
    lane.give_back_whole()  # handed to the first, which is given up before it runs
    handed.cancel()
    await asyncio.wait_for(waiting, EVENTUALLY_SECONDS)
    assert handed.cancelled() and lane.whole == 1

    later = asyncio.create_task(lane.take_whole())
    await asyncio.sleep(0)
    assert not later.done()
    await lanes.configure(network_reads_at_once=3)
    await asyncio.wait_for(later, EVENTUALLY_SECONDS)
    assert lane.whole == 2


def test_how_many_to_read_at_a_time_follows_the_storage() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    lanes_module.install(lanes)
    try:
        assert lanes_module.reads_at_once(Path("/nas/a/x")) == 2
        assert lanes_module.reads_at_once(Path("/disk/x")) == lanes_module.LOCAL_READS_AT_A_TIME
    finally:
        lanes_module.install(None)
    assert lanes_module.reads_at_once(Path("/disk/x")) == 1


async def test_a_local_disk_has_no_cap() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    inside: list[int] = []

    await asyncio.gather(*(_read(lanes, Path("/disk") / str(i), inside) for i in range(8)))

    assert max(inside) == 8
    assert lanes.lane_for(Path("/disk/x")).waits == 0


async def test_two_shares_are_two_lanes() -> None:
    """The cap is per storage, so a second server is not held back by the first."""
    other = Storage(key="\\\\other\\share\\", remote=True)
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.storage_for = lambda path: other if "other" in path.parts else NAS
    inside: list[int] = []

    await asyncio.gather(
        _read(lanes, Path("/nas/a"), inside),
        _read(lanes, Path("/other/b"), inside),
    )

    assert lanes.lane_for(Path("/nas/a")).waits == 0
    assert lanes.lane_for(Path("/other/b")).waits == 0


async def test_raising_the_setting_wakes_a_waiting_reader() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    inside: list[int] = []
    let_go = asyncio.Event()
    readers = [
        asyncio.create_task(_read(lanes, Path("/nas") / str(i), inside, let_go)) for i in range(3)
    ]
    lane = lanes.lane_for(Path("/nas/x"))
    await until(lambda: lane.waiting == 2, "two readers waiting")

    assert await lanes.configure(network_reads_at_once=3) is True
    await until(lambda: lane.waiting == 0, "the two let in beside the first")
    let_go.set()
    await asyncio.gather(*readers)
    assert max(inside) == 3


async def test_the_same_setting_again_changes_nothing() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    assert await lanes.configure(network_reads_at_once=2) is False


async def test_the_setting_is_held_inside_its_bounds() -> None:
    lanes = StorageLanes(network_reads_at_once=2)
    await lanes.configure(network_reads_at_once=10_000)
    assert lanes.network_reads_at_once == lanes_module.MAX_READS_AT_ONCE
    await lanes.configure(network_reads_at_once=-4)
    assert lanes.network_reads_at_once == 0
    assert lanes.lane_for(Path("/nas/x")).limit == lanes_module.NETWORK_READS_AT_A_TIME


async def test_a_reader_that_raises_gives_its_place_back() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    with pytest.raises(RuntimeError):
        async with lanes.reading(Path("/nas/a")):
            raise RuntimeError("the read failed")
    assert lanes.lane_for(Path("/nas/a")).active == 0
    inside: list[int] = []
    await _read(lanes, Path("/nas/b"), inside)
    assert inside == [1]


async def test_the_readings_say_what_a_share_has_been_waiting() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    inside: list[int] = []
    await asyncio.gather(
        *(_read(lanes, Path("/nas") / str(i), inside, hold=0.05) for i in range(3))
    )

    readings = lanes.readings()
    assert readings[NAS.key]["limit"] == 1
    assert readings[NAS.key]["waits"] == 2
    worst = readings[NAS.key]["worst_wait_seconds"]
    assert isinstance(worst, float) and worst > 0
    assert round(lanes.worst_wait_seconds, 3) == worst


async def test_the_readings_split_the_wait_between_readers_that_went_first_and_the_rest() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    held = asyncio.Event()

    async def hold() -> None:
        async with lanes.reading(Path("/nas/held")):
            await held.wait()

    async def scan() -> None:
        async with lanes_module.first(), lanes.reading(Path("/nas/scan")):
            await asyncio.sleep(0.05)

    holder = asyncio.create_task(hold())
    await asyncio.sleep(0)
    waiting = [asyncio.create_task(scan()), asyncio.create_task(_read(lanes, Path("/nas/p"), []))]
    await asyncio.sleep(0.1)
    held.set()
    await asyncio.gather(holder, *waiting)

    lane = lanes.readings()[NAS.key]
    urgent, ordinary = lane["urgent_wait_seconds"], lane["ordinary_wait_seconds"]
    assert isinstance(urgent, float) and isinstance(ordinary, float)
    assert 0.05 <= urgent < ordinary, "the ordinary read also waited out the scan's"


async def test_with_nothing_installed_every_read_goes_straight_through() -> None:
    """A console tool, a migration and most tests install nothing; a read then costs nothing."""
    async with reading(Path("/nas/a")):
        pass


async def test_every_read_counts_as_a_file_opened_by_its_job() -> None:
    from sift.kernel.log import JobCost, costing

    cost = JobCost()
    with costing(cost):
        async with reading(Path("/nas/a")):
            pass
        async with reading(Path("/nas/b")):
            pass
    assert cost.opens == 2 and cost.last_opened == str(Path("/nas/b"))


async def test_a_copy_sift_keeps_is_not_a_library_file_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel.log import JobCost, costing

    monkeypatch.setattr(lanes_module, "_OWN_COPIES", {})
    monkeypatch.setattr(lanes_module, "_OWN_COPIES_KEPT", 1)
    lanes_module.own_copy(Path("/cache/old"))
    lanes_module.own_copy(Path("/cache/a"))
    cost = JobCost()
    with costing(cost):
        async with reading(Path("/cache/a")):
            pass
        async with reading(Path("/cache/old")):
            pass
    # Kept to one: the older copy was let go, so its read counts again.
    assert cost.opens == 1 and cost.last_opened == str(Path("/cache/old"))


async def test_the_installed_lanes_are_the_ones_every_read_goes_through() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    inside: list[int] = []

    async def read(i: int) -> None:
        async with reading(Path("/nas") / str(i)):
            inside.append(lanes.lane_for(Path("/nas/x")).active)
            await asyncio.sleep(0.02)

    await asyncio.gather(*(read(i) for i in range(4)))
    assert max(inside) == 1


async def test_the_setting_leaves_a_local_disk_alone() -> None:
    """Only a share is capped; a local lane that already exists is not handed the share's limit."""
    lanes = StorageLanes(network_reads_at_once=2)
    local = lanes.lane_for(Path("/disk/a"))
    share = lanes.lane_for(Path("/nas/a"))

    assert await lanes.configure(network_reads_at_once=3) is True

    assert share.limit == 3
    assert not local.capped
    assert local.limit != 3


async def test_a_wait_worth_reporting_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same quarter second the loop and the pools warn at; here every wait is worth it. Each
    one is a line at Detailed; at Normal the minute's `lanes.state` counts them."""
    configure_logging("DEBUG")
    monkeypatch.setattr(lanes_module, "WAIT_WARN_SECONDS", 0.0)
    lanes = StorageLanes(network_reads_at_once=1)
    inside: list[int] = []

    await asyncio.gather(*(_read(lanes, Path("/nas") / str(i), inside) for i in range(2)))

    records = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    waited = [one for one in records if one["event"] == "lanes.waited"]
    assert len(waited) == 1
    assert waited[0]["storage"].endswith("photos\\"), "the share, as the record redacts it"
    assert waited[0]["seconds"] >= 0


def test_which_storage_a_file_is_on_is_asked_of_its_folder_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real question, under the fixture that replaces it for every other test here. Asked per
    read, so it is remembered rather than put to the operating system per read."""
    asked: list[Path] = []

    def storage_of(directory: Path) -> tuple[Storage, bool]:
        asked.append(directory)
        return NAS, True

    monkeypatch.setattr(storage_memory, "storage_of_known", storage_of)
    storage_memory.forget()
    folder = Path("/somewhere/shared")

    assert storage_for(folder / "a.jpg") is NAS
    assert storage_for(folder / "b.jpg") is NAS

    assert len(asked) == 1
    storage_memory.forget()


def test_what_is_installed_can_be_read_back() -> None:
    assert lanes_module.installed() is None
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    assert lanes_module.installed() is lanes


async def test_a_reader_that_may_not_be_opening_a_file_at_all() -> None:
    """A caller with no path holds no place; one with a path holds the same place `reading` would."""
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/x"))

    async with reading_if(None):
        assert lane.active == 0
    async with reading_if(Path("/nas/x")):
        assert lane.active == 1
    assert lane.active == 0


async def test_each_share_reads_its_own_measured_number_unless_one_is_set_for_all() -> None:
    other = Storage(key="\\\\other\\share\\", remote=True)
    lanes_module.storage_for = lambda path: (
        other if "other" in path.parts else NAS if "nas" in path.parts else DISK
    )
    lanes = StorageLanes()
    nas, unmeasured = lanes.lane_for(Path("/nas/a")), lanes.lane_for(Path("/other/a"))
    assert (nas.limit, unmeasured.limit) == (2, 2), "two until a share is measured"

    assert await lanes.configure(network_reads_at_once=0, measured={NAS.key: 6, DISK.key: 16})
    assert (nas.limit, unmeasured.limit) == (6, lanes_module.NETWORK_READS_AT_A_TIME)
    assert not lanes.lane_for(Path("/disk/a")).capped, "a measured disk is still not capped"
    assert (
        await lanes.configure(network_reads_at_once=0, measured={NAS.key: 6, DISK.key: 16}) is False
    )

    assert await lanes.configure(network_reads_at_once=3)
    assert (nas.limit, unmeasured.limit) == (3, 3), "a number set overrides every share"
    assert await lanes.configure(network_reads_at_once=0)
    assert nas.limit == 6, "the measured numbers are kept when only the setting moves"


def test_a_reader_keeps_its_storages_measured_number_of_files_open() -> None:
    lanes = StorageLanes()
    lanes_module.install(lanes)
    try:
        assert lanes_module.reads_at_once(Path("/disk/x")) == lanes_module.LOCAL_READS_AT_A_TIME
        asyncio.run(lanes.configure(network_reads_at_once=0, measured={DISK.key: 16, NAS.key: 5}))
        assert lanes_module.reads_at_once(Path("/disk/x")) == 16
        assert lanes_module.reads_at_once(Path("/nas/x")) == 5
    finally:
        lanes_module.install(None)


def test_only_a_number_a_person_set_for_shares_is_said_for_a_share() -> None:
    assert lanes_module.set_for_share(Path("/nas/x")) is None, "no lanes installed"
    lanes = StorageLanes()
    lanes_module.install(lanes)
    try:
        asyncio.run(lanes.configure(network_reads_at_once=0, measured={DISK.key: 16, NAS.key: 5}))
        assert lanes_module.set_for_share(Path("/nas/x")) is None, "measured is not set"
        asyncio.run(lanes.configure(network_reads_at_once=3))
        assert lanes_module.set_for_share(Path("/nas/x")) == 3
        assert lanes_module.set_for_share(Path("/disk/x")) is None, "a disk is not a share"
    finally:
        lanes_module.install(None)


async def test_a_files_read_goes_after_readers_that_go_first_and_before_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lanes_module, "READS_FIRST", True)
    lanes = StorageLanes(network_reads_at_once=1)
    order: list[str] = []
    holder = asyncio.Event()

    async def hold() -> None:
        async with lanes.reading(Path("/nas/a/held")):
            await holder.wait()

    async def read(name: str, kind: Callable[[], AbstractAsyncContextManager[None]]) -> None:
        async with kind(), lanes.reading(Path("/nas/a") / name):
            order.append(name)

    holding = asyncio.create_task(hold())
    await asyncio.sleep(0)
    waiting = [
        asyncio.create_task(read(name, kind))
        for name, kind in (
            ("ordinary", contextlib.nullcontext),
            ("read", lanes_module.the_read),
            ("first", lanes_module.first),
        )
    ]
    await asyncio.sleep(0)
    assert lanes.lane_for(Path("/nas/a/x")).urgent_waiting == 2
    holder.set()
    await asyncio.gather(holding, *waiting)

    assert order == ["first", "read", "ordinary"]


async def test_every_fourth_place_goes_to_the_kinds_below_by_the_same_rule() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)
    order: list[str] = []

    async def wait(kind: int, name: str) -> None:
        await lane.take(kind)
        order.append(name)

    names = {lanes_module.FIRST: "F", lanes_module.READ: "R", lanes_module.ORDINARY: "O"}
    waiting = [
        asyncio.create_task(wait(kind, name)) for kind, name in names.items() for _ in range(13)
    ]
    await asyncio.sleep(0)
    for _ in range(16):
        lane.give_back()
        await asyncio.sleep(0)

    assert "".join(order) == "FFFRFFFRFFFRFFFO"
    for task in waiting:
        task.cancel()
    await asyncio.gather(*waiting, return_exceptions=True)


async def test_with_reads_first_off_a_files_read_waits_in_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lanes_module, "READS_FIRST", False)
    async with lanes_module.the_read():
        assert lanes_module._RANK.get() == lanes_module.ORDINARY


async def test_a_files_read_inside_a_reader_that_goes_first_still_goes_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lanes_module, "READS_FIRST", True)
    async with lanes_module.first(), lanes_module.the_read():
        assert lanes_module._RANK.get() == lanes_module.FIRST
    async with lanes_module.the_read():
        assert lanes_module._RANK.get() == lanes_module.READ
    assert lanes_module._RANK.get() == lanes_module.ORDINARY


async def test_the_shares_where_files_were_read_first_lately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lanes_module, "READS_FIRST", True)
    lanes = StorageLanes(network_reads_at_once=2)
    async with lanes.reading(Path("/nas/ordinary")), lanes.reading(Path("/disk/a")):
        pass
    assert lanes.reading_first(60) == set()

    async with lanes_module.the_read(), lanes.reading(Path("/nas/read")):
        pass
    assert lanes.reading_first(60) == {NAS.key}

    lane = lanes.lane_for(Path("/nas/x"))
    assert lane.read_at is not None
    lane.read_at -= 61
    assert lanes.reading_first(60) == set()


async def test_a_wait_for_a_place_is_filed_to_the_job_that_waited() -> None:
    """On a share the wait for a place is most of a read's cost, and no stage can see it."""
    from sift.kernel.log import JobCost, costing

    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    first_in = asyncio.Event()

    async def hold() -> None:
        async with lanes.reading(Path("/nas/a/1")):
            first_in.set()
            # From when the other read is waiting, so its whole wait is this long.
            await until(lambda: lanes.lane_for(Path("/nas/a/1")).waiting, "the second waiting")
            await asyncio.sleep(0.2)

    cost = JobCost()
    holder = asyncio.create_task(hold())
    await first_in.wait()
    with costing(cost):
        async with lanes.reading(Path("/nas/a/2")):
            pass
        async with lanes_module.whole_file(Path("/nas/a/3")):
            pass
    await holder

    assert cost.summary()["storage_wait_ms"] >= 150


# --- a scan somebody asked for, what a storage gives, and who holds a place ----------------------


async def test_a_scan_somebody_asked_for_is_handed_a_place_before_a_walks_queued_reads() -> None:
    """A moved folder's scan is handed the next place, ahead of every read a walk has queued."""
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)
    order: list[str] = []

    async def wait(kind: int, name: str) -> None:
        await lane.take(kind)
        order.append(name)

    walk = [asyncio.create_task(wait(lanes_module.FIRST, "W")) for _ in range(20)]
    await asyncio.sleep(0)
    asked = asyncio.create_task(wait(lanes_module.ASKED, "A"))
    await asyncio.sleep(0)
    lane.give_back()
    await asyncio.sleep(0)

    assert order == ["A"]
    for task in [*walk, asked]:
        task.cancel()
    await asyncio.gather(*walk, asked, return_exceptions=True)


async def test_a_task_asked_ahead_stays_ahead_inside_a_reader_that_goes_first() -> None:
    async def asked() -> int:
        lanes_module.ahead_of_passes()
        async with lanes_module.first():
            return lanes_module._RANK.get()

    async def not_asked() -> int:
        lanes_module.ahead_of_passes(False)
        async with lanes_module.first():
            return lanes_module._RANK.get()

    assert await asyncio.create_task(asked()) == lanes_module.ASKED
    assert await asyncio.create_task(not_asked()) == lanes_module.FIRST
    assert lanes_module._RANK.get() == lanes_module.ORDINARY


async def test_what_a_share_gives_is_its_bytes_over_the_time_it_had_a_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [6_000.0]
    monkeypatch.setattr("sift.kernel.lanes.time.monotonic", lambda: clock[0])
    lanes = StorageLanes(network_reads_at_once=2)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/a/x"))
    assert lane.achieved_megabytes_per_second is None

    async with lanes.reading(Path("/nas/a/1")):
        clock[0] += 90.0
        lanes_module.note_read(Path("/nas/a/1"), 180_000_000)
        # Read while the reader is still in: the time so far counts.
        assert lane.achieved_megabytes_per_second == pytest.approx(2.0)
    clock[0] += 300.0
    lanes_module.note_read(Path("/disk/a"), 1)

    assert lane.bytes_read == 180_000_000
    assert lane.achieved_megabytes_per_second == pytest.approx(2.0)
    assert lane.as_dict()["achieved_mb_per_second"] == 2.0
    assert lane.as_dict()["bytes_read"] == 180_000_000
    # Past the window, what was read then says nothing about now.
    clock[0] += lanes_module.ACHIEVED_MINUTES * 60.0
    lane.note_read(0)
    lane._count(nbytes=1)
    assert lane.achieved_megabytes_per_second is None


async def test_no_lanes_note_no_bytes_and_hold_every_storage() -> None:
    lanes_module.note_read(Path("/nas/a"), 10)
    assert lanes_module.holding(Path("/nas/a"))


async def test_a_reader_holds_its_storage_only_while_it_is_in_the_lane() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    assert not lanes_module.holding(Path("/nas/a/1"))
    assert lanes_module.holding(Path("/disk/a/1")), "a disk has no places to hold"
    async with lanes_module.reading(Path("/nas/a/1")):
        assert lanes_module.holding(Path("/nas/b/2"))
        assert await asyncio.to_thread(lanes_module.holding, Path("/nas/a/1"))
    assert not lanes_module.holding(Path("/nas/a/1"))


class _Said:
    """The lane module's logger, standing in for it: a test that configures logging elsewhere has
    the real one cached, which nothing can capture afterwards."""

    def __init__(self) -> None:
        self.lines: list[dict[str, object]] = []

    def _said(self, level: str) -> Callable[..., None]:
        def say(event: str, **fields: object) -> None:
            self.lines.append({"event": event, "log_level": level, **fields})

        return say

    def __getattr__(self, level: str) -> Callable[..., None]:
        return self._said(level)


async def test_a_lane_says_who_holds_and_who_waits_once_a_minute_while_anybody_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said_by = _Said()
    monkeypatch.setattr(lanes_module, "log", said_by)
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)
    waiting = asyncio.create_task(lane.take(lanes_module.ASKED))
    await asyncio.sleep(0)
    armed = lane._report
    assert armed is not None, "a wait began with no report coming"
    armed.cancel()

    lane._say_state()
    again = lane._report
    lane.give_back()
    await waiting
    lane._say_state()

    said = [one for one in said_by.lines if one["event"] == "lanes.state"]
    assert len(said) == 1
    assert said[0]["waiting"] == 1 and said[0]["asked"] == 1 and said[0]["active"] == 1
    assert again is not None, "a lane with somebody waiting stopped reporting"
    again.cancel()
    assert lane._report is None, "a lane nobody waits on kept reporting"
    lane.give_back()


async def test_a_lane_s_minute_line_counts_its_waits_and_is_said_after_the_last_waiter_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said_by = _Said()
    monkeypatch.setattr(lanes_module, "log", said_by)
    monkeypatch.setattr(lanes_module, "WAIT_WARN_SECONDS", 0.0)
    lanes = StorageLanes(network_reads_at_once=1)
    inside: list[int] = []
    await asyncio.gather(*(_read(lanes, Path("/nas") / str(i), inside) for i in range(3)))
    lane = lanes.lane_for(Path("/nas/0"))
    armed = lane._report
    assert armed is not None
    armed.cancel()
    lane._say_state()
    assert lane._report is None, "nobody waits now, so nothing more is coming"
    lane._say_state()
    logs = said_by.lines

    waited = [one for one in logs if one["event"] == "lanes.waited"]
    assert len(waited) == 2 and {one["log_level"] for one in waited} == {"debug"}
    (said,) = [one for one in logs if one["event"] == "lanes.state"]
    assert said["waiting"] == 0 and said["waits"] == 2
    assert float(str(said["worst_wait_seconds"])) <= float(str(said["waited_seconds"])) + 0.1


async def test_a_long_read_is_counted_in_the_minutes_it_took(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [6_030.0]
    monkeypatch.setattr("sift.kernel.lanes.time.monotonic", lambda: clock[0])
    lane = StorageLanes(network_reads_at_once=1).lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)
    clock[0] += 150.0
    lane.give_back()

    assert sorted(lane._minutes) == [100.0, 101.0, 102.0]
    assert [round(one[1]) for _, one in sorted(lane._minutes.items())] == [30, 60, 60]


async def test_a_share_somebody_watches_from_gives_its_readers_one_place_of_two_until_it_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stream is read straight off the share; while it is open, and a moment after, the import's
    readers there have half the places, so its first bytes are not behind two whole files."""
    said_by = _Said()
    monkeypatch.setattr(lanes_module, "log", said_by)
    monkeypatch.setattr(lanes_module, "VIEWING_LINGERS_SECONDS", 0.05)
    now = [0.0]
    monkeypatch.setattr(
        lanes_module, "time", SimpleNamespace(**{**vars(time), "monotonic": lambda: now[0]})
    )
    lanes = StorageLanes(network_reads_at_once=2)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/a/x"))
    inside: list[int] = []

    async with lanes_module.watching(Path("/nas/a/clip")):
        assert lane.places == 1 and lane.viewers == 1
        await asyncio.gather(*(_read(lanes, Path("/nas/a") / str(i), inside) for i in range(4)))
        assert max(inside) == 1, "an import read two files together beside an open stream"
        await asyncio.sleep(0.08)
        assert lane.places == 1, "the giving way ended while the stream was still open"

    assert lane.viewers == 0 and lane.places == 1, (
        "a closed stream handed the place back immediately"
    )
    await lane.take(lanes_module.ORDINARY)
    waiter = asyncio.create_task(lane.take(lanes_module.ORDINARY))
    await until(lambda: lane.waiting, "the second reader waiting")
    now[0] += 0.05
    await until(waiter.done, "the second place handed on when the giving way lapsed")
    assert lane.active == 2
    assert lane.places == 2
    lane.give_back()
    lane.give_back()
    events = [one["event"] for one in said_by.lines]
    assert events.count("lanes.giving_way") == 1 and events.count("lanes.given_way") == 1


async def test_a_stream_asked_for_gives_way_before_it_opens_and_a_later_ask_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The lane's clock is the test's, and each end of the giving way runs when the test says, as
    # its timer would: no answer here depends on how fast the machine is.
    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter)
    monkeypatch.setattr(lanes_module, "time", clock)
    monkeypatch.setattr(lanes_module, "VIEWING_LINGERS_SECONDS", 10.0)
    lanes = StorageLanes(network_reads_at_once=4)
    lanes_module.install(lanes)
    lane = lanes.lane_for(Path("/nas/a/x"))

    def lapse() -> None:
        handle = lane._unview
        assert handle is not None, "no end of the giving way is waiting"
        handle.cancel()
        lane._view_lapsed()

    lanes_module.looked_at(Path("/nas/a/clip"))
    assert lane.places == 2, "half of four places while a stream is asked for"
    await lane.take(lanes_module.ORDINARY)
    await lane.take(lanes_module.ORDINARY)
    waiter = asyncio.create_task(lane.take(lanes_module.ORDINARY))
    await asyncio.sleep(0)
    now[0] += 3.0
    lanes_module.looked_at(Path("/nas/a/clip"))
    now[0] += 7.0
    lapse()
    await asyncio.sleep(0)
    assert lane.places == 2 and not waiter.done(), "a later ask did not keep the share given way"
    now[0] += 3.0
    lapse()
    assert lane.places == 4
    handed, _ = await asyncio.wait([waiter], timeout=EVENTUALLY_SECONDS)
    assert handed, "the place was not handed on when the later ask lapsed"
    for _ in range(3):
        lane.give_back()


async def test_a_one_place_share_a_disk_and_no_lanes_still_read_beside_a_stream() -> None:
    async with lanes_module.watching(Path("/nas/a/clip")):
        lanes_module.looked_at(Path("/nas/a/clip"))
    lanes = StorageLanes(network_reads_at_once=1)
    lanes_module.install(lanes)
    async with lanes_module.watching(Path("/nas/a/clip")):
        assert lanes.lane_for(Path("/nas/a/x")).places == 1
        async with lanes_module.reading(Path("/nas/a/y")):
            pass
    async with lanes_module.watching(Path("/disk/a/clip")):
        assert lanes.lane_for(Path("/disk/a/x")).places == 0, "a disk took a cap from a stream"


@pytest.mark.parametrize(
    ("penalty", "measured", "limited", "most"),
    [
        (False, None, None, 8),
        (None, None, None, 8),
        (True, None, None, lanes_module.SPINNING_READS_AT_A_TIME),
        (True, {DISK.key: 6}, None, 8),
        (False, {DISK.key: 6}, {DISK.key: 3}, 3),
    ],
    ids=["solid state", "unknown", "spinning, unmeasured", "spinning, measured", "measured worse"],
)
async def test_a_local_drive_is_capped_only_where_more_readers_read_worse(
    penalty: bool | None,
    measured: dict[str, int] | None,
    limited: dict[str, int] | None,
    most: int,
) -> None:
    """A local drive reads uncapped, unless the benchmark found it read worse with more readers
    (its best number), or it was never measured and the system says it seeks (a spinning disk)."""
    lanes = StorageLanes(seek_penalty=lambda _storage: penalty)
    if measured is not None:
        await lanes.configure(network_reads_at_once=0, measured=measured, limited=limited)
    inside: list[int] = []

    await asyncio.gather(*(_read(lanes, Path("/disk") / str(i), inside) for i in range(8)))

    assert max(inside) == most


async def test_a_full_slow_lane_never_holds_a_read_on_another_drive() -> None:
    """Each storage is its own lane: a share full and waiting holds no place on a local drive."""
    lanes = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: False)
    release = asyncio.Event()

    async def slow(index: int) -> None:
        async with lanes.reading(Path("/nas/a") / str(index)):
            await release.wait()

    held = [asyncio.create_task(slow(index)) for index in range(4)]
    share = lanes.lane_for(Path("/nas/a/x"))
    await until(lambda: share.waiting == 3, "the share full and waiting")
    # The share is let go only after this, so a read that waited for it would never get in.
    async with asyncio.timeout(EVENTUALLY_SECONDS), lanes.reading(Path("/disk/fast")):
        assert share.waiting == 3
    release.set()
    await asyncio.gather(*held)


def test_a_folder_s_lane_is_named_by_the_folder_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    """A folder is asked about as it is, not by its parent as a file is."""
    asked: list[Path] = []

    def storage_of(directory: Path) -> tuple[Storage, bool]:
        asked.append(directory)
        return Storage(key=str(directory), remote=False), True

    monkeypatch.setattr(storage_memory, "storage_of_known", storage_of)
    storage_memory.forget()
    try:
        # A folder that is not there cannot be told to be on its parent's disk.
        folder = Path("/somewhere/shared")
        assert lanes_module.storage_key_of_folder(folder) == str(folder)
        assert asked[-1] == folder
    finally:
        storage_memory.forget()


async def test_a_full_share_turns_a_job_s_first_read_away_and_only_that_one() -> None:
    """A job whose first read is on a full share gives way, named with the share; a job that
    already read anything, on any storage, waits its turn instead."""
    lanes = StorageLanes(network_reads_at_once=1, seek_penalty=lambda _storage: False)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)

    async def first_read_on_the_share() -> None:
        with lanes_module.may_give_way():
            async with lanes.reading(Path("/nas/a/one")):
                pass

    with pytest.raises(lanes_module.GaveWay) as gave:
        await asyncio.create_task(first_read_on_the_share())
    assert gave.value.storage == NAS.key
    assert lane.active == 1 and lane.waiting == 0, "a job that gave way took no place"

    order: list[str] = []

    async def read_after(path: Path) -> None:
        with lanes_module.may_give_way():
            async with lanes.reading(path):
                order.append(str(path))
            async with lanes.reading(Path("/nas/a/two")):
                order.append("share")

    after_disk = asyncio.create_task(read_after(Path("/disk/first")))
    await asyncio.sleep(0.01)
    assert order == [str(Path("/disk/first"))] and lane.waiting == 1, "it waits, not gives way"
    lane.give_back()
    await asyncio.wait_for(after_disk, EVENTUALLY_SECONDS)
    assert order[-1] == "share"

    two = StorageLanes(network_reads_at_once=2)
    share = two.lane_for(Path("/nas/a/x"))
    inside = asyncio.Event()
    filled = asyncio.Event()

    async def read_the_share_twice() -> None:
        with lanes_module.may_give_way():
            async with two.reading(Path("/nas/a/three")):
                inside.set()
                await filled.wait()
                async with two.reading(Path("/nas/a/four")):
                    order.append("second on the share")

    job = asyncio.create_task(read_the_share_twice())
    await asyncio.wait_for(inside.wait(), EVENTUALLY_SECONDS)
    await share.take(lanes_module.ORDINARY)
    filled.set()
    await asyncio.sleep(0.01)
    assert not job.done() and share.waiting == 1, "a job past its first read waits its turn"
    share.give_back()
    await asyncio.wait_for(job, EVENTUALLY_SECONDS)
    assert order[-1] == "second on the share" and share.active == 0


async def test_outside_a_job_s_run_a_full_share_is_waited_for_not_given_way() -> None:
    lanes = StorageLanes(network_reads_at_once=1)
    lane = lanes.lane_for(Path("/nas/a/x"))
    await lane.take(lanes_module.ORDINARY)
    with lanes_module.may_give_way():
        pass

    reader = asyncio.create_task(_read(lanes, Path("/nas/a/one"), []))
    await asyncio.sleep(0.01)
    assert lane.waiting == 1
    lane.give_back()
    await asyncio.wait_for(reader, EVENTUALLY_SECONDS)


async def test_a_full_lane_with_room_again_is_said_to_every_listener_until_one_stops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A place given back on a full lane is said; a listener that fails is logged and the others
    are still told; a stopped listener hears nothing more."""
    said_by = _Said()
    monkeypatch.setattr(lanes_module, "log", said_by)
    heard: list[str] = []

    def broken(_storage: str) -> None:
        raise RuntimeError("a listener that fails")

    stop_broken = lanes_module.on_room(broken)
    stop = lanes_module.on_room(heard.append)
    try:
        lanes = StorageLanes(network_reads_at_once=1)
        assert lanes_module.full_storages() == set(), "no lanes installed: nothing is full"
        lanes_module.install(lanes)
        lane = lanes.lane_for(Path("/nas/a/x"))
        await lane.take(lanes_module.ORDINARY)
        assert lanes_module.full_storages() == {NAS.key}
        lane.give_back()
        assert lanes_module.full_storages() == set()
        assert heard == [NAS.key]
        failed = [one for one in said_by.lines if one["event"] == "lanes.room_listener_failed"]
        assert [one["storage"] for one in failed] == [NAS.key]
    finally:
        stop()
        stop_broken()
    stop()
    await lane.take(lanes_module.ORDINARY)
    lane.give_back()
    assert heard == [NAS.key], "a stopped listener was told again"


async def test_a_lapsed_giving_way_says_the_room_it_made(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second place of two comes back when a stream's giving way lapses: said to who waits for
    room, as a place given back would be."""
    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter)
    monkeypatch.setattr(lanes_module, "time", clock)
    monkeypatch.setattr(lanes_module, "VIEWING_LINGERS_SECONDS", 10.0)
    monkeypatch.setattr(lanes_module, "log", _Said())
    heard: list[str] = []
    stop = lanes_module.on_room(heard.append)
    try:
        lanes = StorageLanes(network_reads_at_once=2)
        lanes_module.install(lanes)
        lane = lanes.lane_for(Path("/nas/a/x"))
        lanes_module.looked_at(Path("/nas/a/clip"))
        await lane.take(lanes_module.ORDINARY)
        assert lanes.full() == {NAS.key} and heard == []
        now[0] += 11.0
        handle = lane._unview
        assert handle is not None
        handle.cancel()
        lane._view_lapsed()
        assert lanes.full() == set() and heard == [NAS.key]
        lane.give_back()
    finally:
        stop()
