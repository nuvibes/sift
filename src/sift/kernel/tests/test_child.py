# SPDX-License-Identifier: AGPL-3.0-or-later
"""The runtime in a process of its own, proved against a real model, once.

Every other test of a model stands the runtime in; this one starts the worker the application
starts and runs the small model the runtime ships as its own example. What is proved is the part
that belongs to no feature: the child answers what the in-process runtime answers, a child that
dies is replaced on the next ask, and letting go of the models ends the process.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import weakref
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import time_left
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session, tuned, worker
from sift.kernel.ml.child import DEVICES_FLAG, ChildRunner, DeviceQuestion, receive, send
from sift.kernel.ml.runtime import DeviceUnavailable, OutOfMemory, Runner
from sift.kernel.ml.weights import Weight, WeightError, WeightStore, digest_of
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until_here

pytestmark = pytest.mark.integration

CPU = "CPUExecutionProvider"


@pytest.fixture(autouse=True)
def runtime_in_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Models load here too, as they do in the model process; no other test's child is asked."""
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "_RUNNING", weakref.WeakSet())
    # A stand-in child has no process to hold in a job; a real one is held as ever.
    from sift.kernel.long_lived import let_go
    from sift.kernel.long_lived import started_contained as contained

    popen = subprocess.Popen
    monkeypatch.setattr(
        ml_child,
        "started_contained",
        lambda start, **told: contained(start, **told) if subprocess.Popen is popen else start(0),
    )
    monkeypatch.setattr(
        ml_child, "let_go", lambda child: let_go(child) if isinstance(child, popen) else None
    )


def machine() -> HardwareReport:
    return HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )


async def _example_model(store: WeightStore) -> Weight:
    """The runtime's own example, installed as a weight the way a real one is."""
    from onnxruntime.datasets import get_example

    path = Path(get_example("mul_1.onnx"))
    weight = Weight(
        id="example.mul",
        role="reader",
        family="probe",
        revision="1",
        url="",
        digest=digest_of(path),
        size_bytes=path.stat().st_size,
        archive_member=None,
        licence="MIT",
    )
    await store.install_from_file(weight, path)
    return weight


@pytest.fixture
def store(settings: Settings) -> WeightStore:
    return WeightStore(settings, "probe")


async def test_the_child_answers_what_the_runtime_in_this_process_answers(
    store: WeightStore,
) -> None:
    weight = await _example_model(store)
    blob = np.arange(6, dtype=np.float32).reshape(3, 2)
    here = Runner(store, machine(), device="cpu")
    expected = here.run(here.load(weight), blob)

    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    assert child.device == "cpu"
    try:
        asked = time.monotonic()
        loaded = child.load(weight)
        made = {f"{weight.id}@cpux1"}
        assert time_left.met_a_load(made, asked)
        assert not time_left.met_a_load(made, time.monotonic())
        assert loaded.inputs == here.load(weight).inputs
        assert loaded.outputs == here.load(weight).outputs
        assert loaded.session is None, "the session lives in the child, and nothing here holds it"
        answered = child.run(loaded, blob)
        assert len(answered) == len(expected)
        np.testing.assert_array_equal(answered[0], expected[0])
        # Asking for the outputs by name goes through as well.
        named = child.run(loaded, blob, outputs=list(loaded.outputs))
        np.testing.assert_array_equal(named[0], expected[0])
        # The same handle again is the same handle: loaded once, not once per ask.
        assert child.load(weight) is loaded
        # A fault in the ask itself comes back as the runtime's own error, and the child stays.
        with pytest.raises(RuntimeError, match="INVALID_ARGUMENT"):
            child.run(loaded, np.ones((1, 2), dtype=np.float32))
        assert child._child is not None
    finally:
        child.unload()
    # Letting go twice is nothing.
    child.unload()


async def test_a_child_that_dies_is_replaced_on_the_next_ask(store: WeightStore) -> None:
    """A lost context is dead for its process, and the process is the thing that is disposable:
    the ask that found it dead fails once, and the next one starts a fresh child and loads the
    model again."""
    weight = await _example_model(store)
    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        loaded = child.load(weight)
        first = child._child
        assert first is not None
        first.kill()
        first.wait(timeout=EVENTUALLY_SECONDS)

        with pytest.raises(DeviceUnavailable, match="stopped"):
            child.run(loaded, np.ones((3, 2), dtype=np.float32))

        answered = child.run(loaded, np.ones((3, 2), dtype=np.float32))
        assert answered[0].shape == (3, 2)
        assert child._child is not None and child._child.pid != first.pid
        assert child.broken is None, "a child that was killed is not a device that was lost"
    finally:
        child.unload()


async def test_letting_go_of_the_models_ends_the_child(store: WeightStore) -> None:
    weight = await _example_model(store)
    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    child.load(weight)
    running = child._child
    assert running is not None and running.poll() is None

    child.unload()

    assert child._child is None
    assert running.poll() is not None, "the process outlived the models it held"


