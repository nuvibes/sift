# SPDX-License-Identifier: AGPL-3.0-or-later
"""Named preparation steps, run in a process of their own rather than in the backend.

Cropping, fitting and aligning a picture for a model is processor work done in Python and numpy,
and in the backend's own process it shares the interpreter's lock with every request being
answered. A step moves that work out: a feature names a function by its module and name
(`Step`), and the function runs in a child, which imports the module itself, so the foundation
never imports the feature. The picture travels once: a file as its path, which the child reads
itself, or a decoded frame as a shared-memory block the child maps without a copy.

Two places run a step. A feature's model process (`ChildRunner.step`) runs it beside the models,
so a step can prepare and then infer in one ask and the prepared array never comes back. The
pool here (`POOL`) runs steps that need no model in a few plain workers below normal priority,
started when first asked and ended with the backend; a worker that dies is replaced and the
step is tried once more.
"""

from __future__ import annotations

import atexit
import contextlib
import dataclasses
import importlib
import io
import os
import re
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import IO, Any, Protocol

import numpy as np

from sift.kernel import foreground, long_lived
from sift.kernel.background_group import GROUP
from sift.kernel.log import get_logger, level_name, note_step_wait, redacts_personal
from sift.kernel.long_paths import tool_path
from sift.kernel.ml import shared
from sift.kernel.ml.child import (
    ChildStopped,
    answer_within,
    how_it_ended,
    receive,
    relay,
    send,
    worker_command,
    worker_environment,
)
from sift.kernel.ml.runtime import DeviceUnavailable, OutOfMemory, StepFailed
from sift.kernel.ml.shared import SharedArray, SharedBlock, place, release_all, share
from sift.kernel.ml.weights import Weight, WeightError
from sift.kernel.subprocess import (
    Priority,
    PriorityHandle,
    creation_flags,
    launch_prefix,
    patience_with,
    step_aside,
)
from sift.kernel.threads import waits_on_storage

log = get_logger(__name__)

__all__ = [
    "POOL",
    "STEP_TIMEOUT_SECONDS",
    "Infer",
    "Picture",
    "PictureFile",
    "PictureFrame",
    "SharedArray",
    "SharedBlock",
    "Step",
    "StepFailed",
    "StepPool",
    "claim",
    "perform",
    "picture_file",
    "picture_frame",
    "place",
    "pool_size",
    "release_all",
    "run_here",
    "share",
]

#: How long one step is given before its process is ended. A step prepares one picture or one
#: frame; past this it has hung, and a job thread waiting for ever is the worse failure.
STEP_TIMEOUT_SECONDS = 120.0

#: How long an ask waits for a free worker before it is refused, beyond its own timeout.
WAIT_FOR_A_WORKER_SECONDS = STEP_TIMEOUT_SECONDS

#: How often the pool looks whether a request is being answered (`StepPool._pace`).
PACE_SECONDS = 0.02

#: The priority a worker is started at, and held to while a request is being answered.
WORKER_PRIORITY = Priority.BACKGROUND

#: The worker program and the flag that starts it without a model.
WORKER_MODULE = "sift.kernel.ml.worker"
STEPS_FLAG = "--steps"

_DOTTED = re.compile(r"sift(\.[A-Za-z_][A-Za-z0-9_]*)+")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclasses.dataclass(frozen=True, slots=True)
class Step:
    """A preparation step: the module a child imports and the function in it that it calls."""

    module: str
    function: str

    def __post_init__(self) -> None:
        # Only this application's own modules can be named; the child imports what it is told.
        if not _DOTTED.fullmatch(self.module) or not _NAME.fullmatch(self.function):
            raise ValueError(f"not a step: {self.module!r}, {self.function!r}")

    @property
    def name(self) -> str:
        return f"{self.module}:{self.function}"

    @classmethod
    def named(cls, name: str) -> Step:
        module, _, function = name.partition(":")
        return cls(module, function)


