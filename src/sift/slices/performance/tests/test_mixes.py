# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mixes run together, on simulated devices with one known bottleneck each: the search ends within
5% of the best mix found by trying them all."""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field

import pytest

from sift.slices.performance import mixes, resources
from sift.slices.performance.mixes import Mix, Room
from sift.slices.performance.selftest import storage_name


@dataclass
class Device:
    """Encodes take two threads, a preview half a thread and the card's encoder, a reader a tenth
    of a thread; each storage serves `per_reader` MB/s to each reader up to `serves` of them."""

    cores: int
    encode_rate: float = 1.0
    card_sessions: int = 4
    preview_rate: float = 2.0
    card_memory_previews: int = 99
    storages: dict[str, tuple[int, float]] = field(default_factory=dict)
    noise: float = 0.01
    random: random.Random = field(default_factory=lambda: random.Random(7))
    now: float = 0.0

    def rates(self, mix: Mix) -> tuple[dict[str, float], bool, resources.Use]:
        readers = sum(n for _, n in mix.reads)
        demand = 2 * mix.encodes + 0.5 * mix.previews + 0.1 * readers
        share = min(1.0, self.cores / demand) if demand else 1.0
        behind = demand > 1.5 * self.cores or mix.previews > self.card_memory_previews
        rates = {
            "encodes": mix.encodes * self.encode_rate * share,
            "previews": min(mix.previews, self.card_sessions) * self.preview_rate * share,
        }
        for storage, n in mix.reads:
            serves, per_reader = self.storages[storage]
            rates[f"read:{storage}"] = min(n, serves) * per_reader
        use = resources.Use(
            processor=min(100.0, 100 * demand / self.cores),
            encoder=min(100.0, 100 * mix.previews / self.card_sessions),
            card_memory=min(100.0, 100 * mix.previews / self.card_memory_previews),
        )
        return rates, behind, use

    async def run(self, mix: Mix, seconds: float) -> mixes.Ran:
        rates, behind, use = self.rates(mix)
        self.now += seconds
        counts = {
            kind: rate * seconds * (1 + self.random.gauss(0, self.noise))
            for kind, rate in rates.items()
        }
        return counts, seconds, behind, use

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds

    def score(self, mix: Mix, base: Mix) -> float:
        rates, behind, _ = self.rates(mix)
        if behind:
            return 0.0
        floor, _, _ = self.rates(base)
        return mixes.score(rates, floor)


def every_mix(advised: Mix, room: Room) -> list[Mix]:
    reads = [[(storage, width) for width in room.readers[storage]] for storage, _ in advised.reads]
    return [
        Mix(tasks, previews, advised.models, tuple(chosen))
        for tasks in range(1, room.most_tasks + 1)
        for previews in range(1, min(tasks, room.most_previews) + 1)
        for chosen in itertools.product(*reads)
    ]


DEVICES = {
    "slow disk": (
        Device(cores=16, storages={"\\\\nas\\a\\": (2, 10.0)}),
        Mix(8, 2, reads=(("\\\\nas\\a\\", 8),)),
    ),
    "few cores": (Device(cores=4), Mix(6, 2)),
    "slow card": (Device(cores=16, card_sessions=1), Mix(8, 4)),
    "little card memory": (Device(cores=16, card_memory_previews=2), Mix(8, 2)),
    "too few tasks": (Device(cores=24), Mix(4, 2)),
    "a slow share beside a fast drive": (
        Device(cores=16, storages={"\\\\nas\\a\\": (2, 10.0), "D:\\": (8, 50.0)}),
        Mix(8, 2, reads=(("\\\\nas\\a\\", 4), ("D:\\", 4))),
    ),
}


@pytest.mark.parametrize("name", DEVICES)
async def test_the_mix_it_ends_on_is_within_five_percent_of_the_best_of_all(name: str) -> None:
    device, advised = DEVICES[name]
    room = Room(
        most_tasks=device.cores - 1 if device.cores > 4 else 3,
        most_previews=4,
        readers={storage: (1, 2, 4, 8) for storage, _ in advised.reads},
    )
    found = await mixes.search(
        advised,
        room,
        device.run,
        seconds=3600,
        clock=device.clock,
        sleep=device.sleep,
        ceilings={storage: serves * rate for storage, (serves, rate) in device.storages.items()},
    )
    best = max(device.score(one, advised) for one in every_mix(advised, room))
    ended = device.score(found.settled, advised)
    assert ended >= 0.95 * best, (name, found.settled, ended, best)
    assert all(one.full or one.unfit or one.score is not None for one in found.tried)


async def test_a_share_and_a_drive_each_keep_their_own_readers() -> None:
    device, advised = DEVICES["a slow share beside a fast drive"]
    room = Room(
        most_tasks=15, most_previews=4, readers={"\\\\nas\\a\\": (1, 2, 4, 8), "D:\\": (1, 2, 4, 8)}
    )
    found = await mixes.search(
        advised,
        room,
        device.run,
        seconds=3600,
        clock=device.clock,
        sleep=device.sleep,
        ceilings={"\\\\nas\\a\\": 20.0, "D:\\": 400.0},
    )
    reads = dict(found.settled.reads)
    assert reads["D:\\"] == 8, "the drive is read wider: the share does not hold it back"
    assert reads["\\\\nas\\a\\"] <= 4


async def test_the_advised_mix_says_what_was_full() -> None:
    device, advised = DEVICES["few cores"]
    found = await mixes.search(
        advised,
        Room(most_tasks=3, most_previews=2),
        device.run,
        seconds=3600,
        clock=device.clock,
        sleep=device.sleep,
    )
    assert resources.PROCESSOR in found.tried[0].full
    said = " ".join(found.said())
    assert "At 6 tasks Sift fell behind" in said and "the CPU was full" in said


async def test_a_typed_number_is_never_moved() -> None:
    device, advised = DEVICES["too few tasks"]
    room = Room(most_tasks=23, most_previews=4, typed=frozenset({"tasks"}))
    found = await mixes.search(
        advised, room, device.run, seconds=3600, clock=device.clock, sleep=device.sleep
    )
    assert found.settled.tasks == advised.tasks


async def test_a_mix_under_which_sift_falls_behind_is_not_counted() -> None:
    device, advised = DEVICES["little card memory"]
    room = Room(most_tasks=15, most_previews=4)
    found = await mixes.search(
        advised, room, device.run, seconds=3600, clock=device.clock, sleep=device.sleep
    )
    assert found.settled.previews <= 2
    assert any(one.unfit == mixes.FELL_BEHIND for one in found.tried)


async def test_the_search_keeps_to_its_time() -> None:
    device, advised = DEVICES["too few tasks"]
    found = await mixes.search(
        advised,
        Room(most_tasks=23, most_previews=4),
        device.run,
        seconds=100,
        clock=device.clock,
        sleep=device.sleep,
    )
    assert found.seconds <= 100 + mixes.MIX_READING_SECONDS


def test_only_a_step_that_could_decide_is_read() -> None:
    """More of a kind only where what it runs on had room; less only where it was full. The
    other steps read the same as the mix within the spread, so the search spends no time on them."""
    mix = Mix(6, 2, reads=(("\\\\nas\\a\\", 4),))
    share = storage_name("\\\\nas\\a\\")
    more_tasks, fewer_tasks = Mix(7, 2, reads=mix.reads), Mix(5, 2, reads=mix.reads)
    more_previews = Mix(6, 3, reads=mix.reads)
    wider = Mix(6, 2, reads=(("\\\\nas\\a\\", 8),))
    assert mixes.decisive(mix, more_tasks, full=())
    assert not mixes.decisive(mix, fewer_tasks, full=())
    assert mixes.decisive(mix, fewer_tasks, full=(resources.PROCESSOR,))
    assert not mixes.decisive(mix, more_tasks, full=(resources.PROCESSOR,))
    assert not mixes.decisive(mix, more_previews, full=(resources.CARD_ENCODER,))
    assert mixes.decisive(mix, more_previews, full=(resources.PROCESSOR,))
    assert mixes.decisive(mix, wider, full=(resources.PROCESSOR,))
    assert not mixes.decisive(mix, wider, full=(share,))


def test_no_step_where_nothing_can_move() -> None:
    """One task cannot go lower nor a single preview; a storage at a width never tried and one
    typed by a person stay as they are."""
    alone = Mix(1, 1, reads=(("s", 3), ("t", 1)))
    room = Room(
        most_tasks=1, most_previews=1, readers={"s": (1, 2, 4), "t": (1, 2)}, typed=frozenset({"t"})
    )
    assert mixes.steps(alone, room) == []
    typed = Room(most_tasks=8, most_previews=4, typed=frozenset({"tasks", "previews"}))
    assert mixes.steps(Mix(4, 2), typed) == []
    assert mixes._fewer(Mix(4, 2), typed) is None and mixes._fewer(Mix(1, 1), room) is None


def test_the_same_mix_decides_nothing_against_itself_and_counts_as_decisive() -> None:
    mix = Mix(4, 2, reads=(("s", 2),))
    assert mixes.decisive(mix, mix, ())


async def test_a_search_where_one_task_still_falls_behind_ends_where_it_started() -> None:
    ran: list[Mix] = []

    async def run(mix: Mix, _seconds: float) -> mixes.Ran:
        ran.append(mix)
        return {"encodes": 1.0}, 1.0, True, resources.Use(processor=99.0)

    advised = Mix(1, 1)
    found = await mixes.search(advised, Room(most_tasks=4, most_previews=1), run, seconds=60.0)
    assert (found.advised, found.settled, ran) == (advised, advised, [advised])
    assert found.tried[0].unfit == mixes.FELL_BEHIND and found.tried[0].full == (
        resources.PROCESSOR,
    )
    assert found.said() == [f"Even at 1 tasks, {mixes.FELL_BEHIND}."]
    assert mixes.Search(advised, advised).said() == []


def test_a_search_that_kept_the_advice_and_tried_nothing_else_says_nothing_was_full() -> None:
    advised = Mix(4, 2)
    kept = mixes.Tried(advised, "", 1.0, kept=True)
    assert mixes.Search(advised, advised, (kept,)).said() == [
        "Nothing was fully used while Sift tested the suggested numbers together."
    ]
    unscored = mixes.Tried(advised, "", kept=True)
    assert mixes.Search(advised, advised, (unscored,)).said() == []