async def test_a_model_that_is_not_installed_is_refused_by_name(store: WeightStore) -> None:
    """The child's refusal arrives as the same error the runtime raises here, not as a dead
    process: a missing file is the caller's fact to act on."""
    weight = await _example_model(store)
    missing = Weight(
        id="example.absent",
        role="reader",
        family="probe",
        revision="1",
        url="",
        digest=weight.digest,
        size_bytes=weight.size_bytes,
        archive_member=None,
        licence="MIT",
    )
    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    try:
        with pytest.raises(WeightError, match="model hasn't been downloaded yet"):
            child.load(missing)
        # And the child is still there to answer for the model that is.
        assert child.run(child.load(weight), np.ones((3, 2), dtype=np.float32))
    finally:
        child.unload()


def test_a_lost_device_is_held_against_for_a_while_and_then_tried_again(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the worker says when its device dies is read here as a hold rather than as a
    verdict for the life of the process. Driven without a card: the answer is written onto the
    pipe by a stand-in child."""
    from sift.kernel.ml import child as module

    class DeadChild:
        pid = 1
        stdin: Any
        stdout: Any

        def __init__(self) -> None:
            import io

            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO()
            send(self.stdout, {"ok": True})
            send(self.stdout, {"error": "CUDA failure 999", "kind": "device"})
            self.stdout.seek(0)

        def wait(self, timeout: float | None = None) -> int:
            return 3

        def kill(self) -> None:
            pass

        def poll(self) -> int:
            return 3

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: DeadChild())
    clock = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    runner = ChildRunner(store, machine(), device="nvidia", feature="Probe")
    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip

    with pytest.raises(DeviceUnavailable, match=r". Sift tries the GPU again in a minute."):
        runner.load(weight)
    assert runner.broken is not None and "tries the GPU again in a minute" in runner.broken
    # Held: the next ask is refused immediately, with the same sentence, and starts nothing.
    with pytest.raises(DeviceUnavailable, match="tries the GPU again"):
        runner.load(weight)
    # And after the hold the sentence is gone, and the next ask would start a fresh child.
    clock[0] += module.LOST_DEVICE_HOLD_SECONDS
    assert runner.broken is None


def test_an_array_goes_down_the_pipe_as_its_own_bytes_not_a_copy() -> None:
    """A copy is made under the interpreter lock, beside every request being answered."""
    import io

    written: list[Any] = []

    class Pipe(io.BytesIO):
        def write(self, data: Any) -> int:
            written.append(data)
            return super().write(data)

    blob = np.ones((3, 64, 64), dtype=np.float32)
    send(Pipe(), {"blob": blob})
    assert np.shares_memory(np.asarray(written[-1]), blob)


def test_the_frames_carry_an_array_and_end_cleanly() -> None:
    import io

    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip
    pipe = io.BytesIO()
    send(pipe, {"op": "run", "blob": np.arange(4, dtype=np.float32), "outputs": None})
    # Two arrays, one of them a strided view, and both records the frames know.
    picture = np.arange(24, dtype=np.uint8).reshape(2, 3, 4)
    send(pipe, {"outputs": [picture[:, ::2], np.zeros((0, 3))], "who": [weight, machine()]})
    send(pipe, {"op": "stop"})
    pipe.seek(0)
    first = receive(pipe)
    assert first is not None and first["op"] == "run" and first["outputs"] is None
    np.testing.assert_array_equal(first["blob"], np.arange(4, dtype=np.float32))
    second = receive(pipe)
    assert second is not None
    np.testing.assert_array_equal(second["outputs"][0], picture[:, ::2])
    assert second["outputs"][1].shape == (0, 3) and second["outputs"][1].dtype == np.float64
    assert second["who"] == [weight, machine()]
    assert isinstance(second["who"][1].warnings, tuple)
    assert receive(pipe) == {"op": "stop"}
    assert receive(pipe) is None, "the end of the pipe is None, not an exception"
    # A frame cut off in its header, in its JSON, or in an array's bytes is the end as well.
    assert receive(io.BytesIO(b"\x00\x00")) is None
    assert receive(io.BytesIO(b"\x00\x00\x00\x09abc")) is None
    whole = io.BytesIO()
    send(whole, {"blob": np.ones(8)})
    assert receive(io.BytesIO(whole.getvalue()[:-1])) is None
    # A frame that is not a record is not a frame.
    bare = io.BytesIO()
    body = b'{"frame": [1, 2], "arrays": []}'
    bare.write(len(body).to_bytes(4, "big") + body)
    bare.seek(0)
    assert receive(bare) is None


@pytest.mark.parametrize("greets", [False, True])
def test_a_child_that_never_answers_is_stopped_at_the_deadline(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch, greets: bool
) -> None:
    """A model that hangs is the one thing the parent cannot tell from one that is slow, so a
    deadline stands in: past it the child is ended and the ask fails, rather than a job thread
    that never comes back. Driven by a stand-in whose pipe is never written: at all, or after
    the greeting."""
    import os

    from sift.kernel.ml import child as module

    read_end, write_end = os.pipe()
    if greets:
        with open(os.dup(write_end), "wb") as greeting:
            send(greeting, {"ok": True})

    class SilentChild:
        pid = 1

        def __init__(self) -> None:
            self.stdin = open(os.pipe()[1], "wb")  # noqa: SIM115 (closed by `_end`)
            self.stdout = open(read_end, "rb")  # noqa: SIM115 (closed by `_end`)

        dead = False

        def wait(self, timeout: float | None = None) -> int:
            # A process that hangs does not stop for being waited on.
            if not self.dead:
                raise subprocess.TimeoutExpired("silent", timeout or 0)
            return 1

        def kill(self) -> None:
            self.dead = True
            os.close(write_end)

        def poll(self) -> int:
            return 1

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: SilentChild())
    monkeypatch.setattr(module, "ANSWER_TIMEOUT_SECONDS", 0.2)
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip
    expected = (
        "seconds, so Sift stopped it. Sift starts it again the next time a task needs it."
        if greets
        else "The model didn't respond"
    )
    with pytest.raises(DeviceUnavailable, match=expected):
        runner.load(weight)
    assert runner._child is None
    assert runner.broken is None, "a child that hung is not a device that was lost"


def test_a_child_that_cannot_start_or_answer_says_so(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each way a child can fail short of a lost device, as the sentence the ask raises: it
    could not be started, it exited before greeting, it greeted with an error, its pipe broke
    under an ask, and it answered an ask with a fault of its own."""
    import io

    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip

    class Gone(io.BytesIO):
        """A pipe that breaks once what was written is read."""

        def read(self, size: int | None = -1) -> bytes:
            if self.tell() == len(self.getvalue()):
                raise ValueError("gone")
            return super().read(size)

    class StandIn:
        pid = 1
        returncode = 1

        def __init__(self, *frames: dict[str, Any], breaks: bool = False) -> None:
            self.stdin = io.BytesIO()
            self.stdout = Gone() if breaks else io.BytesIO()
            for frame in frames:
                send(self.stdout, frame)
            self.stdout.seek(0)

        def wait(self, timeout: float | None = None) -> int:
            return 1

        def kill(self) -> None:
            pass

        def poll(self) -> int:
            return 1

    def starts(*frames: dict[str, Any], **kw: Any) -> None:
        monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: StandIn(*frames, **kw))

    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")

    def refuses() -> None:
        monkeypatch.setattr(
            subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(OSError("no"))
        )

    refuses()
    with pytest.raises(DeviceUnavailable, match="Sift couldn't start the model"):
        runner.load(weight)
    starts()
    with pytest.raises(DeviceUnavailable, match="Sift couldn't start the model"):
        runner.load(weight)
    starts({"error": "no such device"})
    with pytest.raises(DeviceUnavailable, match="Sift couldn't start the model"):
        runner.load(weight)
    starts({"ok": True}, breaks=True)
    with pytest.raises(
        DeviceUnavailable, match=r"\. Sift starts it again the next time a task needs it\."
    ):
        runner.load(weight)
    starts({"ok": True})  # the pipe ends where the answer should be
    with pytest.raises(
        DeviceUnavailable,
        match=r"unexpectedly while Probe was using it \(it stopped with code 1\)\. Sift starts it again",
    ):
        runner.load(weight)
    starts(
        {"ok": True},
        {"error": "ValueError: bad shape", "kind": "other"},
        {"error": "no memory for 8 rows", "kind": "memory"},
    )
    with pytest.raises(RuntimeError, match="bad shape"):
        runner.load(weight)
    assert runner._child is not None, "a fault of the model's is not the end of the child"
    assert runner.broken is None
    with pytest.raises(OutOfMemory, match="8 rows"):
        runner.load(weight)
    assert runner._child is not None, "a group the card had no room for leaves the child"
    assert runner.broken is None


