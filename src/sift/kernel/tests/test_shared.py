# SPDX-License-Identifier: AGPL-3.0-or-later
"""Frames and prepared inputs cross between processes by a block's name, and every block is let go.

A block is gone when nobody holds it: opening it by name then fails. Each path that can drop a
block (released by its holder, a step that fails, a worker that dies or overruns, a stop, a holder
that forgets) is shown to leave nothing behind.
"""

from __future__ import annotations

import ctypes
import gc
import os
import time
import weakref
from collections.abc import Iterator
from multiprocessing import shared_memory
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session, shared, steps
from sift.kernel.ml.child import ChildRunner, ChildStopped
from sift.kernel.ml.runtime import DeviceUnavailable, StepFailed
from sift.kernel.ml.shared import SharedArray, SharedBlock, place
from sift.kernel.ml.steps import Step, StepPool
from sift.kernel.ml.weights import WeightStore
from sift.kernel.tests.test_child import _example_model, machine
from sift.testing.eventually import EVENTUALLY_SECONDS

PROBE = "sift.kernel.tests.steps_probe"
SHARES = Step(PROBE, "shares")
SUMS = Step(PROBE, "sums")
FAILS = Step(PROBE, "shares_then_fails")


@pytest.fixture(autouse=True)
def runtime_in_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "_RUNNING", weakref.WeakSet())


@pytest.fixture
def pool() -> Iterator[StepPool]:
    made = StepPool(1)
    try:
        yield made
    finally:
        made.stop()


@pytest.fixture
def store(settings: Any) -> WeightStore:
    return WeightStore(settings, "probe")


def gone(name: str) -> bool:
    """Whether nobody holds the block any more."""
    try:
        memory = shared_memory.SharedMemory(name=name, track=False)
    except FileNotFoundError:
        return True
    memory.close()
    return False


def eventually_gone(name: str) -> bool:
    deadline = time.monotonic() + EVENTUALLY_SECONDS
    while not gone(name):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def handles() -> int:
    """This process's open handles (Windows), or its open descriptors elsewhere."""
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        count = ctypes.c_ulong()
        assert kernel32.GetProcessHandleCount(
            ctypes.c_void_p(kernel32.GetCurrentProcess()), ctypes.byref(count)
        )
        return count.value
    return len(list(Path("/proc/self/fd").iterdir()))


# --- one block, several asks ----------------------------------------------------------------------


def test_a_placed_block_is_the_callers_until_its_context_ends() -> None:
    frame = np.arange(12, dtype=np.uint8).reshape(3, 4)
    with place(frame) as block:
        name = block.described.name
        assert block.shape == (3, 4)
        assert block.dtype == np.uint8
        np.testing.assert_array_equal(block.array, frame)
        assert steps.run_here(Step(PROBE, "where"), block, {})["seen"].sum() == frame.sum()
        assert not gone(name)
    assert block.released
    # Kept for the next frame, then let go with the rest.
    assert not gone(name)
    shared.empty_kept()
    assert gone(name)
    with pytest.raises(ValueError, match="released"):
        block.array  # noqa: B018 (the property is the check)
    block.release()  # a second release is nothing


def test_a_block_dropped_without_release_is_let_go() -> None:
    block = SharedBlock.create(np.ones(8))
    name = block.described.name
    del block
    gc.collect()
    assert gone(name)


def test_a_block_with_a_view_still_held_goes_when_the_view_does() -> None:
    block = SharedBlock.create(np.ones(8))
    name = block.described.name
    view = block.array
    block.release()
    assert view.sum() == 8
    del view
    gc.collect()
    assert gone(name)


def test_two_thousand_blocks_leave_no_handle_behind() -> None:
    frame = np.ones((64, 64, 3), dtype=np.uint8)
    for _ in range(50):
        with place(frame):
            pass
    before = handles()
    names = []
    for _ in range(2000):
        with place(frame) as block:
            names.append(block.described.name)
            steps.run_here(SHARES, block, {})["blob"].release()
    gc.collect()
    assert handles() - before < 20
    assert len(set(names)) == 1, "a frame of the same size did not reuse the kept block"
    shared.empty_kept()
    assert gone(names[0])
    before = handles()
    for _ in range(2000):
        with SharedBlock.create(frame) as block:
            steps.run_here(SHARES, block, {})["blob"].release()
    gc.collect()
    assert handles() - before < 20
    assert gone(block.described.name)
    assert shared.unclaimed() == []