class Infer(Protocol):
    """One model run inside the process the step runs in."""

    def __call__(
        self, weight: Weight, blob: np.ndarray, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]: ...


@dataclasses.dataclass(frozen=True, slots=True)
class PictureFile:
    """A picture the child reads from disk itself."""

    path: Path


@dataclasses.dataclass(frozen=True, slots=True)
class PictureFrame:
    """A decoded frame, handed to the child in a shared-memory block."""

    array: np.ndarray


Picture = PictureFile | PictureFrame | SharedBlock | None


def picture_file(path: Path | str) -> PictureFile:
    return PictureFile(Path(path))


def picture_frame(array: np.ndarray) -> PictureFrame:
    return PictureFrame(np.asarray(array))


@contextlib.contextmanager
def placed(picture: Picture) -> Iterator[dict[str, Any] | None]:
    """The picture as a frame field, held until the ask is answered.

    A frame is copied once into a block of shared memory, released here when the ask is over;
    a block the caller placed (`shared.place`) is only named, and stays the caller's."""
    if picture is None:
        yield None
        return
    if isinstance(picture, PictureFile):
        yield {"file": tool_path(picture.path)}
        return
    if isinstance(picture, SharedBlock):
        yield _wire(picture.described)
        return
    with shared.place(picture.array) as block:
        yield _wire(block.described)


def _wire(described: SharedArray) -> dict[str, Any]:
    return {"shared": described.name, "dtype": described.dtype, "shape": list(described.shape)}


_FUNCTIONS: dict[str, Callable[..., Any]] = {}


def _function(name: str) -> Callable[..., Any]:
    """The step's function, imported on its first use in this process."""
    found = _FUNCTIONS.get(name)
    if found is None:
        step = Step.named(name)
        found = getattr(importlib.import_module(step.module), step.function)
        if not callable(found):
            raise TypeError(f"{name} is not a function")
        _FUNCTIONS[name] = found
    return found


def _no_model(weight: Weight, blob: np.ndarray, outputs: Sequence[str] | None = None) -> Any:
    raise StepFailed("NoModel", "no model runs where this step runs")


def _detached(value: Any, views: list[np.ndarray]) -> Any:
    """The answer with every array that still points into a mapped block copied out of it."""
    if isinstance(value, np.ndarray):
        if any(np.may_share_memory(value, view) for view in views):
            return value.copy()
        return value
    if isinstance(value, dict):
        return {key: _detached(one, views) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_detached(one, views) for one in value]
    return value


def warm(name: str | None) -> None:
    """Import a step's module now, so its first ask does not pay for it. A failure is said by
    that ask."""
    if name:
        with contextlib.suppress(Exception):
            _function(name)


def _mapped(value: Any, held: list[SharedBlock]) -> Any:
    """A value with every `SharedArray` in it mapped here as a read-only array."""
    if isinstance(value, SharedArray):
        block = SharedBlock.open(value)
        held.append(block)
        view = block.array
        view.flags.writeable = False
        return view
    if isinstance(value, dict):
        return {key: _mapped(one, held) for key, one in value.items()}
    if isinstance(value, list | tuple):
        return [_mapped(one, held) for one in value]
    return value


def perform(
    frame: Mapping[str, Any],
    infer: Infer | None,
    *,
    passes: tuple[type[BaseException], ...] = (),
) -> dict[str, Any]:
    """Run one asked step here: the child's half. An error the step raised comes back as an
    answer saying so; one of `passes` (the runtime's own failures) is raised to the caller.
    Blocks the step shared for an answer that is not sent are removed."""
    wire = frame.get("picture")
    held: list[SharedBlock] = []
    views: list[np.ndarray] = []
    try:
        if wire is None:
            picture: Any = None
        elif "file" in wire:
            picture = Path(str(wire["file"]))
        else:
            described = SharedArray(str(wire["shared"]), str(wire["dtype"]), tuple(wire["shape"]))
            picture = _mapped(described, held)
        params = _mapped(dict(frame.get("params") or {}), held)
        views = [block.array for block in held]
        function = _function(str(frame["step"]))
        answer = function(picture, params, infer or _no_model)
        if not isinstance(answer, dict):
            raise TypeError(f"a step answers a dict, not {type(answer).__name__}")
        return {"answer": _detached(answer, views)}
    except passes:
        shared.forget_unclaimed()
        raise
    except StepFailed as error:
        shared.forget_unclaimed()
        return {"error": error.message, "kind": "step", "type": error.kind}
    except Exception as error:
        shared.forget_unclaimed()
        return {"error": str(error), "kind": "step", "type": type(error).__name__}
    finally:
        picture = params = None
        views.clear()
        for block in held:
            block.release()


