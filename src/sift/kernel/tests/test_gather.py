# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pictures from many files read together (`ml.gather`).

**Nothing waits for more.** A lone picture is read at once; a group only forms from what queued
while the model was busy. **Each answer goes back to its own file**, and one bad picture fails its
own file only. **A stopped job takes its pictures out**, and a long video holds one group at most.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

import pytest

from sift.kernel.jobs import time_left
from sift.kernel.ml.gather import GROUP, Gatherer
from sift.kernel.ml.runtime import DeviceUnavailable, OutOfMemory
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS


class Model:
    """Answers each picture with itself doubled; the first run can be held until released."""

    def __init__(self, *, size: int = GROUP, hold_first: bool = False) -> None:
        self.size = size
        self.runs: list[list[Any]] = []
        self.release = threading.Event()
        self.started = threading.Event()
        if not hold_first:
            self.release.set()

    def run(self, pictures: list[Any]) -> list[Any]:
        self.runs.append(list(pictures))
        self.started.set()
        self.release.wait(HELD_SECONDS)
        if any(picture == "bad" for picture in pictures):
            raise ValueError("a picture for this model has to be in colour")
        if any(picture == "lost" for picture in pictures):
            raise DeviceUnavailable("the card stopped answering")
        return [picture * 2 for picture in pictures]


async def _busy(model: Model, gatherer: Gatherer) -> asyncio.Task[list[Any]]:
    """The model held on a first file's run, so what comes next queues."""
    first = asyncio.create_task(gatherer.ask(["first"]))
    await asyncio.to_thread(model.started.wait, EVENTUALLY_SECONDS)
    return first


async def test_a_lone_picture_is_read_at_once_and_alone() -> None:
    model = Model()
    gatherer = Gatherer(model.run, lambda: model.size)

    assert await gatherer.ask(["a"]) == ["aa"]
    assert model.runs == [["a"]]


async def test_pictures_queued_while_the_model_is_busy_go_in_one_run_and_back_to_their_files() -> (
    None
):
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    asked = [gatherer.ask(["b"]), gatherer.ask(["c", "d"]), gatherer.ask(["e", "f", "g"])]
    tasks = [asyncio.create_task(one) for one in asked]
    await asyncio.sleep(0)
    model.release.set()

    assert await first == ["firstfirst"]
    assert [await task for task in tasks] == [["bb"], ["cc", "dd"], ["ee", "ff", "gg"]]
    assert model.runs == [["first"], ["b", "c", "d", "e", "f", "g"]]


async def test_every_job_of_a_shared_run_is_told_what_made_it() -> None:
    """The run goes under one job's context, whichever file asked first."""

    def run(pictures: list[Any]) -> list[Any]:
        time_left.made_with("a-model@nvidiax8")
        return pictures

    gatherer = Gatherer(run, lambda: 8)

    async def job(picture: int) -> set[str]:
        made: set[str] = set()
        time_left.MADE_WITH.set(made)
        await gatherer.ask([picture])
        return made

    told = await asyncio.gather(*(job(n) for n in range(4)))
    assert told == [{"a-model@nvidiax8"}] * 4


async def test_a_group_holds_whole_files_up_to_its_size() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    tasks = [asyncio.create_task(gatherer.ask([n] * 3)) for n in ("x", "y", "z")]
    await asyncio.sleep(0)
    model.release.set()
    await first
    await asyncio.gather(*tasks)

    assert [len(run) for run in model.runs] == [1, 6, 3]


async def test_one_bad_picture_fails_its_own_file_and_the_others_are_read() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    good = asyncio.create_task(gatherer.ask(["g", "h"]))
    bad = asyncio.create_task(gatherer.ask(["i", "bad"]))
    other = asyncio.create_task(gatherer.ask(["j"]))
    await asyncio.sleep(0)
    model.release.set()
    await first

    assert await good == ["gg", "hh"]
    with pytest.raises(ValueError, match="in colour"):
        await bad
    assert await other == ["jj"]


async def test_a_lost_card_fails_every_file_of_its_group() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    tasks = [asyncio.create_task(gatherer.ask(one)) for one in (["k"], ["lost"])]
    await asyncio.sleep(0)
    model.release.set()
    await first

    for task in tasks:
        with pytest.raises(DeviceUnavailable):
            await task
    assert len(model.runs) == 2, "a lost card is not asked again file by file"


async def test_a_stopped_job_takes_its_pictures_out_of_the_queue() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    stopped = asyncio.create_task(gatherer.ask(["m", "n"]))
    kept = asyncio.create_task(gatherer.ask(["o"]))
    await asyncio.sleep(0)
    stopped.cancel()
    await asyncio.sleep(0)
    model.release.set()
    await first

    assert await kept == ["oo"]
    assert stopped.cancelled()
    assert model.runs == [["first"], ["o"]]


async def test_a_long_video_holds_one_group_in_the_queue_at_most() -> None:
    model = Model()
    gatherer = Gatherer(model.run, lambda: model.size)
    queued: list[int] = []
    original = gatherer._take

    def take() -> Any:
        queued.append(sum(len(one.pictures) for one in gatherer._queue))
        return original()

    gatherer._take = take  # type: ignore[method-assign]
    frames = [f"f{n}" for n in range(20)]

    assert await gatherer.ask(frames) == [frame * 2 for frame in frames]
    assert [len(run) for run in model.runs] == [8, 8, 4]
    assert max(queued) <= GROUP