def test_a_kept_block_is_used_again_only_near_its_size_and_never_while_looked_at() -> None:
    shared.empty_kept()
    with place(np.ones(100_000, dtype=np.uint8)) as first:
        pass
    with place(np.ones(90_000, dtype=np.uint8)) as near:
        assert near.described.name == first.described.name
        held = near.array
    # Still looked at: not kept, and let go when the view goes.
    with place(np.ones(90_000, dtype=np.uint8)) as other:
        assert other.described.name != first.described.name
    assert len(held) == 90_000
    with place(np.ones(10_000, dtype=np.uint8)) as small:
        assert small.described.name != other.described.name
    del held
    gc.collect()
    assert gone(first.described.name)
    shared.empty_kept()
    assert gone(other.described.name)
    assert gone(small.described.name)


def test_no_more_than_the_kept_bytes_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    shared.empty_kept()
    monkeypatch.setattr(shared, "KEPT_BYTES", 10_000)
    with (
        place(np.ones(8000, dtype=np.uint8)) as first,
        place(np.ones(8000, dtype=np.uint8)) as second,
    ):
        pass
    assert not gone(second.described.name) or not gone(first.described.name)
    assert gone(first.described.name) or gone(second.described.name)
    shared.empty_kept()


# --- across processes -------------------------------------------------------------------------------


@pytest.mark.integration
async def test_one_placed_frame_serves_a_step_a_model_run_and_another_step(
    pool: StepPool, store: WeightStore
) -> None:
    weight = await _example_model(store)
    model = ChildRunner(store, machine(), device="cpu", feature="Probe")
    frame = np.arange(6, dtype=np.float32).reshape(3, 2)
    constant = np.arange(1, 7, dtype=np.float32).reshape(3, 2)
    try:
        loaded = model.load(weight)
        with place(frame) as block:
            # A step's answer left in a block the server only names...
            answer = pool.run(SHARES, block, {})
            doubled = answer["blob"]
            assert isinstance(doubled, SharedBlock)
            np.testing.assert_array_equal(doubled.array, frame * 2)
            # ...run by the model process, which maps it...
            np.testing.assert_array_equal(model.run(loaded, doubled)[0], frame * 2 * constant)
            # ...and the model's answer handed to the next step the same way.
            (out,) = model.run_shared(loaded, doubled)
            summed = pool.run(SUMS, block, {"blob": out})
            assert summed["blob"] == float((frame * 2 * constant).sum())
            assert summed["picture"] == float(frame.sum())
            # The placed frame went into the model process too, by name.
            np.testing.assert_array_equal(model.run(loaded, block)[0], frame * constant)
            names = [doubled.described.name, out.described.name]
            assert not any(gone(name) for name in names), "a block went while still held"
            doubled.release()
            out.release()
            assert all(eventually_gone(name) for name in names)
        shared.empty_kept()
        assert gone(block.described.name)
    finally:
        model.unload()


