# SPDX-License-Identifier: AGPL-3.0-or-later
"""Preparation steps run in a process other than the backend's, and nothing waits on one for ever.

The steps the tests ask for are in `steps_probe`, imported by name in the worker as a feature's
would be. Each says which process it ran in, so "it ran elsewhere" is a fact read from the step
itself rather than inferred from the plumbing.
"""

from __future__ import annotations

import asyncio
import dataclasses
import io
import os
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel import foreground
from sift.kernel import subprocess as sift_subprocess
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session, steps, worker
from sift.kernel.ml.child import ChildRunner, ChildStopped, receive, send
from sift.kernel.ml.runtime import DeviceUnavailable, Runner, StepFailed
from sift.kernel.ml.steps import Step, StepPool, picture_file, picture_frame
from sift.kernel.ml.weights import WeightError, WeightStore
from sift.kernel.tests.test_child import _example_model, machine
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until

PROBE = "sift.kernel.tests.steps_probe"
WHERE = Step(PROBE, "where")
DOUBLED = Step(PROBE, "doubled")
ASLEEP = Step(PROBE, "asleep")
REFUSES = Step(PROBE, "refuses")


@pytest.fixture
def pool() -> Iterator[StepPool]:
    made = StepPool(2)
    try:
        yield made
    finally:
        made.stop()


@pytest.fixture(autouse=True)
def runtime_in_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "_RUNNING", weakref.WeakSet())


def frame() -> np.ndarray:
    return np.arange(24, dtype=np.uint8).reshape(2, 4, 3)


# --- where a step runs ------------------------------------------------------------------------


@pytest.mark.integration
def test_a_pooled_step_runs_in_another_process_and_sees_the_frame_once(
    pool: StepPool, tmp_path: Path
) -> None:
    answer = pool.run(WHERE, picture_frame(frame()), {"layout": [["top", 0, 1]]})
    assert answer["pid"] != os.getpid(), "the step ran in the backend's own process"
    np.testing.assert_array_equal(answer["seen"], frame())
    assert answer["params"] == {"layout": [["top", 0, 1]]}

    still = tmp_path / "still.txt"
    still.write_text("pixels")
    assert pool.run(WHERE, picture_file(still), {})["seen"] == "pixels"
    assert pool.run(WHERE, None, {})["seen"] is None
    # One worker answered all three: started once, kept.
    assert pool.running() == 1


@pytest.mark.integration
async def test_a_step_in_the_model_process_prepares_and_infers_in_one_ask(
    store: WeightStore,
) -> None:
    weight = await _example_model(store)
    picture = np.arange(6, dtype=np.float32).reshape(3, 2)
    here = Runner(store, machine(), device="cpu")
    expected = here.step(DOUBLED, picture_frame(picture), {"weight": weight})

    model = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        answer = model.step(DOUBLED, picture_frame(picture), {"weight": weight})
        assert answer["pid"] != os.getpid()
        assert answer["pid"] != expected["pid"]
        np.testing.assert_array_equal(answer["out"], expected["out"])
        # A step's own failure is said and the model process stays.
        alive = model._child
        with pytest.raises(StepFailed, match="not this one") as failed:
            model.step(REFUSES, None, {})
        assert failed.value.kind == "ValueError"
        assert model._child is alive
        # A model that is not installed is the runtime's refusal, as from `run`.
        missing = dataclasses.replace(weight, id="example.absent")
        with pytest.raises(WeightError):
            model.step(DOUBLED, picture_frame(picture), {"weight": missing})
        # A device held against refuses before asking.
        model._lost_at = time.monotonic()
        model._lost_why = "held"
        with pytest.raises(DeviceUnavailable, match="held"):
            model.step(WHERE, None, {})
    finally:
        model.unload()


@pytest.fixture
def store(settings: Any) -> WeightStore:
    return WeightStore(settings, "probe")


# --- the backend is never held by a step --------------------------------------------------------