class Cramped(Model):
    """A card with room for `room` pictures in one run, refusing more for memory."""

    def __init__(self, room: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.room = room

    def run(self, pictures: list[Any]) -> list[Any]:
        if len(pictures) > self.room:
            self.runs.append(list(pictures))
            self.started.set()
            self.release.wait(HELD_SECONDS)
            raise OutOfMemory(f"no memory for {len(pictures)} rows")
        return super().run(pictures)


async def test_a_group_refused_for_memory_is_read_again_smaller_and_no_file_fails() -> None:
    model = Cramped(room=3, hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    files = [["a", "b"], ["c", "d"], ["e", "f", "g"]]
    tasks = [asyncio.create_task(gatherer.ask(one)) for one in files]
    await asyncio.sleep(0)
    model.release.set()
    await first

    assert [await task for task in tasks] == [[x * 2 for x in one] for one in files]
    assert gatherer.most() == 3, "halved for the rest of the process, from the 7 refused"
    assert await gatherer.ask(["h", "i", "j", "k", "l"]) == ["hh", "ii", "jj", "kk", "ll"]
    assert [len(run) for run in model.runs][-2:] == [3, 2]


async def test_one_picture_refused_for_memory_fails_its_file() -> None:
    model = Cramped(room=0)
    gatherer = Gatherer(model.run, lambda: model.size)

    with pytest.raises(OutOfMemory):
        await gatherer.ask(["a", "b"])
    assert gatherer.most() == 1


async def test_on_the_processor_every_picture_is_its_own_run() -> None:
    model = Model(size=1, hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)

    tasks = [asyncio.create_task(gatherer.ask(one)) for one in (["p", "q"], ["r"])]
    await asyncio.sleep(0)
    model.release.set()
    await first

    assert [await task for task in tasks] == [["pp", "qq"], ["rr"]]
    assert sorted(map(tuple, model.runs)) == [("first",), ("p",), ("q",), ("r",)]


async def test_a_file_stopped_while_its_run_is_under_way_is_answered_nothing() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    alone = asyncio.create_task(gatherer.ask(["first"]))
    await asyncio.to_thread(model.started.wait, EVENTUALLY_SECONDS)
    alone.cancel()
    await asyncio.sleep(0)
    model.release.set()
    assert gatherer._draining is not None
    await gatherer._draining

    assert alone.cancelled()
    assert model.runs == [["first"]], "the run under way finished, unread"
    assert await gatherer.ask(["next"]) == ["nextnext"]


async def test_a_file_stopped_while_its_run_fails_is_left_alone() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    alone = asyncio.create_task(gatherer.ask(["lost"]))
    await asyncio.to_thread(model.started.wait, EVENTUALLY_SECONDS)
    alone.cancel()
    await asyncio.sleep(0)
    model.release.set()
    assert gatherer._draining is not None
    await gatherer._draining

    assert alone.cancelled()
    assert await gatherer.ask(["after"]) == ["afterafter"]


async def test_a_file_stopped_while_its_group_is_read_takes_no_answer_from_it() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    stopped = asyncio.create_task(gatherer.ask(["a"]))
    kept = asyncio.create_task(gatherer.ask(["b"]))
    await asyncio.to_thread(model.started.wait, EVENTUALLY_SECONDS)
    stopped.cancel()
    await asyncio.sleep(0)
    model.release.set()

    assert await kept == ["bb"]
    assert stopped.cancelled()
    assert model.runs == [["a", "b"]], "one run for both, its first answer dropped"


class HeldApart(Model):
    """Holds the first file read on its own, after its group failed."""

    def __init__(self) -> None:
        super().__init__()
        self.apart = threading.Event()
        self.reading_apart = threading.Event()

    def run(self, pictures: list[Any]) -> list[Any]:
        if len(self.runs) == 1:
            self.reading_apart.set()
            self.apart.wait(EVENTUALLY_SECONDS)
        return super().run(pictures)


async def test_a_file_stopped_while_its_failed_group_is_read_apart_is_not_read() -> None:
    model = HeldApart()
    gatherer = Gatherer(model.run, lambda: model.size)
    kept = asyncio.create_task(gatherer.ask(["p"]))
    stopped = asyncio.create_task(gatherer.ask(["bad"]))
    await asyncio.to_thread(model.reading_apart.wait, EVENTUALLY_SECONDS)
    stopped.cancel()
    await asyncio.sleep(0)
    model.apart.set()

    assert await kept == ["pp"]
    assert gatherer._draining is not None
    await gatherer._draining
    assert stopped.cancelled()
    assert model.runs == [["p", "bad"], ["p"]], "the stopped file was not read on its own"


async def test_a_queue_stopped_from_outside_fails_every_file_still_waiting() -> None:
    model = Model(hold_first=True)
    gatherer = Gatherer(model.run, lambda: model.size)
    first = await _busy(model, gatherer)
    waiting = asyncio.create_task(gatherer.ask(["w"]))
    await asyncio.sleep(0)
    draining = gatherer._draining
    assert draining is not None
    draining.cancel()
    try:
        for task in (first, waiting):
            with pytest.raises(DeviceUnavailable, match="queue stopped"):
                await task
        assert draining.cancelled()
        assert not gatherer._queue
    finally:
        model.release.set()
    assert await gatherer.ask(["x"]) == ["xx"], "the next ask starts the queue again"