def let_go(frame: Mapping[str, Any]) -> None:
    """The asker's word on blocks this process shared: opened (kept there) or not wanted."""
    names = [str(one) for one in frame.get("names") or ()]
    if frame.get("claimed"):
        shared.claimed(names)
    else:
        shared.forget(names)


def answered(answer: Mapping[str, Any]) -> dict[str, Any]:
    """The step's own answer out of a reply, or the failure it carries raised."""
    if "error" in answer:
        raise StepFailed(str(answer.get("type") or "Error"), str(answer["error"]))
    result = answer["answer"]
    return dict(result) if isinstance(result, dict) else {}


def claim[T](answer: T, tell: Callable[[dict[str, Any]], None]) -> T:
    """An answer's shared blocks opened here and owned by the caller, and the process that made
    them told so (`tell` sends without waiting). On a failure that process is told to remove
    them, and nothing is left open here."""
    names = [one.name for one in shared.blocks_in(answer) if isinstance(one, SharedArray)]
    if not names:
        return answer
    try:
        mine: T = shared.opened(answer)
    except OSError as error:
        with contextlib.suppress(OSError, ValueError):
            tell({"op": "let_go", "names": names, "claimed": False})
        raise StepFailed(
            type(error).__name__, f"a shared answer couldn't be opened ({error})"
        ) from error
    # A process that is gone took its handles with it; the blocks are ours either way.
    with contextlib.suppress(OSError, ValueError):
        tell({"op": "let_go", "names": names, "claimed": True})
    return mine


def run_here(
    step: Step,
    picture: Picture,
    params: Mapping[str, Any],
    *,
    infer: Infer | None = None,
) -> dict[str, Any]:
    """The step in this process, through the same codec and the same shared block: for tests,
    and for the in-process runner."""
    with placed(picture) as wire:
        sent = io.BytesIO()
        send(sent, {"op": "step", "step": step.name, "picture": wire, "params": dict(params)})
        sent.seek(0)
        asked = receive(sent) or {}
        reply = io.BytesIO()
        send(reply, perform(asked, infer, passes=(WeightError, DeviceUnavailable, OutOfMemory)))
    reply.seek(0)
    return claim(answered(receive(reply) or {}), let_go)


# --- the pool ---------------------------------------------------------------------------------