async def test_the_worker_serves_frames_in_this_process(
    store: WeightStore, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker's loop, driven without a process: every kind of frame and every kind of
    answer, including the one that ends it."""
    import io

    weight = await _example_model(store)
    absent = Weight(
        id="example.absent", role="reader", family="probe", revision="1", url="",
        digest=weight.digest, size_bytes=1, archive_member=None, licence="MIT",
    )  # fmt: skip
    configured: list[dict[str, Any]] = []

    def hello() -> dict[str, Any]:
        return {
            "op": "hello",
            "data_dir": str(settings.data_dir),
            "cache_dir": str(settings.cache_dir),
            "namespace": "probe",
            "hardware": machine(),
            "device": "cpu",
            "feature": "Probe",
            "log_level": "WARNING",
            "redact_personal": False,
        }

    # No greeting, or the wrong one: the worker declines to start.
    assert worker.serve(io.BytesIO(), io.BytesIO(), configure=configured.append) == 2
    wrong = io.BytesIO()
    send(wrong, {"op": "run"})
    wrong.seek(0)
    assert worker.serve(wrong, io.BytesIO(), configure=configured.append) == 2
    assert configured == []

    stdin = io.BytesIO()
    send(stdin, hello())
    send(stdin, {"op": "load", "weight": weight})
    send(stdin, {"op": "run", "weight_id": weight.id, "blob": np.ones((3, 2), dtype=np.float32)})
    send(stdin, {"op": "run", "weight_id": "never.loaded", "blob": np.ones((1, 2))})
    send(stdin, {"op": "load", "weight": absent})
    send(stdin, {"op": "dance"})
    send(stdin, {"op": "unload"})
    stdin.seek(0)
    stdout = io.BytesIO()
    assert worker.serve(stdin, stdout, configure=configured.append) == 0
    assert configured == [hello()]
    stdout.seek(0)
    answers = [receive(stdout) for _ in range(7)]
    assert answers[0] == {"ok": True, "pid": os.getpid()}
    assert answers[1] is not None and answers[1]["inputs"] == ["X"]
    assert answers[2] is not None and answers[2]["outputs"][0].shape == (3, 2)
    assert answers[3] == {"error": "KeyError: 'never.loaded'", "kind": "other"}
    assert answers[4] is not None and answers[4]["kind"] == "weight"
    assert answers[5] == {"error": "unknown request 'dance'", "kind": "other"}
    assert answers[6] == {"ok": True}
    assert receive(stdout) is None

    # A lost device ends the worker with the exit code that names it.
    def lost(self: Runner, *a: Any, **k: Any) -> Any:
        raise DeviceUnavailable("CUDA failure 999")

    monkeypatch.setattr(Runner, "run", lost)
    stdin = io.BytesIO()
    send(stdin, hello())
    send(stdin, {"op": "load", "weight": weight})
    send(stdin, {"op": "run", "weight_id": weight.id, "blob": np.ones((3, 2), dtype=np.float32)})
    stdin.seek(0)
    stdout = io.BytesIO()
    assert worker.serve(stdin, stdout, configure=configured.append) == worker.DEVICE_LOST
    stdout.seek(0)
    receive(stdout), receive(stdout)
    assert receive(stdout) == {"error": "CUDA failure 999", "kind": "device"}

    # A group refused for memory is said so, and the worker goes on.
    def no_room(self: Runner, *a: Any, **k: Any) -> Any:
        raise OutOfMemory("no memory for 3 rows")

    monkeypatch.setattr(Runner, "run", no_room)
    stdin = io.BytesIO()
    send(stdin, hello())
    send(stdin, {"op": "load", "weight": weight})
    send(stdin, {"op": "run", "weight_id": weight.id, "blob": np.ones((3, 2), dtype=np.float32)})
    stdin.seek(0)
    stdout = io.BytesIO()
    assert worker.serve(stdin, stdout, configure=configured.append) == 0
    stdout.seek(0)
    receive(stdout), receive(stdout)
    assert receive(stdout) == {"error": "no memory for 3 rows", "kind": "memory"}


def test_the_worker_keeps_its_pipe_for_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    """What `main` does before anything can print: the pipe is taken for frames and standard
    output is standard error, so a log line cannot be read as the length of a frame."""
    import io
    import sys
    from types import SimpleNamespace

    frames = io.BytesIO()
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO()))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=frames))
    monkeypatch.setattr(sys, "argv", ["worker"])
    monkeypatch.setattr(runtime, "loader", None)
    assert worker.main() == 2
    assert sys.stdout is sys.stderr
    assert runtime.loader is session


def test_the_worker_answers_the_device_question_alone_and_exits(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import sys
    from types import SimpleNamespace

    frames = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=frames))
    args = [DEVICES_FLAG, str(settings.data_dir), str(settings.cache_dir)]

    assert worker.main(args) == 0
    frames.seek(0)
    answer = receive(frames)
    assert answer is not None and CPU in answer["devices"]

    def broken(_settings: Settings) -> tuple[str, ...]:
        raise ImportError("DLL load failed while importing onnxruntime_pybind11_state")

    monkeypatch.setattr(session, "providers", broken)
    out = io.BytesIO()
    assert worker.answer_devices(out, settings) == 1
    out.seek(0)
    assert receive(out) == {
        "error": "ImportError: DLL load failed while importing onnxruntime_pybind11_state"
    }


def test_a_running_worker_answers_the_device_question(settings: Settings) -> None:
    import io

    stdin = io.BytesIO()
    send(
        stdin,
        {
            "op": "hello",
            "data_dir": str(settings.data_dir),
            "cache_dir": str(settings.cache_dir),
            "namespace": "probe",
            "hardware": machine(),
            "device": "cpu",
            "feature": "Probe",
        },
    )
    send(stdin, {"op": "devices"})
    stdin.seek(0)
    stdout = io.BytesIO()

    assert worker.serve(stdin, stdout, configure=lambda _hello: None) == 0
    stdout.seek(0)
    assert receive(stdout) == {"ok": True, "pid": os.getpid()}
    answer = receive(stdout)
    assert answer is not None and CPU in answer["devices"]


# --- the device question, asked of real children ----------------------------------------------


async def test_a_running_child_answers_the_device_question_and_a_busy_one_is_passed_over(
    store: WeightStore, settings: Settings
) -> None:
    weight = await _example_model(store)
    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    assert child.devices() is None, "no child to ask"
    try:
        child.load(weight)
        assert child in ml_child._RUNNING

        def never(_settings: Settings) -> tuple[str, ...]:
            raise AssertionError("a new child was started beside a running one")

        assert CPU in DeviceQuestion(never).ask(settings, "Probe")
        with child._lock:
            assert child.devices() is None
    finally:
        child.unload()


def a_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> None:
    """An `onnxruntime` that does `body` as it loads, found first by every child started now."""
    a_library(tmp_path, monkeypatch, "onnxruntime", body)


def a_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, body: str) -> None:
    """A library `name` that does `body` as it loads, found first by every child started now."""
    package = tmp_path / "standin" / name
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(body, encoding="utf-8")
    already = os.environ.get("PYTHONPATH")
    found = str(package.parent) + (os.pathsep + already if already else "")
    monkeypatch.setenv("PYTHONPATH", found)
    # A real child is isolated from `PYTHONPATH` and given no such variable; these are not.
    from sift.kernel.ml import steps

    def loose(*arguments: str) -> list[str]:
        return [sys.executable, "-m", ml_child.WORKER_MODULE, *arguments]

    def with_the_library() -> dict[str, str]:
        return {**os.environ}

    for module in (ml_child, steps):
        monkeypatch.setattr(module, "worker_command", loose)
        monkeypatch.setattr(module, "worker_environment", with_the_library)


#: What a runtime does when it dies in native code, without the Windows crash dialog.
CRASH = """
import ctypes, faulthandler, sys
if sys.platform == "win32":
    ctypes.windll.kernel32.SetErrorMode(0x0002)
faulthandler._read_null()
"""


async def test_a_child_reads_text_with_a_real_vocabulary(
    store: WeightStore, tmp_path: Path
) -> None:
    """Typed words are read in the model process: the server never loads the vocabulary."""
    import sentencepiece

    corpus = tmp_path / "corpus.txt"
    corpus.write_text("a red car on a road\na woman at the beach\n" * 20, encoding="utf-8")
    sentencepiece.SentencePieceTrainer.train(
        input=str(corpus),
        model_prefix=str(tmp_path / "words"),
        vocab_size=24,
        model_type="char",
        minloglevel=2,
    )
    path = tmp_path / "words.model"
    weight = Weight(
        id="probe.vocabulary",
        role="vocabulary",
        family="probe",
        revision="1",
        url="",
        digest=digest_of(path),
        size_bytes=path.stat().st_size,
        archive_member=None,
        licence="MIT",
    )
    await store.install_from_file(weight, path)
    runner = Runner(store, machine())
    here = runner.encode(weight, "a red car")
    assert runner.encode(weight, "a red car") == here, "the vocabulary is loaded once and kept"
    child = ChildRunner(store, machine(), feature="Probe")
    try:
        assert child.encode(weight, "a red car") == here
        assert here[0] and isinstance(here[1], int)
    finally:
        child.unload()


def test_a_new_child_answers_which_devices_the_runtime_offers(settings: Settings) -> None:
    assert CPU in ml_child._one_shot(settings)


def test_a_runtime_that_raises_as_it_loads_costs_one_child_and_says_why(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_runtime(tmp_path, monkeypatch, 'raise ImportError("DLL load failed: the specified module")')

    with pytest.raises(DeviceUnavailable) as refused:
        DeviceQuestion().ask(settings, "Recognition")

    assert str(refused.value) == (
        "Recognition can't run because Sift couldn't start its models "
        "(ImportError: DLL load failed: the specified module). Restart Sift to try "
        "again."
    )


def test_a_runtime_that_kills_its_process_costs_one_child_and_leaves_a_record(
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The way an access violation ends a process: no handler runs, and only the crash recorder
    says where it was, into this process's log."""
    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    a_runtime(tmp_path, monkeypatch, CRASH)

    with pytest.raises(DeviceUnavailable) as refused:
        DeviceQuestion().ask(settings, "Smart Search")

    said = str(refused.value)
    assert said.startswith("Smart Search can't run because Sift couldn't")
    if sys.platform == "win32":
        assert "(it stopped with code 0xC0000005)" in said
    else:
        assert "(it was ended by signal 11)" in said
    record = "\n".join(str(fields.get("line")) for _, _, fields in heard.lines)
    assert "most recent call first" in record
    assert str(Path("onnxruntime") / "__init__.py") in record


def test_a_child_that_never_answers_is_ended(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid_file = tmp_path / "pid"
    a_runtime(
        tmp_path,
        monkeypatch,
        f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n",
    )
    monkeypatch.setattr(ml_child, "DEVICES_TIMEOUT_SECONDS", 1.0)
    really = subprocess.Popen.communicate

    def once_it_runs(child: Any, *given: Any, **named: Any) -> Any:
        # Its time is counted from here. It runs behind all other work, so a busy machine may
        # not start it within the ordinary wait.
        until_here(
            lambda: pid_file.exists() and pid_file.read_text(encoding="utf-8"),
            "the child running",
            within=HELD_SECONDS,
        )
        return really(child, *given, **named)

    monkeypatch.setattr(subprocess.Popen, "communicate", once_it_runs)

    with pytest.raises(DeviceUnavailable, match="didn't answer within 1 seconds"):
        ml_child._one_shot(settings)

    assert not _alive(int(pid_file.read_text(encoding="utf-8")))


def _alive(pid: int) -> bool:
    """Whether this test's own child never ends: ending takes a moment."""
    if os.name == "nt":
        import ctypes

        kernel32 = getattr(ctypes, "windll").kernel32  # noqa: B009 (Windows only)
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            most = int(EVENTUALLY_SECONDS * 1000)
            return bool(kernel32.WaitForSingleObject(handle, most) != 0)
        finally:
            kernel32.CloseHandle(handle)
    for _ in range(int(EVENTUALLY_SECONDS * 10)):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        time.sleep(0.1)
    return True


def test_a_child_that_cannot_be_started_or_answers_nonsense_is_said(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_runtime(
        tmp_path,
        monkeypatch,
        "import os\nos.write(1, bytes([0, 0, 0, 2]) + b'{]')\nraise SystemExit(4)\n",
    )
    with pytest.raises(DeviceUnavailable, match=r"^it stopped with code 4$"):
        ml_child._one_shot(settings)

    monkeypatch.setattr(ml_child, "launch_prefix", lambda _priority: [])
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no-such-python"))
    with pytest.raises(DeviceUnavailable):
        ml_child._one_shot(settings)


def test_the_worker_is_configured_the_way_the_parent_is(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Any, ...]] = []
    monkeypatch.setattr(
        worker,
        "configure_logging",
        lambda level, *, redact_personal, warn_unredacted: seen.append(
            (level, redact_personal, warn_unredacted)
        ),
    )
    worker.configure_from({"log_level": "DEBUG", "redact_personal": False})
    worker.configure_from({})
    # Its lines land in the parent's log, which has already said whether names are hidden.
    assert seen == [("DEBUG", False, False), ("INFO", True, False)]


# --- the child's own lines, in this process's log ---------------------------------------------


class _Heard:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str, dict[str, Any]]] = []

    def __getattr__(self, level: str) -> Any:
        return lambda event, **fields: self.lines.append((level, event, fields))