@pytest.mark.integration
def test_no_frame_or_blob_crosses_a_pipe_as_bytes(
    pool: StepPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    counted = [0]

    class Counting:
        def __init__(self, pipe: Any) -> None:
            self.pipe = pipe

        def write(self, data: Any) -> Any:
            counted[0] += memoryview(data).nbytes
            return self.pipe.write(data)

        def read(self, length: int) -> bytes:
            got: bytes = self.pipe.read(length)
            counted[0] += len(got)
            return got

        def flush(self) -> None:
            self.pipe.flush()

    sending, receiving = ml_child.send, ml_child.receive
    monkeypatch.setattr(
        ml_child, "send", lambda pipe, frame: sending(cast(Any, Counting(pipe)), frame)
    )
    monkeypatch.setattr(ml_child, "receive", lambda pipe: receiving(cast(Any, Counting(pipe))))
    monkeypatch.setattr(
        steps, "send", lambda pipe, frame: sending(cast(Any, Counting(pipe)), frame)
    )
    frame = np.ones((720, 1280, 3), dtype=np.uint8)
    pool.run(SUMS, None, {"blob": 1})  # the worker is up; its hello is not counted
    counted[0] = 0
    with place(frame) as block:
        answer = pool.run(SHARES, block, {})
        blob = answer["blob"]
        summed = pool.run(SUMS, block, {"blob": blob})
        steps.release_all(answer)
    assert summed["blob"] == frame.size * 2
    assert counted[0] < 8192, f"{counted[0]} bytes crossed for a {frame.nbytes} byte frame"

    # The same asks with the frame as bytes are what the count is there to catch.
    counted[0] = 0
    pool.run(SUMS, None, {"blob": frame})
    assert counted[0] > frame.nbytes


# --- every way a block can be dropped -------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.parametrize(("how", "raised"), [("raise", StepFailed), ("die", ChildStopped)])
def test_a_block_shared_by_a_step_that_fails_is_let_go(
    pool: StepPool, tmp_path: Path, how: str, raised: type[Exception]
) -> None:
    mark = tmp_path / "name"
    with pytest.raises(raised):
        pool.run(FAILS, None, {"mark": str(mark), "how": how})
    assert eventually_gone(mark.read_text())


@pytest.mark.integration
def test_a_block_shared_by_a_step_past_its_deadline_is_let_go(
    pool: StepPool, tmp_path: Path
) -> None:
    mark = tmp_path / "name"
    with pytest.raises(DeviceUnavailable, match="longer than"):
        pool.run(FAILS, None, {"mark": str(mark), "how": "sleep"}, timeout=3)
    assert eventually_gone(mark.read_text())


@pytest.mark.integration
def test_an_answer_naming_a_block_that_is_gone_is_said(pool: StepPool) -> None:
    with pytest.raises(StepFailed) as failed:
        pool.run(Step(PROBE, "shares_a_name_that_is_gone"), None, {})
    assert failed.value.kind == "FileNotFoundError"
    assert pool.run(SUMS, None, {"blob": 2})["blob"] == 2


@pytest.mark.integration
def test_a_claimed_block_outlives_a_stop_and_the_worker_and_goes_when_released(
    pool: StepPool,
) -> None:
    blob = pool.run(SHARES, steps.picture_frame(np.ones(4)), {})["blob"]
    pool.stop()
    np.testing.assert_array_equal(blob.array, np.full(4, 2.0, np.float32))
    name = blob.described.name
    blob.release()
    assert gone(name)


@pytest.mark.integration
async def test_a_block_outlives_a_model_process_that_dies_and_goes_when_released(
    store: WeightStore,
) -> None:
    weight = await _example_model(store)
    model = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        loaded = model.load(weight)
        with place(np.ones((3, 2), dtype=np.float32)) as block:
            (out,) = model.run_shared(loaded, block)
            assert model._child is not None
            model._child.kill()
            model._child.wait(timeout=30)
            with pytest.raises(DeviceUnavailable):
                model.run(loaded, block)
            np.testing.assert_array_equal(
                out.array, np.arange(1, 7, dtype=np.float32).reshape(3, 2)
            )
            out.release()
            assert gone(out.described.name)
        shared.empty_kept()
        assert gone(block.described.name)
    finally:
        model.unload()


def test_a_word_for_a_block_that_is_not_held_is_nothing() -> None:
    shared.claimed(["sift-not-held"])
    shared.forget(["sift-not-held"])
    steps.let_go({"names": ["sift-not-held"], "claimed": True})
    assert shared.blocks_in({"a": [SharedArray("n", "<f4", (1,))], "b": 1}) == [
        SharedArray("n", "<f4", (1,))
    ]
    assert SharedArray("n", "<f4", (2, 3)).nbytes == 24


def test_a_block_that_cannot_be_opened_releases_those_already_opened() -> None:
    with place(np.ones(2)) as block:
        before = handles()
        with pytest.raises(FileNotFoundError):
            shared.opened([block.described, SharedArray("sift-no-such-block", "<f4", (1,))])
        gc.collect()
        assert handles() <= before


def test_the_model_process_is_put_behind_only_after_its_first_answer(
    monkeypatch: pytest.MonkeyPatch, store: WeightStore
) -> None:
    """Its first ask reads the runtime and the model; at the lowest disk priority on a busy
    machine that took minutes, so the priority drops once it has answered."""
    asides: list[int] = []
    monkeypatch.setattr(ml_child, "step_aside", lambda child: asides.append(child.pid))
    model = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        model._start()
        assert asides == [], "put behind before the runtime was read"
        assert model.devices() is not None
        assert asides == [model._child.pid]  # type: ignore[union-attr]
        model.devices()
        assert len(asides) == 1
    finally:
        model.unload()


def test_an_unclaimed_block_is_removed_when_its_asker_says_so() -> None:
    described = shared.share(np.ones(3))
    assert shared.unclaimed() == [described.name]
    shared.forget([described.name])
    assert shared.unclaimed() == []
    assert gone(described.name)


def test_every_block_in_an_answer_is_released_at_once() -> None:
    answer = steps.run_here(SHARES, steps.picture_frame(np.ones(2)), {})
    held = {"blob": answer["blob"], "more": [SharedBlock.create(np.ones(1))], "n": 1}
    names = [one.described.name for one in shared.blocks_in(held)]
    steps.release_all(held)
    assert all(gone(name) for name in names)
    steps.release_all({"plain": SharedArray("n", "<f4", (1,))})


def test_a_block_shared_by_a_step_that_fails_in_this_process_is_let_go(tmp_path: Path) -> None:
    mark = tmp_path / "name"
    with pytest.raises(StepFailed, match="after sharing"):
        steps.run_here(FAILS, None, {"mark": str(mark), "how": "raise"})
    assert shared.unclaimed() == []
    assert gone(mark.read_text())


def test_a_block_the_asker_did_not_open_is_removed_by_its_word() -> None:
    described = shared.share(np.ones(3))
    steps.let_go({"names": [described.name], "claimed": False})
    assert shared.unclaimed() == []
    assert gone(described.name)