@pytest.mark.integration
async def test_a_step_under_way_holds_up_neither_the_loop_nor_another_thread(
    pool: StepPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The step is handed on only once the loop has turned and another thread has run, so one that
    held up either would never end."""
    asked, let_go = threading.Event(), threading.Event()
    ask = steps._Worker.ask

    def held(worker: Any, frame: dict[str, Any], timeout: float) -> dict[str, Any] | None:
        reply = ask(worker, frame, timeout)
        if frame["op"] == "step":
            asked.set()
            let_go.wait(HELD_SECONDS)
        return reply

    monkeypatch.setattr(steps._Worker, "ask", held)
    step = asyncio.create_task(asyncio.to_thread(pool.run, WHERE, None, {}))
    try:
        await until(asked.is_set, "the step under way")
        assert not step.done()
        assert pool.running() == 1
    finally:
        other = threading.Thread(target=let_go.set)
        other.start()
    answer = await step
    other.join()
    assert answer["pid"] != os.getpid()


# --- failure, deadlines and the end ---------------------------------------------------------------


@pytest.mark.integration
def test_a_step_that_raises_is_said_and_the_worker_stays(pool: StepPool) -> None:
    first = pool.run(WHERE, None, {})["pid"]
    with pytest.raises(StepFailed, match="not this one") as failed:
        pool.run(REFUSES, None, {})
    assert failed.value.kind == "ValueError"
    with pytest.raises(StepFailed) as nonsense:
        pool.run(Step(PROBE, "answers_nonsense"), None, {})
    assert nonsense.value.kind == "TypeError"
    with pytest.raises(StepFailed) as absent:
        pool.run(Step("sift.kernel.tests.no_such_module", "where"), None, {})
    assert absent.value.kind == "ModuleNotFoundError"
    with pytest.raises(StepFailed, match="not a function"):
        pool.run(Step(PROBE, "not_a_function"), None, {})
    with pytest.raises(StepFailed, match="NoModel"):
        pool.run(DOUBLED, picture_frame(frame()), {"weight": None})
    assert pool.run(WHERE, None, {})["pid"] == first


@pytest.mark.integration
def test_a_worker_that_dies_is_replaced_and_the_step_tried_once_more(
    pool: StepPool, tmp_path: Path
) -> None:
    first = pool.run(WHERE, None, {})["pid"]
    answer = pool.run(Step(PROBE, "dies_once"), None, {"mark": str(tmp_path / "mark")})
    assert answer["pid"] != first
    with pytest.raises(ChildStopped, match="code 9"):
        pool.run(Step(PROBE, "always_dies"), None, {})
    assert pool.running() == 0
    assert pool.run(WHERE, None, {})["pid"] != first


@pytest.mark.integration
def test_a_step_past_its_deadline_is_ended_and_not_retried(pool: StepPool) -> None:
    # A step waited out answers; only one ended at its deadline is refused in these words.
    with pytest.raises(DeviceUnavailable, match="longer than"):
        pool.run(ASLEEP, None, {"seconds": 30}, timeout=0.5)
    assert pool.running() == 0
    assert pool.run(WHERE, None, {})["pid"] != os.getpid()


@pytest.mark.integration
def test_a_stopped_pool_ends_its_workers_and_starts_none(pool: StepPool) -> None:
    pool.run(WHERE, None, {})
    held = list(pool._idle)
    pool.stop()
    assert all(one.process.returncode == 0 for one in held), "a worker outlived the stop"
    with pytest.raises(DeviceUnavailable, match="shutting down"):
        pool.run(WHERE, None, {})
    pool.reopen()
    assert pool.run(WHERE, None, {})["pid"] != os.getpid()


@pytest.mark.integration
def test_a_busy_worker_ends_when_its_step_returns_after_the_stop(pool: StepPool) -> None:
    done: list[Any] = []
    asking = threading.Thread(target=lambda: done.append(pool.run(ASLEEP, None, {"seconds": 1.0})))
    asking.start()
    while not pool._busy:
        time.sleep(0.01)
    (busy,) = pool._busy
    pool.stop()
    asking.join(30)
    assert done and done[0]["pid"] != os.getpid()
    assert busy.process.returncode == 0
    assert pool.running() == 0


def test_a_worker_ends_when_its_input_ends() -> None:
    """What happens when the backend goes, cleanly or not: its end of the pipe closes."""
    process = subprocess.Popen(
        [sys.executable, "-m", steps.WORKER_MODULE, steps.STEPS_FLAG],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    assert process.stdin is not None and process.stdout is not None
    send(process.stdin, {"op": "hello"})
    assert ml_child.answer_within(process.stdout, 60)["ok"] is True  # type: ignore[index]
    process.stdin.close()
    assert process.wait(timeout=30) == 0
    process.stdout.close()


def test_one_worker_serves_asks_in_turn_when_the_pool_is_full() -> None:
    started: list[int] = []

    def start(step: Step) -> Any:
        started.append(1)
        return steps.start_worker(step)

    single = StepPool(1, start=start)
    try:
        answers: list[Any] = []
        asks = [
            threading.Thread(
                target=lambda: answers.append(single.run(ASLEEP, None, {"seconds": 0.3}))
            )
            for _ in range(3)
        ]
        for one in asks:
            one.start()
        for one in asks:
            one.join(60)
        assert len(answers) == 3
        assert len({one["pid"] for one in answers}) == 1
        assert started == [1]
    finally:
        single.stop()


def test_a_wait_for_a_free_worker_is_filed_to_the_job_that_waited() -> None:
    from sift.kernel.log import JobCost, costing

    single = StepPool(1)
    costs = [JobCost(), JobCost()]

    def ask(cost: JobCost) -> None:
        with costing(cost):
            single.run(ASLEEP, None, {"seconds": 0.3})

    try:
        single.run(ASLEEP, None, {"seconds": 0})
        asks = [threading.Thread(target=ask, args=(one,)) for one in costs]
        for one in asks:
            one.start()
        for one in asks:
            one.join(60)
        waited = sorted(one.summary()["step_wait_ms"] for one in costs)
        assert waited[0] < 100 and waited[1] >= 200
    finally:
        single.stop()


def test_a_wait_for_a_worker_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(steps, "WAIT_FOR_A_WORKER_SECONDS", 0.2)
    full = StepPool(0)
    with pytest.raises(DeviceUnavailable, match="busy"):
        full.run(WHERE, None, {})


def test_a_worker_that_cannot_start_frees_its_place(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(step: Step) -> Any:
        raise DeviceUnavailable("no")

    pool = StepPool(1, start=refused)
    for _ in range(2):
        with pytest.raises(DeviceUnavailable, match="no"):
            pool.run(WHERE, None, {})
    assert pool.running() == 0

    def no_process(*args: Any, **kwargs: Any) -> Any:
        raise OSError("not here")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    with pytest.raises(DeviceUnavailable, match="couldn't start"):
        steps.start_worker()


@pytest.mark.parametrize("said", [None, {"error": "no"}])
def test_a_worker_that_answers_its_hello_wrongly_is_ended(
    monkeypatch: pytest.MonkeyPatch, said: Any
) -> None:
    monkeypatch.setattr(steps._Worker, "ask", lambda self, frame, timeout: said)
    with pytest.raises(DeviceUnavailable, match="couldn't start"):
        steps.start_worker()


def test_a_worker_that_never_says_hello_is_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    def silent(self: Any, frame: Any, timeout: float) -> Any:
        raise TimeoutError

    monkeypatch.setattr(steps._Worker, "ask", silent)
    with pytest.raises(DeviceUnavailable, match="stopped responding"):
        steps.start_worker()


def test_a_worker_that_will_not_stop_is_killed() -> None:
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    steps._Worker(process).end(patience=0.1)
    assert process.returncode is not None


def test_a_broken_pipe_counts_as_a_worker_that_died() -> None:
    class Broken:
        process = subprocess.Popen(
            [sys.executable, "-c", "pass"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )

        priority = sift_subprocess.PriorityHandle(0)

        def ask(self, frame: Any, timeout: float) -> Any:
            raise OSError("broken pipe")

        def end(self, *, patience: float = 5.0) -> None:
            self.process.wait(EVENTUALLY_SECONDS)

    pool = StepPool(1, start=lambda step: Broken())  # type: ignore[arg-type, return-value]
    with pytest.raises(ChildStopped, match="broken pipe"):
        pool.run(WHERE, None, {})


# --- the step itself, here --------------------------------------------------------------------


def test_a_step_is_only_ever_one_of_this_applications_own_functions() -> None:
    for module, function in [("os", "system"), ("sift.x", "a b"), ("sift.", "f"), ("", "f")]:
        with pytest.raises(ValueError, match="not a step"):
            Step(module, function)
    assert Step.named("sift.a.b:c") == Step("sift.a.b", "c")
    assert WHERE.name == f"{PROBE}:where"


def test_run_here_answers_as_a_worker_does() -> None:
    answer = steps.run_here(WHERE, picture_frame(frame()), {"n": 1})
    assert answer["pid"] == os.getpid()
    np.testing.assert_array_equal(answer["seen"], frame())

    def infer(weight: Any, blob: np.ndarray, outputs: Any = None) -> list[np.ndarray]:
        return [blob + weight]

    out = steps.run_here(DOUBLED, picture_frame(np.ones(3)), {"weight": 1}, infer=infer)
    np.testing.assert_array_equal(out["out"], np.full(3, 3.0, dtype=np.float32))
    with pytest.raises(StepFailed) as nothing:
        steps.run_here(DOUBLED, None, {"weight": 1})
    assert nothing.value.kind == "NoModel"


def test_an_answer_that_holds_the_shared_frame_is_copied_out_of_it() -> None:
    answer = steps.run_here(Step(PROBE, "keeps_the_view"), picture_frame(frame()), {})
    np.testing.assert_array_equal(answer["picture"], frame()[:1])


def test_a_runtime_failure_inside_a_step_passes_to_the_caller() -> None:
    def lost(weight: Any, blob: np.ndarray, outputs: Any = None) -> list[np.ndarray]:
        raise DeviceUnavailable("gone")

    with pytest.raises(DeviceUnavailable, match="gone"):
        steps.run_here(DOUBLED, picture_frame(np.ones(2)), {"weight": 1}, infer=lost)


def test_an_empty_frame_still_travels() -> None:
    answer = steps.run_here(WHERE, picture_frame(np.zeros((0, 3), dtype=np.uint8)), {})
    assert answer["seen"].shape == (0, 3)


def test_the_worker_serves_steps_without_a_model() -> None:
    asked = io.BytesIO()
    send(asked, {"op": "hello", "warm": WHERE.name})
    send(asked, {"op": "step", "step": WHERE.name, "picture": None, "params": {}})
    send(asked, {"op": "run"})
    asked.seek(0)
    answers = io.BytesIO()
    assert worker.serve_steps(asked, answers, configure=lambda hello: None) == 0
    answers.seek(0)
    assert receive(answers) == {"ok": True, "pid": os.getpid()}
    assert receive(answers)["answer"]["pid"] == os.getpid()  # type: ignore[index]
    assert receive(answers)["kind"] == "other"  # type: ignore[index]

    wrong = io.BytesIO()
    send(wrong, {"op": "step"})
    wrong.seek(0)
    assert worker.serve_steps(wrong, io.BytesIO(), configure=lambda hello: None) == 2


def test_the_worker_is_started_for_steps_by_its_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=io.BytesIO()))
    assert worker.main([steps.STEPS_FLAG]) == 2
    assert sys.stdout is sys.stderr


def test_a_warm_that_fails_is_left_to_the_ask() -> None:
    steps.warm(None)
    steps.warm("sift.kernel.tests.no_such_module:where")


def test_the_pool_is_sized_from_the_cores() -> None:
    assert steps.pool_size(None) == 1
    assert steps.pool_size(2) == 1
    assert steps.pool_size(8) == 4
    assert steps.pool_size(64) == 6
    assert StepPool(3).size == 3
    assert steps.POOL.size == steps.pool_size(os.cpu_count())


async def test_the_model_worker_runs_a_step_with_its_own_models(
    store: WeightStore, settings: Any
) -> None:
    weight = await _example_model(store)
    runner = Runner(store, machine(), device="cpu")
    asked = {
        "op": "step",
        "step": DOUBLED.name,
        "picture": None,
        "params": {"weight": weight},
    }
    with steps.placed(picture_frame(np.ones((3, 2), dtype=np.float32))) as wire:
        answer = worker._answer({**asked, "picture": wire}, runner, {}, settings)
    expected = np.arange(1, 7, dtype=np.float32).reshape(3, 2) * 2
    np.testing.assert_array_equal(answer["answer"]["out"], expected)


@pytest.mark.integration
@pytest.mark.skipif(os.name != "nt", reason="a lowered priority is raised again only on Windows")
@pytest.mark.usefixtures("step_workers_as_shipped")
def test_the_pool_is_at_normal_priority_only_while_no_request_is_answered(
    pool: StepPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    answering = [0]
    monkeypatch.setattr(steps, "PACE_SECONDS", 0.01)
    monkeypatch.setattr(foreground, "answering", lambda: answering[0])
    pool.run(WHERE, None, {})
    (worker,) = pool._idle
    priority = worker.priority

    def settles_at(wanted: int) -> bool:
        deadline = time.monotonic() + EVENTUALLY_SECONDS
        while priority.read() != wanted:
            if time.monotonic() > deadline:
                return False
            time.sleep(0.01)
        return True

    assert settles_at(subprocess.NORMAL_PRIORITY_CLASS)
    answering[0] = 1
    assert settles_at(subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    # A worker started while a request is answered starts behind.
    second = steps.start_worker(WHERE)
    try:
        pool._idle.append(second)
        pool._set_priority_of_all()
        assert second.priority.read() == subprocess.BELOW_NORMAL_PRIORITY_CLASS
    finally:
        pool._idle.remove(second)
        second.end()
    answering[0] = 0
    assert settles_at(subprocess.NORMAL_PRIORITY_CLASS)


def test_a_step_run_here_fails_as_it_would_in_a_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(steps, "_FUNCTIONS", {})
    with pytest.raises(StepFailed, match="not this one") as refused:
        steps.run_here(REFUSES, None, {})
    assert refused.value.kind == "ValueError"
    with pytest.raises(StepFailed) as nonsense:
        steps.run_here(Step(PROBE, "answers_nonsense"), None, {})
    assert nonsense.value.kind == "TypeError"
    with pytest.raises(StepFailed, match="not a function") as absent:
        steps.run_here(Step(PROBE, "not_a_function"), None, {})
    assert absent.value.kind == "TypeError"
    assert steps.run_here(WHERE, None, {})["pid"] == os.getpid()


def test_a_step_run_here_reads_a_picture_named_by_its_file(tmp_path: Path) -> None:
    still = tmp_path / "still.raw"
    still.write_text("pixels")
    assert steps.run_here(WHERE, picture_file(still), {})["seen"] == "pixels"


def test_arrays_in_a_list_are_mapped_for_the_step_and_copied_out_with_its_answer() -> None:
    from sift.kernel.ml import shared

    values = np.arange(4, dtype=np.float32)
    with shared.place(values) as block:
        asked = {"step": WHERE.name, "picture": None, "params": {"many": (block.described, 5)}}
        answer = steps.perform(asked, None)
    shared.empty_kept()
    many = answer["answer"]["params"]["many"]
    assert isinstance(many, list) and many[1] == 5
    np.testing.assert_array_equal(many[0], values)
    assert many[0].flags.writeable, "a copy of its own, not the read-only view of the block"


def test_the_steps_worker_takes_a_word_on_its_blocks_without_answering() -> None:
    from sift.kernel.ml import shared

    unwanted = shared.share(np.ones(3))
    asked = io.BytesIO()
    send(asked, {"op": "hello"})
    send(asked, {"op": "let_go", "names": [unwanted.name], "claimed": False})
    send(asked, {"op": "step", "step": WHERE.name, "picture": None, "params": {}})
    asked.seek(0)
    answers = io.BytesIO()
    assert worker.serve_steps(asked, answers, configure=lambda hello: None) == 0
    answers.seek(0)
    assert receive(answers) == {"ok": True, "pid": os.getpid()}
    assert receive(answers)["answer"]["pid"] == os.getpid()  # type: ignore[index]
    assert receive(answers) is None
    assert unwanted.name not in shared.unclaimed()