def test_a_child_s_record_is_relayed_as_it_was_written_and_anything_else_as_what_it_said(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    ml_child.relay_line(
        '{"event": "ml.model.loaded", "level": "warning", "timestamp": "t", "device": "cpu"}', 7
    )
    ml_child.relay_line('{"event": "ml.odd", "level": "shouting"}', 7)
    ml_child.relay_line("Traceback (most recent call last):", 7)
    ml_child.relay_line('["not", "a", "record"]', None)
    ml_child.relay(None, 7)
    ml_child.relay(io.BytesIO(b'{"event": "ml.one", "level": "debug"}\n\n  \n'), 8)

    class Broken(io.BytesIO):
        def readline(self, *args: Any) -> bytes:
            raise OSError("the pipe went")

    ml_child.relay(Broken(), 9)

    assert heard.lines == [
        ("warning", "ml.model.loaded", {"child_pid": 7, "device": "cpu"}),
        ("info", "ml.odd", {"child_pid": 7}),
        (
            "warning",
            "ml.child.said",
            {"child_pid": 7, "line": "Traceback (most recent call last):"},
        ),
        ("warning", "ml.child.said", {"child_pid": None, "line": '["not", "a", "record"]'}),
        ("debug", "ml.one", {"child_pid": 8}),
    ]


async def test_a_running_child_s_lines_reach_this_process_s_log(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page of log lines reads this process's log, never the shell's copy of the child's
    errors."""
    import asyncio

    from sift.kernel.log import JobCost, costing

    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    # The child logs at this process's level, which a test run leaves at warnings.
    monkeypatch.setattr(ml_child, "level_name", lambda: "INFO")
    weight = await _example_model(store)
    child = ChildRunner(store, machine(), device="cpu", feature="Probe")
    cost = JobCost()
    try:
        loaded = child.load(weight)
        # A model call is a stage of the job it is for, its wait for the child included.
        with costing(cost):
            child.run(loaded, np.arange(6, dtype=np.float32).reshape(3, 2))
        deadline = time.monotonic() + EVENTUALLY_SECONDS
        while not any(event.startswith("ml.") for _, event, _ in heard.lines):
            assert time.monotonic() < deadline, heard.lines
            await asyncio.sleep(0.05)
    finally:
        child.unload()
    assert list(cost.stages) == ["ml.run"]
    pid = {fields.get("child_pid") for _, event, fields in heard.lines if event.startswith("ml.")}
    assert pid and None not in pid


def test_a_model_process_is_given_sifts_settings_but_no_secret_and_starts_isolated() -> None:
    given = ml_child.worker_environment(
        {
            "PATH": r"C:\runtime",
            "SIFT_FFMPEG_PATH": r"C:\tools\ffmpeg.exe",
            "SIFT_SHELL_TOKEN": "never-passed-on",
            "SIFT_NOT_A_SETTING": "x",
            "AWS_SECRET_ACCESS_KEY": "x",
        }
    )

    assert given == {"PATH": r"C:\runtime", "SIFT_FFMPEG_PATH": r"C:\tools\ffmpeg.exe"}
    assert ml_child.worker_command("--x")[1:3] == ["-I", "-m"]


def test_a_card_that_fails_under_automatic_leaves_the_work_to_the_processor(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A card that stops answering under Automatic (or runs out of memory, which the worker
    reports the same way) costs one child: the ask is made again on the processor, which is then
    used until Sift restarts, and `FELL_BACK` says so for the screen. A card chosen by hand is
    held against and retried instead, as before."""
    import io

    from sift.kernel.ml import child as module

    class ScriptedChild:
        pid = 1

        def __init__(self, *frames: dict[str, Any]) -> None:
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO()
            send(self.stdout, {"ok": True})
            for frame in frames:
                send(self.stdout, frame)
            self.stdout.seek(0)

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

        def poll(self) -> int:
            return 0

    loaded = {"inputs": ["input"], "outputs": ["output"], "device": "x"}
    children = [
        ScriptedChild(loaded, {"error": "out of memory", "kind": "device"}),
        ScriptedChild(loaded, {"answered": "on the processor"}),
    ]

    def popen(*_a: Any, **_k: Any) -> ScriptedChild:
        return children.pop(0)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(module, "FELL_BACK", {})
    card = HardwareReport(
        cpu_count=4, total_ram_bytes=None, worker_concurrency=3, cuda=True, rocm=False,
        transcode_encoders=(), warnings=(),
    )  # fmt: skip
    hello: list[str] = []
    original = module.send

    def heard(pipe: Any, frame: dict[str, Any]) -> None:
        if frame.get("op") == "hello":
            hello.append(str(frame["device"]))
        original(pipe, frame)

    monkeypatch.setattr(module, "send", heard)
    monkeypatch.setattr(
        module,
        "DEVICES",
        DeviceQuestion(lambda _s: ("CUDAExecutionProvider", "CPUExecutionProvider")),
    )
    runner = ChildRunner(store, card, device="auto", feature="Probe")
    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip

    runner.load(weight)
    assert runner.runs_on == "nvidia"
    # A later ask fails on the card: the model already loaded is loaded again on the processor.
    assert runner._ask({"op": "ping"}) == {"answered": "on the processor"}

    assert hello == ["nvidia", "cpu"]
    assert runner.device == "auto"
    assert runner.runs_on == "cpu"
    assert runner.broken is None
    assert ". Sift uses the CPU until you restart Sift." in module.FELL_BACK["Probe"]


def test_automatic_where_the_runtime_cannot_say_what_it_offers_is_the_processor(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml import child as module

    def cannot(_settings: Settings) -> tuple[str, ...]:
        raise DeviceUnavailable("the runtime would not start")

    question = DeviceQuestion(cannot)
    monkeypatch.setattr(module, "DEVICES", question)
    monkeypatch.setattr(module, "FELL_BACK", {})
    card = HardwareReport(
        cpu_count=4, total_ram_bytes=None, worker_concurrency=3, cuda=True, rocm=False,
        transcode_encoders=(), warnings=(),
    )  # fmt: skip
    assert ChildRunner(store, card, device="auto", feature="Probe")._settled() == "cpu"
    # Nothing was kept, so a screen asking what is known starts nothing and learns nothing.
    assert question.known() is None
    assert ChildRunner(store, card, device="nvidia", feature="Probe")._settled() == "nvidia"


CUDA_PROVIDER = "CUDAExecutionProvider"


class _StandIn:
    """A runner that doubles what it is given and spells text by its length."""

    def __init__(self, *_a: Any, **_k: Any) -> None:
        pass

    def load(self, weight: Weight) -> runtime.Loaded:
        return runtime.Loaded(
            weight=weight, session=None, inputs=("X",), outputs=("Y",), device="cpu"
        )

    def run(self, handle: runtime.Loaded, blob: Any, outputs: Any = None) -> list[np.ndarray]:
        return [np.asarray(blob) * 2]

    def encode(self, weight: Weight, text: str) -> tuple[list[int], int]:
        return [len(text)], 0


def test_the_worker_reads_a_shared_frame_shares_its_answer_and_spells_text(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from sift.kernel.ml import shared, steps

    monkeypatch.setattr(worker, "Runner", _StandIn)
    weight = Weight(
        id="probe.double", role="reader", family="probe", revision="1", url="", digest="",
        size_bytes=0, archive_member=None, licence="MIT",
    )  # fmt: skip
    unwanted = shared.share(np.ones(2))
    stdin = io.BytesIO()
    send(
        stdin,
        {
            "op": "hello",
            "data_dir": str(settings.data_dir),
            "cache_dir": str(settings.cache_dir),
            "namespace": "probe",
            "hardware": machine(),
            "device": "cpu",
            "feature": "Probe",
        },
    )
    send(stdin, {"op": "let_go", "names": [unwanted.name], "claimed": False})
    send(stdin, {"op": "load", "weight": weight})
    values = np.arange(3, dtype=np.float32)
    with shared.place(values) as block:
        send(stdin, {"op": "run", "weight_id": weight.id, "blob": block, "share": True})
        send(stdin, {"op": "encode", "weight": weight, "text": "four"})
        stdin.seek(0)
        stdout = io.BytesIO()
        assert worker.serve(stdin, stdout, configure=lambda _hello: None) == 0
    shared.empty_kept()
    stdout.seek(0)
    assert receive(stdout) == {"ok": True, "pid": os.getpid()}
    assert receive(stdout) == {"inputs": ["X"], "outputs": ["Y"], "device": "cpu"}
    ran = receive(stdout)
    assert ran is not None
    (out,) = steps.claim(list(ran["outputs"]), steps.let_go)
    try:
        np.testing.assert_array_equal(out.array, values * 2)
    finally:
        out.release()
    assert receive(stdout) == {"ids": [4], "eos": 0}
    assert receive(stdout) is None, "the word on the blocks is answered nothing"
    assert shared.unclaimed() == []


def test_a_word_to_a_child_that_has_ended_is_refused(store: WeightStore) -> None:
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    with pytest.raises(OSError, match="has ended"):
        runner._tell({"op": "let_go", "names": [], "claimed": True})


def test_automatic_on_a_machine_with_no_card_of_its_own_is_the_processor(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The runtime offers a card's provider, but the probe found no card: no measurement is
    consulted, the processor is the answer."""
    from sift.kernel.ml import child as module

    def never(*_a: Any) -> str:
        raise AssertionError("asked what was measured for a card this machine does not have")

    monkeypatch.setattr(module, "FELL_BACK", {})
    monkeypatch.setattr(module, "DEVICES", DeviceQuestion(lambda _s: (CUDA_PROVIDER, CPU)))
    monkeypatch.setattr(tuned, "automatic", never)
    assert ChildRunner(store, machine(), device="auto", feature="Probe")._settled() == "cpu"


def test_a_model_loaded_again_when_the_card_fails_is_loaded_once_on_the_processor(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Automatic was measured quicker on the processor, so the first child ran there and ended
    with its models; measured again, the card is chosen, and it fails loading the model back.
    The processor's child is asked for that model once, not once for the list and once more."""
    import io

    from sift.kernel.ml import child as module

    class ScriptedChild:
        pid = 1
        returncode = 0

        def __init__(self, *frames: dict[str, Any]) -> None:
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO()
            send(self.stdout, {"ok": True})
            for frame in frames:
                send(self.stdout, frame)
            self.stdout.seek(0)

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

        def poll(self) -> int:
            return 0

    loaded = {"inputs": ["input"], "outputs": ["output"], "device": "x"}
    last = ScriptedChild(loaded, {"outputs": []})
    children = [
        ScriptedChild(loaded),
        ScriptedChild({"error": "out of memory", "kind": "device"}),
        last,
    ]
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: children.pop(0))
    monkeypatch.setattr(module, "FELL_BACK", {})
    monkeypatch.setattr(module, "DEVICES", DeviceQuestion(lambda _s: (CUDA_PROVIDER, CPU)))
    measured: list[str | None] = ["cpu"]
    monkeypatch.setattr(tuned, "automatic", lambda *_a: measured[0])
    asked: list[tuple[str, str]] = []
    original = module.send

    def heard(pipe: Any, frame: dict[str, Any]) -> None:
        asked.append((str(frame.get("op")), str(frame.get("device", ""))))
        original(pipe, frame)

    monkeypatch.setattr(module, "send", heard)
    card = HardwareReport(
        cpu_count=4, total_ram_bytes=None, worker_concurrency=3, cuda=True, rocm=False,
        transcode_encoders=(), warnings=(),
    )  # fmt: skip
    runner = ChildRunner(store, card, device="auto", feature="Probe")
    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip

    handle = runner.load(weight)
    assert runner.runs_on == "cpu"
    with pytest.raises(ml_child.ChildStopped):
        runner.run(handle, np.ones((1, 2), dtype=np.float32))
    measured[0] = None

    assert runner.run(handle, np.ones((1, 2), dtype=np.float32)) == []
    assert runner.runs_on == "cpu"
    assert asked[-5:] == [
        ("hello", "nvidia"),
        ("load", ""),
        ("hello", "cpu"),
        ("load", ""),
        ("run", ""),
    ]


def test_the_memory_read_is_that_of_the_process_there_is_now(
    store: WeightStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job is Windows' own, so its reading is stood in; which process it is read of is not."""
    import io

    class ScriptedChild:
        pid = 1
        returncode = 0

        def __init__(self, committed: int, *frames: dict[str, Any]) -> None:
            self.committed = committed
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO()
            send(self.stdout, {"ok": True})
            for frame in frames:
                send(self.stdout, frame)
            self.stdout.seek(0)

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

        def poll(self) -> int:
            return 0

    def committed_by(process: ScriptedChild | None) -> int | None:
        return None if process is None else process.committed

    loaded = {"inputs": ["input"], "outputs": ["output"], "device": "x"}
    children = [ScriptedChild(300, loaded), ScriptedChild(700, loaded, {"outputs": []})]
    monkeypatch.setattr(subprocess, "Popen", lambda *_a, **_k: children.pop(0))
    monkeypatch.setattr(ml_child, "read_peak", committed_by)
    runner = ChildRunner(store, machine(), device="cpu", feature="Probe")
    weight = Weight(
        id="x", role="reader", family="probe", revision="1", url="", digest="", size_bytes=0,
        archive_member=None, licence="MIT",
    )  # fmt: skip
    blob = np.ones((1, 2), dtype=np.float32)

    assert runner.peak_memory() is None, "no process has started"
    handle = runner.load(weight)
    assert runner.peak_memory() == 300

    with pytest.raises(ml_child.ChildStopped):
        runner.run(handle, blob)
    assert runner.peak_memory() is None, "that process has ended"

    assert runner.run(handle, blob) == []
    assert runner.peak_memory() == 700
    runner.unload()
    assert runner.peak_memory() is None
