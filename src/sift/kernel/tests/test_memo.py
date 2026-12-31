# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer memo: kept under the mark it was computed at, bounded by count."""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.memo import MarkedMemo, PacedAnswer

pytestmark = pytest.mark.unit


class _Counting:
    """Something to compute, which remembers how often it was asked."""

    def __init__(self) -> None:
        self.asked = 0

    async def __call__(self) -> int:
        self.asked += 1
        return self.asked


async def test_the_same_key_under_the_same_mark_is_answered_from_memory() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Counting()

    first = await memo.get("facets", "m1", compute)
    second = await memo.get("facets", "m1", compute)

    assert (first, second) == (1, 1)
    assert compute.asked == 1


async def test_a_moved_mark_is_a_different_library_and_is_computed_again() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Counting()

    await memo.get("facets", "m1", compute)
    again = await memo.get("facets", "m2", compute)

    assert again == 2


async def test_with_no_mark_nothing_is_kept() -> None:
    """Nothing is announcing, so nothing could ever say the answer went stale."""
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Counting()

    await memo.get("facets", None, compute)
    await memo.get("facets", None, compute)

    assert compute.asked == 2


async def test_the_oldest_answer_goes_when_more_are_kept_than_the_bound() -> None:
    """Bounded by count, and the count is what was least recently asked for."""
    memo: MarkedMemo[int] = MarkedMemo(kept=2)
    compute = _Counting()

    await memo.get("a", "m1", compute)
    await memo.get("b", "m1", compute)
    await memo.get("a", "m1", compute)  # asked again, so `b` is now the oldest
    await memo.get("c", "m1", compute)

    assert compute.asked == 3
    assert await memo.get("a", "m1", compute) == 1, "the answer asked for again was kept"
    assert await memo.get("b", "m1", compute) == 4, "the one nobody asked for again was not"


class _Slow:
    """A computation that waits to be let go, counting how often it started."""

    def __init__(self, *, fails: bool = False) -> None:
        self.started = 0
        self.go = asyncio.Event()
        self._fails = fails

    async def __call__(self) -> int:
        self.started += 1
        await self.go.wait()
        if self._fails:
            raise RuntimeError("the read failed")
        return self.started


async def test_askers_of_one_key_at_one_mark_share_the_one_computation() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Slow()

    askers = [asyncio.ensure_future(memo.get("words", "m1", compute)) for _ in range(3)]
    await asyncio.sleep(0)
    compute.go.set()

    assert await asyncio.gather(*askers) == [1, 1, 1]
    assert compute.started == 1
    assert await memo.get("words", "m1", compute) == 1


async def test_an_asker_who_leaves_does_not_take_the_answer_from_the_rest() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Slow()

    first = asyncio.ensure_future(memo.get("words", "m1", compute))
    second = asyncio.ensure_future(memo.get("words", "m1", compute))
    await asyncio.sleep(0)
    first.cancel()
    compute.go.set()

    assert await second == 1
    assert compute.started == 1


async def test_an_answer_read_across_a_forget_is_not_kept() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Slow()

    asker = asyncio.ensure_future(memo.get("words", "m1", compute))
    await asyncio.sleep(0)
    memo.forget()
    compute.go.set()

    assert await asker == 1
    again = _Counting()
    await memo.get("words", "m1", again)
    assert again.asked == 1


async def test_a_computation_that_fails_is_told_to_every_asker_and_not_kept() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    failing = _Slow(fails=True)

    askers = [asyncio.ensure_future(memo.get("words", "m1", failing)) for _ in range(2)]
    await asyncio.sleep(0)
    failing.go.set()
    for asker in askers:
        with pytest.raises(RuntimeError):
            await asker

    again = _Counting()
    await memo.get("words", "m1", again)
    assert again.asked == 1


async def test_forgetting_throws_every_answer_away() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    compute = _Counting()
    await memo.get("facets", "m1", compute)

    memo.forget()

    assert await memo.get("facets", "m1", compute) == 2


class _Clock:
    """A clock a test moves by hand."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


async def test_a_paced_answer_is_kept_for_its_time_and_then_counted_again() -> None:
    clock, compute = _Clock(), _Counting()
    paced = PacedAnswer(compute, fresh_for=5.0, clock=clock)

    assert await paced.get() == 1
    clock.now += 4.9
    assert await paced.get() == 1, "kept within its time"
    clock.now += 0.2
    assert await paced.get() == 2, "counted again after it"


async def test_a_paced_answer_that_cost_more_is_kept_ten_times_as_long() -> None:
    clock = _Clock()
    asked = 0

    async def slow() -> int:
        nonlocal asked
        asked += 1
        clock.now += 2.0
        return asked

    paced = PacedAnswer(slow, fresh_for=5.0, clock=clock)
    await paced.get()
    clock.now += 19.0

    assert await paced.get() == 1
    clock.now += 2.0
    assert await paced.get() == 2


async def test_askers_at_the_same_moment_share_one_count() -> None:
    asked = 0

    async def compute() -> int:
        nonlocal asked
        asked += 1
        await asyncio.sleep(0)
        return asked

    paced = PacedAnswer(compute)

    answers = await asyncio.gather(paced.get(), paced.get(), paced.get())

    assert list(answers) == [1, 1, 1]
    assert asked == 1


async def test_the_last_asker_to_leave_stops_the_computation() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    ended: list[str] = []

    async def compute() -> int:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            ended.append("stopped")
            raise
        return 1

    first = asyncio.ensure_future(memo.get("facets", "m1", compute))
    second = asyncio.ensure_future(memo.get("facets", "m1", compute))
    await asyncio.sleep(0)
    first.cancel()
    await asyncio.wait({first})
    assert ended == [], "the one still waiting lost its answer"

    second.cancel()
    await asyncio.wait({second})
    await asyncio.sleep(0)

    assert ended == ["stopped"]


async def test_an_asker_who_comes_as_the_last_one_leaves_starts_one_of_its_own() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    slow = _Slow()
    gone = asyncio.ensure_future(memo.get("facets", "m1", slow))
    await asyncio.sleep(0)
    gone.cancel()
    comes = asyncio.ensure_future(memo.get("facets", "m1", slow))
    await asyncio.wait({gone})
    slow.go.set()

    assert await comes == 2


async def test_an_asker_who_leaves_after_a_forget_takes_nothing_from_the_next() -> None:
    memo: MarkedMemo[int] = MarkedMemo()
    slow = _Slow()
    leaves = asyncio.ensure_future(memo.get("facets", "m1", slow))
    await asyncio.sleep(0)
    memo.forget()
    stays = asyncio.ensure_future(memo.get("facets", "m1", slow))
    await asyncio.sleep(0)
    leaves.cancel()
    await asyncio.wait({leaves})
    joins = asyncio.ensure_future(memo.get("facets", "m1", slow))
    await asyncio.sleep(0)
    slow.go.set()

    assert await stays == await joins == 2, "the one that stayed is still the one asked for"