def pool_size(cpu_count: int | None) -> int:
    """How many workers: half the cores, at least one and at most six. Each prepares one picture
    at a time below normal priority, so more than the jobs that ask together would only wait."""
    return max(1, min(6, (cpu_count or 2) // 2))


class _Worker:
    """One worker process and its pipes."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self.process = process
        #: The worker's own priority, by the id it reports (`start_worker`); none until then.
        self.priority = PriorityHandle(0)

    def pipes(self) -> tuple[IO[bytes], IO[bytes]]:
        stdin, stdout = self.process.stdin, self.process.stdout
        assert stdin is not None and stdout is not None  # noqa: S101 (pipes were asked for)
        return stdin, stdout

    def tell(self, frame: dict[str, Any]) -> None:
        """A frame the worker answers nothing to."""
        send(self.pipes()[0], frame)

    def ask(self, frame: dict[str, Any], timeout: float) -> dict[str, Any] | None:
        stdin, stdout = self.pipes()
        patience = patience_with(self.process, timeout)
        send(stdin, frame)
        return answer_within(stdout, timeout, longer=patience.longer)

    def end(self, *, patience: float = 5.0) -> None:
        process = self.process
        stdin, stdout = self.pipes()
        with contextlib.suppress(OSError):
            stdin.close()
        try:
            process.wait(timeout=patience)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        long_lived.let_go(process)
        with contextlib.suppress(OSError):
            stdout.close()
        self.priority.close()
        log.info("ml.steps.worker_stopped", pid=process.pid)


def start_worker(warm: Step | None = None) -> _Worker:
    """A fresh worker, at `WORKER_PRIORITY`, told how to log.

    It imports the step it is started for before it is put behind everything else on the disk:
    a feature's modules are hundreds of small reads, and at the lowest disk priority on a busy
    machine they take tens of seconds rather than one or two."""
    priority = WORKER_PRIORITY
    argv = [*launch_prefix(priority), *worker_command(STEPS_FLAG)]

    def start(paused: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 (a list, never a shell; our own interpreter)
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=worker_environment(),
            creationflags=creation_flags(priority) | paused,
        )

    try:
        process = long_lived.started_contained(start, background=True)
    except OSError as error:
        raise DeviceUnavailable(
            f"Sift couldn't start preparing files for the model ({error})."
        ) from error
    threading.Thread(
        target=relay, args=(process.stderr, process.pid), name="ml-steps-log", daemon=True
    ).start()
    worker = _Worker(process)
    try:
        said = worker.ask(
            {
                "op": "hello",
                "log_level": level_name(),
                "redact_personal": redacts_personal(),
                "warm": None if warm is None else warm.name,
            },
            STEP_TIMEOUT_SECONDS,
        )
    except (TimeoutError, OSError, ValueError) as error:
        worker.end(patience=0)
        raise DeviceUnavailable(
            f"Preparing files for the model stopped responding ({str(error) or type(error).__name__})."
        ) from error
    if said is None or "error" in said:
        worker.end(patience=0)
        raise DeviceUnavailable("Sift couldn't start preparing files for the model.")
    worker.priority = PriorityHandle(int(said.get("pid") or process.pid))
    if priority is Priority.BACKGROUND:
        step_aside(process)
        worker.priority.step_aside()
    log.info("ml.steps.worker_started", pid=process.pid)
    return worker


class StepPool:
    """A few workers, each preparing one picture at a time, started as asks need them."""

    def __init__(
        self, size: int | None = None, *, start: Callable[[Step], _Worker] = start_worker
    ) -> None:
        self._size = size if size is not None else pool_size(os.cpu_count())
        self._start = start
        self._ready = threading.Condition()
        self._idle: list[_Worker] = []
        self._busy: set[_Worker] = set()
        #: Workers being started, which count against the size before they exist.
        self._starting = 0
        self._stopped = False
        #: Whether the workers are at background priority now (`_pace`).
        self._behind = True
        self._pacer: threading.Thread | None = None
        self._pacing = threading.Event()

    def _pace(self) -> None:
        """Normal priority while no request is being answered, below normal while one is, and
        while background work is held to a share of the processor.

        A worker below normal on a busy machine loses the processor to everything, which costs
        the jobs a tenth of their pace when nobody is waiting; at normal priority while a person
        waits, it would take the processor from the request. Looked at every `PACE_SECONDS`."""
        while not self._pacing.wait(PACE_SECONDS):
            behind = GROUP.holding or foreground.answering() > 0
            if behind != self._behind:
                self._behind = behind
                self._set_priority_of_all()

    def _set_priority_of_all(self) -> None:
        wanted = WORKER_PRIORITY if self._behind else Priority.NORMAL
        with self._ready:
            for worker in [*self._idle, *self._busy]:
                worker.priority.set(wanted)

    @property
    def size(self) -> int:
        return self._size

    def running(self) -> int:
        with self._ready:
            return len(self._idle) + len(self._busy) + self._starting

    @waits_on_storage
    def run(
        self,
        step: Step,
        picture: Picture,
        params: Mapping[str, Any],
        *,
        timeout: float = STEP_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """The step's answer from a worker. A worker that dies is replaced and the step tried once
        more; a worker that does not answer within `timeout` is ended and the step refused."""
        # What a person waits on is held to no share.
        with GROUP.let_through(foreground.serving()), placed(picture) as wire:
            frame = {"op": "step", "step": step.name, "picture": wire, "params": dict(params)}
            for attempt in (1, 2):
                asked = time.perf_counter()
                worker = self._take(step)
                note_step_wait(asked, time.perf_counter())
                try:
                    reply = worker.ask(frame, timeout)
                except TimeoutError:
                    self._drop(worker, patience=0)
                    log.warning("ml.steps.timed_out", step=step.name, seconds=timeout)
                    raise DeviceUnavailable(
                        "Sift stopped preparing a file because the file took longer than "
                        f"{timeout:.0f} seconds."
                    ) from None
                except (OSError, ValueError) as error:
                    reply, how = None, str(error)
                else:
                    how = ""
                if reply is not None:
                    try:
                        return claim(answered(reply), worker.tell)
                    finally:
                        self._give_back(worker)
                self._drop(worker)
                how = how or how_it_ended(worker.process.returncode)
                log.warning("ml.steps.worker_died", step=step.name, attempt=attempt, how=how)
            raise ChildStopped(step.name, how)

    def _take(self, step: Step) -> _Worker:
        began = time.monotonic()
        times = 1
        with self._ready:
            while True:
                if self._stopped:
                    raise DeviceUnavailable(
                        "Sift is shutting down, so it didn't start preparing the file."
                    )
                if self._idle:
                    worker = self._idle.pop()
                    self._busy.add(worker)
                    return worker
                if len(self._busy) + self._starting < self._size:
                    break
                # As long as the busy ones may take by the clock while the group is held.
                times = max(times, GROUP.among)
                left = began + WAIT_FOR_A_WORKER_SECONDS * times - time.monotonic()
                if left <= 0:
                    raise DeviceUnavailable("Sift was too busy to prepare the file.")
                self._ready.wait(left)
            # Counted before the start, so two asks never start more than the size.
            self._starting += 1
        try:
            worker = self._start(step)
        except BaseException:
            with self._ready:
                self._starting -= 1
                self._ready.notify()
            raise
        with self._ready:
            self._starting -= 1
            self._busy.add(worker)
            worker.priority.set(WORKER_PRIORITY if self._behind else Priority.NORMAL)
            if self._pacer is None and not self._stopped:
                self._pacer = threading.Thread(target=self._pace, name="ml-steps-pace", daemon=True)
                self._pacer.start()
        return worker

    def _give_back(self, worker: _Worker) -> None:
        with self._ready:
            self._busy.discard(worker)
            if self._stopped:
                ending = True
            else:
                self._idle.append(worker)
                ending = False
            self._ready.notify()
        if ending:
            worker.end()

    def _drop(self, worker: _Worker, *, patience: float = 5.0) -> None:
        with self._ready:
            self._busy.discard(worker)
            self._ready.notify()
        worker.end(patience=patience)

    def stop(self) -> None:
        """End every idle worker now and every busy one as its step returns."""
        with self._ready:
            self._stopped = True
            idle, self._idle = self._idle, []
            pacer, self._pacer = self._pacer, None
            self._ready.notify_all()
        self._pacing.set()
        if pacer is not None:
            pacer.join(5)
        for worker in idle:
            worker.end()

    def reopen(self) -> None:
        """Take asks again after `stop`."""
        with self._ready:
            self._stopped = False
            self._pacing.clear()


#: The one pool, for every feature.
POOL = StepPool()
atexit.register(POOL.stop)
