# SPDX-License-Identifier: AGPL-3.0-or-later
"""The inference runtime in a process of its own, below normal priority, and replaceable.

Inference in the backend's own process, at normal priority, would be two faults together. The
processor half: a face pass on the processor would take the machine's attention from a person
watching a video, because a thread cannot be put below the process it is in and the runtime's
threads are threads. The card half: a CUDA context, once lost, is dead for that process for ever
(every later call fails and nothing exits), so the only recovery would be restarting Sift, and
the runtime's in-process guard could do no better than say so loudly.

A child process answers both. It is created at the class the seam gives every background tool
(`Priority.BACKGROUND`), so the decode and the model share the machine the way a scrub strip
and a thumbnail already do. And when its device dies underneath it, the child exits and is
started again: one process is restarted rather than the application, and the models are loaded
again on the next ask.

The protocol is a length-prefixed JSON frame on the child's own pipes, each array's bytes after
it: JSON rather than pickle, so nothing read can run code. Nothing here listens on a port.
"""

from __future__ import annotations

import codecs
import contextlib
import dataclasses
import io
import json
import os
import re
import struct
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import IO, TYPE_CHECKING, Any

import numpy as np

from sift.kernel import device_load, foreground
from sift.kernel.background_group import GROUP
from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import (
    get_logger,
    level_name,
    note_model_wait,
    redacts_personal,
    timing_hook,
)
from sift.kernel.long_lived import in_a_job, let_go, started_contained
from sift.kernel.ml import tuned
from sift.kernel.ml.runtime import (
    _ANONYMOUS,
    _DEVICES,
    AUTO,
    DeviceLost,
    DeviceUnavailable,
    Loaded,
    OutOfMemory,
    settle,
)
from sift.kernel.ml.shared import SharedArray, SharedBlock
from sift.kernel.ml.weights import Weight, WeightError, WeightStore
from sift.kernel.sizes import megabytes
from sift.kernel.subprocess import (
    Priority,
    PriorityHandle,
    creation_flags,
    launch_prefix,
    patience_with,
    read_peak,
    step_aside,
)
from sift.kernel.subprocess_policy import tool_environment
from sift.kernel.threads import waits_on_storage

if TYPE_CHECKING:
    from sift.kernel.ml.steps import Picture, Step

log = get_logger(__name__)
#: The child's own records, relayed into this process's log under the worker's name.
_CHILD_LOG = get_logger("sift.kernel.ml.worker")
_LEVELS = frozenset({"debug", "info", "warning", "error", "critical"})


def _record(line: str | bytes) -> dict[str, Any] | None:
    """The worker's own log record this line holds, or None for anything else."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) and isinstance(record.get("event"), str) else None


def relay_line(line: str, pid: int | None) -> None:
    """One line the child wrote to its errors, into this log: a record as it was written, and
    anything else (a traceback, the runtime's own words) as `ml.child.said`."""
    record = _record(line)
    if record is None:
        _CHILD_LOG.warning("ml.child.said", child_pid=pid, line=line)
        return
    event = record.pop("event")
    level = record.pop("level", "info")
    # This process stamps its own time; the child's would be a second field of the same name.
    record.pop("timestamp", None)
    said = getattr(_CHILD_LOG, level if level in _LEVELS else "info")
    said(event, child_pid=pid, **record)


#: What may be a record at the end of a line: one object, and the worker's log writes only ASCII.
_OBJECT_AT_THE_END = re.compile(rb'\{"[ -~]*\}\r?\n?\Z')


def _wide(said: bytes) -> bool:
    """Whether these are a native library's words, written in UTF-16, not the worker's UTF-8."""
    return b"\x00" in said[1:] or said.startswith(codecs.BOM_UTF16_LE)


def _lead(said: bytes) -> int:
    """1 where wide words begin one byte in, else 0: a Latin letter's NUL is its second byte."""
    return int(said[::2].count(0) > said[1::2].count(0))


def _text_of(said: bytes) -> str:
    """A whole line's bytes as text; what can't be read is escaped, never dropped."""
    if not _wide(said):
        return said.removeprefix(b"\x00").decode("utf-8", "backslashreplace")
    lead = _lead(said)
    before = said[:lead].strip(b"\x00").decode("utf-8", "backslashreplace")
    words = said[lead:].decode("utf-16-le", "backslashreplace")
    return before + words.removeprefix("\ufeff")


def _record_behind(said: bytes) -> int:
    """Where a record starts behind words with no line end of their own; 0 where none does."""
    found = _OBJECT_AT_THE_END.search(said)
    if found is None or not found.start() or _record(found[0]) is None:
        return 0
    return found.start()


def lines_of(pipe: IO[bytes]) -> Iterator[str]:
    """The child's errors as lines, each in the encoding it was written in.

    A wide newline is two bytes, and a wide letter can hold a newline's byte, so a wide line ends
    only at a whole newline. A record ends whatever came before it."""
    held = b""
    while raw := pipe.readline():
        said, held = held + raw, b""
        if at := _record_behind(said):
            yield _text_of(said[:at])
            said = said[at:]
        elif _wide(said) and said.endswith(b"\n"):
            if (len(said) - _lead(said)) % 2 == 0:
                held = said
                continue
            # The newline's own second byte, or the rest of a letter.
            said += (after := pipe.read(1))
            if after not in (b"", b"\x00"):
                held = said
                continue
        yield _text_of(said)
    if held:
        yield _text_of(held)


def relay(pipe: IO[bytes] | None, pid: int | None) -> None:
    """Every line of the child's errors relayed until it closes, which is when the child ends."""
    if pipe is None:
        return
    with contextlib.suppress(OSError, ValueError):
        for said in lines_of(pipe):
            line = said.strip()
            if line:
                relay_line(line, pid)


#: The module the child runs. Named here and nowhere else, so the parent and the worker cannot
#: come to disagree about which program is on the other end of the pipe.
WORKER_MODULE = "sift.kernel.ml.worker"


def worker_command(*arguments: str) -> list[str]:
    """How a model process is started: this interpreter, isolated from the user's site and
    `PYTHON*` variables as the server is, running the worker module."""
    return [sys.executable, "-I", "-m", WORKER_MODULE, *arguments]


def _secret(field: Any) -> bool:
    return "SecretStr" in str(field.annotation)


def worker_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    """The variables a model process starts with: the launcher's kept few, and every `SIFT_`
    setting the worker's own `Settings` reads, except a secret one."""
    source = os.environ if source is None else source
    fields = Settings.model_fields
    settings = {
        name: value
        for name, value in source.items()
        if name.upper().startswith("SIFT_")
        and (field := fields.get(name[5:].lower())) is not None
        and not _secret(field)
    }
    return tool_environment(settings, source)


#: The worker's argument for a child that answers the device question and exits.
DEVICES_FLAG = "--devices"

#: How long that child has to answer. Loading the runtime takes seconds on a slow disk.
DEVICES_TIMEOUT_SECONDS = 60.0

#: How long a start that ran out of that wait is held against, before the runtime is asked again:
#: every task waiting for a model would otherwise wait it out in turn on a computer already busy.
SLOW_START_HOLD_SECONDS = 60.0

#: How long a lost device is held against, before the next ask starts a child again. A card that
#: is genuinely dead would otherwise be asked again by every job, each paying a process start to
#: find out; a minute is long enough for the driver to settle and short enough to notice.
LOST_DEVICE_HOLD_SECONDS = 60.0

#: How long the child is given to answer a load or a run. A cold first CUDA context is seconds
#: and a large batch on the processor is tens of them; a model that has genuinely hung is the one
#: thing this cannot tell from one that is slow, so the limit is generous. Past it the child is
#: ended, because the alternative is a job thread that never comes back.
ANSWER_TIMEOUT_SECONDS = 600.0

_HEADER = struct.Struct(">I")

#: The records a frame can carry besides the plain values JSON has, each as a marked object. A
#: shared array is its block's name, never its bytes (`ml.shared`).
_RECORDS: dict[str, type[Weight | HardwareReport | SharedArray]] = {
    "$weight": Weight,
    "$hardware": HardwareReport,
    "$shared": SharedArray,
}


class _Frame:
    """A frame being written: the JSON-able shape of a value, with its arrays set aside."""

    def __init__(self) -> None:
        self.arrays: list[np.ndarray] = []

    def plain(self, value: Any) -> Any:
        if isinstance(value, SharedBlock):
            value = value.described
        if isinstance(value, np.ndarray):
            contiguous = np.ascontiguousarray(value)
            self.arrays.append(contiguous)
            return {"$array": len(self.arrays) - 1}
        for mark, kind in _RECORDS.items():
            if isinstance(value, kind):
                return {mark: self.plain(dataclasses.asdict(value))}
        if isinstance(value, dict):
            return {str(key): self.plain(one) for key, one in value.items()}
        if isinstance(value, list | tuple):
            return [self.plain(one) for one in value]
        return value


def _rich(value: Any, arrays: list[np.ndarray]) -> Any:
    """The inverse of `_Frame.plain`, with the arrays read back in."""
    if isinstance(value, dict):
        if len(value) == 1:
            (mark, inner), *_ = value.items()
            if mark == "$array":
                return arrays[int(inner)]
            if mark in _RECORDS:
                # A record's sequences are tuples; JSON made them lists.
                facts: dict[str, Any] = {
                    k: tuple(v) if isinstance(v, list) else v
                    for k, v in _rich(inner, arrays).items()
                }
                return _RECORDS[mark](**facts)
        return {key: _rich(one, arrays) for key, one in value.items()}
    if isinstance(value, list):
        return [_rich(one, arrays) for one in value]
    return value


def send(pipe: IO[bytes], frame: dict[str, Any]) -> None:
    """One frame down the pipe: the length of its JSON, the JSON, then each array's bytes."""
    shape = _Frame()
    plain = shape.plain(frame)
    header = json.dumps(
        {
            "frame": plain,
            "arrays": [
                {"dtype": one.dtype.str, "shape": list(one.shape), "bytes": one.nbytes}
                for one in shape.arrays
            ],
        }
    ).encode()
    pipe.write(_HEADER.pack(len(header)))
    pipe.write(header)
    for one in shape.arrays:
        # The array's own bytes, not a copy: `tobytes` copies under the interpreter lock.
        pipe.write(one.reshape(-1).view(np.uint8))
    pipe.flush()


def _exactly(pipe: IO[bytes], length: int) -> bytes | None:
    """`length` bytes, or None if the pipe ended first."""
    body = pipe.read(length)
    return body if len(body) == length else None


def receive(pipe: IO[bytes]) -> dict[str, Any] | None:
    """One frame off the pipe, or None at the end of it."""
    head = _exactly(pipe, _HEADER.size)
    if head is None:
        return None
    (length,) = _HEADER.unpack(head)
    body = _exactly(pipe, length)
    if body is None:
        return None
    header = json.loads(body)
    arrays: list[np.ndarray] = []
    for facts in header["arrays"]:
        raw = _exactly(pipe, int(facts["bytes"]))
        if raw is None:
            return None
        arrays.append(np.frombuffer(raw, dtype=np.dtype(facts["dtype"])).reshape(facts["shape"]))
    frame = _rich(header["frame"], arrays)
    return frame if isinstance(frame, dict) else None


class ChildStopped(DeviceUnavailable):
    """The model process ended while it was asked something; `how` says how it ended."""

    def __init__(self, feature: str, how: str) -> None:
        super().__init__(
            f"The model process stopped while {feature} was using it ({how}). Sift starts the "
            "process again the next time a task needs it."
        )
        self.how = how


def _count_as_own(child: subprocess.Popen[bytes], pid: int | None = None) -> None:
    """A child its job holds is counted with the tools; counting it here too would be twice."""
    if not in_a_job(child):
        device_load.own_child(child, pid)


class ChildRunner:
    """The runtime, driven in a child process. The same surface `Runner` has, so a feature can
    hold either without knowing which."""

    def __init__(
        self,
        store: WeightStore,
        hardware: HardwareReport,
        *,
        device: str = "cpu",
        feature: str = _ANONYMOUS,
    ) -> None:
        self._store = store
        self._hardware = hardware
        self._device = device
        self._feature = feature
        self._lock = threading.Lock()
        self._child: subprocess.Popen[bytes] | None = None
        self._loaded: dict[str, Loaded] = {}
        #: When the device last died underneath the child, for the hold above. None while it
        #: has not, or once the hold has passed.
        self._lost_at: float | None = None
        self._lost_why: str | None = None
        #: Whether the child there is now has been put behind everything else (`_ask`).
        self._aside = False
        #: The id the child reported for itself, which a launcher's would hide.
        self._pid = 0
        #: What the child there is now runs on: `device` settled when it started.
        self._runs_on: str | None = None
        #: Every model loaded through this runner, so a child started on the processor after a
        #: card failed under Automatic can load them again before it answers.
        self._weights: dict[str, Weight] = {}
        #: How many pictures each loaded model reads in one run, read from `ml.tuned` at its load.
        self._rows: dict[str, int] = {}
        #: The model being loaded, so Automatic's measured device for it is known at the start.
        self._loading: Weight | None = None

    @property
    def device(self) -> str:
        """The device as it was set, `auto` included; what it settled on is `runs_on`."""
        return self._device

    @property
    def runs_on(self) -> str | None:
        """The device the child there is now runs on, or None before one has started."""
        return self._runs_on

    def group_size(self, weight: Weight) -> int:
        """How many pictures `weight` reads in one run: as measured here when it was
        loaded, never changed in the middle of a run; one on the processor."""
        on = self._runs_on
        if on is None or on == "cpu":
            return 1
        rows = self._rows.get(weight.id)
        return rows if rows is not None else tuned.chosen(weight, on, self._hardware).rows

    @property
    def broken(self) -> str | None:
        """Why the device cannot be used just now, or None. Clears itself once the hold passes:
        the next ask starts a fresh child on a fresh context."""
        if self._lost_at is None:
            return None
        if time.monotonic() - self._lost_at >= LOST_DEVICE_HOLD_SECONDS:
            self._lost_at = None
            self._lost_why = None
            return None
        return self._lost_why

    @contextlib.contextmanager
    def _free(self) -> Iterator[None]:
        """`_lock` for one ask of the child, the wait for the asks ahead filed to its job."""
        if not self._lock.acquire(blocking=False):
            asked = time.perf_counter()
            self._lock.acquire()
            note_model_wait(asked, time.perf_counter())
        try:
            yield
        finally:
            self._lock.release()

    def load(self, weight: Weight) -> Loaded:
        """Load one model in the child, verifying the file first. Repeated calls hand back the same
        handle."""
        from sift.kernel.jobs.time_left import loaded as loaded_now

        with self._free():
            held = self.broken
            if held is not None:
                raise DeviceUnavailable(held)
            existing = self._loaded.get(weight.id)
            if existing is not None:
                return existing
            # With this machine's measured DirectML figures (`ml.tuned`), taken up at a load
            # only; read by nothing but a DirectML session, so sent whatever the child runs on.
            sent = tuned.for_load(weight, "amd", self._hardware)
            self._loading = weight
            try:
                answer = self._ask({"op": "load", "weight": sent})
            finally:
                self._loading = None
            loaded_now(weight.id, time.monotonic())
            self._weights[weight.id] = sent
            on = self._runs_on or "cpu"
            self._rows[weight.id] = tuned.chosen(weight, on, self._hardware).rows
            loaded = Loaded(
                weight=weight,
                # There is no session on this side of the pipe. What a feature does with one
                # (run it) goes through `run`, which is the point of the handle.
                session=None,
                inputs=tuple(answer["inputs"]),
                outputs=tuple(answer["outputs"]),
                device=str(answer["device"]),
            )
            self._loaded[weight.id] = loaded
            return loaded

    def run(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[np.ndarray]:
        """Run one input through a loaded model and hand back its outputs, in declared order or
        in the order asked for. One input per ask: the pipe's cost is the bytes, so inputs worth
        batching are stacked into one array by the caller. An input already in a shared block
        (`ml.shared`) crosses as its name and the child maps it.
        """
        return [np.asarray(one) for one in self._run(loaded, blob, outputs, share=False)]

    def run_shared(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[SharedBlock]:
        """`run`, with each output left in a shared block the caller now owns and releases: for
        an answer that goes on to a step rather than into this process."""
        return list(self._run(loaded, blob, outputs, share=True))

    def _run(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        outputs: Sequence[str] | None,
        *,
        share: bool,
    ) -> list[Any]:
        from sift.kernel.jobs.time_left import loaded as loaded_now
        from sift.kernel.jobs.time_left import made_with
        from sift.kernel.ml import steps

        made_with(f"{loaded.weight.id}@{self._runs_on}x{self.group_size(loaded.weight)}")
        # Timed with the wait for the child, which one model process serves one ask at a time.
        with timing_hook("ml.run", level="debug", feature=self._feature) as timing, self._free():
            timing.acquired()
            if loaded.weight.id not in self._loaded:
                # The child that loaded it has gone (a lost device, a crash), and this handle
                # is from before. Loaded again, in the child there is now.
                self._loaded[loaded.weight.id] = loaded
                self._ask({"op": "load", "weight": loaded.weight})
                loaded_now(loaded.weight.id, time.monotonic())
            answer = self._ask(
                {
                    "op": "run",
                    "weight_id": loaded.weight.id,
                    "blob": blob,
                    "outputs": None if outputs is None else list(outputs),
                    "share": share,
                }
            )
            return list(steps.claim(list(answer["outputs"]), self._tell))

    def step(
        self,
        step: Step,
        picture: Picture,
        params: Mapping[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """A preparation step run in the child, beside the models, so it can prepare and infer in
        one ask (`ml.steps`). `StepFailed` when the step raised."""
        from sift.kernel.ml import steps

        with (
            timing_hook("ml.step", level="debug", feature=self._feature) as timing,
            steps.placed(picture) as wire,
            self._free(),
        ):
            timing.acquired()
            held = self.broken
            if held is not None:
                raise DeviceUnavailable(held)
            answer = self._ask(
                {"op": "step", "step": step.name, "picture": wire, "params": dict(params)},
                timeout=steps.STEP_TIMEOUT_SECONDS if timeout is None else timeout,
            )
            return dict(steps.claim(steps.answered(answer), self._tell))

    def _tell(self, frame: dict[str, Any]) -> None:
        """A frame the child answers nothing to. Holds `_lock`; the caller took it."""
        if self._child is None:
            raise OSError("the model process has ended")
        send(_pipes(self._child)[0], frame)

    def encode(self, weight: Weight, text: str) -> tuple[list[int], int]:
        """Text as the symbols of a vocabulary file, read in the child, and its end symbol."""
        with self._free():
            answer = self._ask({"op": "encode", "weight": weight, "text": text})
        return [int(one) for one in answer["ids"]], int(answer["eos"])

    @waits_on_storage
    def peak_memory(self) -> int | None:
        """The most memory the child there is now has committed, in bytes, from its job; None
        with no child or no job. Waits for the ask it is on."""
        with self._lock:
            return read_peak(self._child)

    @waits_on_storage
    def unload(self) -> None:
        """Drop every session and end the child, so the memory goes back to the machine."""
        with self._lock:
            self._loaded.clear()
            self._weights.clear()
            self._rows.clear()
            self._end()

    # --- the child ----------------------------------------------------------------------------

    def _ask(self, frame: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        """One request to the child, and its answer. Holds `_lock`; the caller took it.

        A card that fails under Automatic (it would not open a model, stopped answering, or ran
        out of memory) is left for the processor until Sift restarts, and the ask is made again
        there: work goes on, and the log and `FELL_BACK` say so."""
        try:
            return self._ask_once(frame, timeout=timeout)
        except DeviceUnavailable as failed:
            if self._device != AUTO or self._runs_on in (None, "cpu"):
                raise
            self._fall_back(str(failed))
        for weight in self._weights.values():
            if frame.get("op") != "load" or frame.get("weight") != weight:
                self._ask_once({"op": "load", "weight": weight})
        return self._ask_once(frame, timeout=timeout)

    def _fall_back(self, why: str) -> None:
        """Leave the card for the processor, for the life of this process. Holds `_lock`."""
        self._end(patience=0)
        self._lost_at = None
        self._lost_why = None
        FELL_BACK[self._feature] = (
            f"The GPU stopped working for {self._feature} ({why}), so it runs on the CPU until "
            "Sift restarts."
        )
        log.warning("ml.device.fell_back", feature=self._feature, detail=why)

    def _ask_once(self, frame: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        """One request to the child as it is, and its answer. Holds `_lock`."""
        child = self._child
        if child is None:
            with GROUP.let_through(foreground.serving()):
                child = self._start()
        stdin, stdout = _pipes(child)
        limit = ANSWER_TIMEOUT_SECONDS if timeout is None else timeout
        try:
            # What a person waits on is held to no share.
            with GROUP.let_through(foreground.serving()):
                patience = patience_with(child, limit)
                send(stdin, frame)
                answer = answer_within(stdout, limit, longer=patience.longer)
        except TimeoutError:
            self._end(patience=0)
            raise DeviceUnavailable(
                f"The model process didn't answer {self._feature} within {limit:.0f} seconds and "
                "was stopped. Sift starts the process again the next time a task needs it."
            ) from None
        except (OSError, ValueError, KeyError, TypeError) as error:
            self._end()
            raise DeviceUnavailable(
                f"The model process stopped while {self._feature} was using it ({error}). Sift "
                "starts the process again the next time a task needs it."
            ) from error
        if answer is None:
            self._end()
            raise ChildStopped(self._feature, how_it_ended(child.returncode))
        if not self._aside:
            # Its first ask read the runtime and the model at the disk's normal priority, which
            # at the lowest takes minutes on a busy machine; from here on it sits behind
            # everything else on the disk and in memory too, like any tool's reads.
            step_aside(child)
            # The child's own process too: under a launcher (a virtual environment's
            # interpreter) the process `Popen` holds is not the one doing the work.
            own = PriorityHandle(self._pid)
            own.step_aside()
            own.close()
            self._aside = True
        if "error" not in answer or answer.get("kind") == "step":
            # A step's own failure is its answer; `steps.answered` raises it as `StepFailed`.
            return answer
        why = str(answer["error"])
        if answer.get("kind") == "weight":
            raise WeightError(why)
        if answer.get("kind") == "memory":
            raise OutOfMemory(why)
        if answer.get("kind") == "device":
            # The child has already exited: a lost context is dead for that process, and the
            # process is the thing this design makes disposable. Held against for a while, then
            # tried again with a fresh one.
            lost = self._runs_on or self._device
            self._end()
            self._lost_at = time.monotonic()
            self._lost_why = (
                f"{_DEVICES.get(lost, ('', lost))[1]} stopped answering ({why}). Sift tries the "
                "GPU again in a minute, and nothing runs on the GPU until then."
            )
            log.error("ml.device.lost", device=self._device, feature=self._feature, detail=why)
            raise DeviceLost(self._lost_why)
        raise RuntimeError(why)

    def _settled(self) -> str:
        """What `device` means for the child about to start: Automatic settled on what this
        machine has and the runtime offers, the processor once a card has failed under it."""
        if self._device != AUTO:
            return self._device
        if self._feature in FELL_BACK:
            return "cpu"
        try:
            available = devices_here(self._store.settings, self._feature)
        except DeviceUnavailable:
            # The child's own start will say why; the processor asks nothing of the runtime.
            return "cpu"
        card = settle(self._device, self._hardware, available)
        if card == "cpu":
            return card
        # Where the benchmark found the processor quicker for these models, and that still holds.
        named = [*self._weights.values(), *([self._loading] if self._loading else [])]
        return tuned.automatic(named, card, self._hardware) or card

    def _start(self) -> subprocess.Popen[bytes]:
        """A fresh child, told what it is running for. Below normal priority, like every tool
        that works for nobody who is waiting."""
        runs_on = self._settled()
        argv = [*launch_prefix(Priority.BACKGROUND), *worker_command()]

        def start(paused: int) -> subprocess.Popen[bytes]:
            return subprocess.Popen(  # noqa: S603 (a list, never a shell; our own interpreter)
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                # Relayed into this process's log, which is the one the Logs page reads.
                stderr=subprocess.PIPE,
                env=worker_environment(),
                creationflags=creation_flags(Priority.BACKGROUND) | paused,
            )

        try:
            # In a job of its own, so it cannot outlive Sift and its peak is read when it ends.
            child = started_contained(start, background=True)
        except OSError as error:
            raise DeviceUnavailable(f"The model process couldn't be started ({error}).") from error
        threading.Thread(
            target=relay,
            args=(getattr(child, "stderr", None), child.pid),
            name="ml-child-log",
            daemon=True,
        ).start()
        _RUNNING.add(self)
        self._aside = False
        _count_as_own(child)
        self._child = child
        stdin, stdout = _pipes(child)
        patience = patience_with(child, ANSWER_TIMEOUT_SECONDS)
        try:
            send(
                stdin,
                {
                    "op": "hello",
                    "data_dir": str(self._store.settings.data_dir),
                    "cache_dir": str(self._store.settings.cache_dir),
                    "namespace": self._store.namespace,
                    "hardware": self._hardware,
                    "device": runs_on,
                    "feature": self._feature,
                    # The child logs the way this process does: same level, same redaction.
                    "log_level": level_name(),
                    "redact_personal": redacts_personal(),
                },
            )
            answer = answer_within(stdout, ANSWER_TIMEOUT_SECONDS, longer=patience.longer)
        except (TimeoutError, OSError, ValueError, KeyError, TypeError) as error:
            self._end(patience=0)
            why = str(error) or type(error).__name__
            raise DeviceUnavailable(f"The model process didn't answer ({why}).") from error
        if answer is None or "error" in answer:
            self._end()
            why = "it exited" if answer is None else str(answer["error"])
            raise DeviceUnavailable(f"The model process couldn't start ({why}).")
        self._pid = int(answer.get("pid") or child.pid)
        _count_as_own(child, self._pid)
        self._runs_on = runs_on
        log.info("ml.child.started", pid=child.pid, device=runs_on, feature=self._feature)
        return child

    def devices(self) -> tuple[str, ...] | None:
        """What the runtime in this runner's child offers, or None with no idle child to ask."""
        if not self._lock.acquire(blocking=False):
            return None
        try:
            if self._child is None:
                return None
            return tuple(self._ask_once({"op": "devices"})["devices"])
        finally:
            self._lock.release()

    def _end(self, *, patience: float = 5.0) -> None:
        """Stop the child, if there is one, and forget everything it held.

        Closing its input is the ask to stop, and `patience` is how long it gets before it is
        killed. Its output is closed last, once the process is gone: a reader still blocked on
        that pipe (the one `answer_within` gave up waiting for) holds the pipe's lock until the
        child's end of it closes, and closing it from here first would wait on that for ever.
        """
        child, self._child = self._child, None
        self._loaded.clear()
        if child is None:
            return
        stdin, stdout = _pipes(child)
        with contextlib.suppress(OSError):
            stdin.close()
        try:
            child.wait(timeout=patience)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        device_load.child_ended(child)
        peak = let_go(child)
        with contextlib.suppress(OSError):
            stdout.close()
        log.info(
            "ml.child.stopped",
            pid=child.pid,
            feature=self._feature,
            peak_memory_mb=megabytes(peak),
        )


def answer_within(
    pipe: IO[bytes], seconds: float, *, longer: Callable[[], float | None] = lambda: None
) -> dict[str, Any] | None:
    """One frame off a child's pipe, or TimeoutError after `seconds` and what `longer` adds.

    The read is a thread so the wait for it can have a deadline; whoever gets the TimeoutError
    ends the child, which closes the late read.
    """
    box: list[dict[str, Any] | BaseException | None] = []

    def read() -> None:
        try:
            box.append(receive(pipe))
        except BaseException as error:  # carried across the thread, raised below
            box.append(error)

    reader = threading.Thread(target=read, name="ml-child-answer", daemon=True)
    reader.start()
    given: float | None = seconds
    while given is not None:
        reader.join(given)
        if not reader.is_alive():
            break
        given = longer()
    else:
        raise TimeoutError
    got = box[0]
    if isinstance(got, BaseException):
        raise got
    return got


def _pipes(child: subprocess.Popen[bytes]) -> tuple[IO[bytes], IO[bytes]]:
    """The child's two pipes, which `_start` asked for; typed as optional by the library."""
    assert child.stdin is not None and child.stdout is not None  # noqa: S101 (pipes were asked for)
    return child.stdin, child.stdout


# --- which devices the runtime can drive ------------------------------------------------------

#: Every runner with a child started, so the device question can go to a runtime already loaded.
_RUNNING: weakref.WeakSet[ChildRunner] = weakref.WeakSet()

#: Each feature whose card failed under Automatic, and the sentence saying so; for the life of
#: the process, so its work is never split between the card and the processor back and forth.
FELL_BACK: dict[str, str] = {}


def runtime_wont_start(feature: str, why: str) -> str:
    """What a screen says when the runtime can't load on this device."""
    return (
        f"{feature} can't run on this device, because the model runtime couldn't start ({why}). "
        "Restart Sift to try again."
    )


#: What a screen says while the runtime has not answered yet.
STILL_CHECKING = "Sift is still checking whether the models run on the GPU or the CPU."


def runtime_was_slow(feature: str) -> str:
    """What a screen says while a start that ran out of its wait is held against."""
    return (
        f"{feature} can't run just now, because the model runtime didn't start within "
        f"{DEVICES_TIMEOUT_SECONDS:.0f} seconds. Sift tries again in a minute."
    )


class SlowStart(DeviceUnavailable):
    """The runtime ran out of the time it has to start: a busy computer, not a broken runtime."""


def how_it_ended(code: int) -> str:
    if code < 0:
        return f"it was ended by signal {-code}"
    # A Windows crash code reads as the hex its documentation uses.
    return f"it stopped with code 0x{code:08X}" if code > 0xFFFF else f"it stopped with code {code}"


def _one_shot(settings: Settings) -> tuple[str, ...]:
    """Ask a new child, which exits once it has answered. Raises `DeviceUnavailable` saying why.

    At ordinary priority: it is seconds of work that a person or a held queue waits for, and below
    normal a busy computer kept it from starting inside its wait.
    """
    argv = [
        *launch_prefix(Priority.NORMAL),
        *worker_command(DEVICES_FLAG, str(settings.data_dir), str(settings.cache_dir)),
    ]

    def start(paused: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603 (a list, never a shell; our own interpreter)
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=worker_environment(),
            creationflags=creation_flags(Priority.NORMAL) | paused,
        )

    try:
        # Held in a job like the long-running child, so it cannot outlive Sift either.
        child = started_contained(start, background=False)
    except OSError as error:
        raise DeviceUnavailable(str(error)) from error
    try:
        out, err = child.communicate(timeout=DEVICES_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        raise SlowStart(f"it didn't answer within {DEVICES_TIMEOUT_SECONDS:.0f} seconds") from None
    finally:
        let_go(child)
    relay(io.BytesIO(err or b""), None)
    try:
        answer = receive(io.BytesIO(out)) or {}
    except ValueError:
        answer = {}
    if child.returncode == 0 and "devices" in answer:
        return tuple(answer["devices"])
    raise DeviceUnavailable(str(answer.get("error") or how_it_ended(child.returncode)))


class DeviceQuestion:
    """Which backends the runtime offers, asked of a child and kept until `forget`.

    A crash is kept too: a runtime that crashed as it loaded crashes the same way again. A start
    that ran out of its wait is not: it is asked again after `SLOW_START_HOLD_SECONDS`.
    `ask` waits for the runtime and is for work that needs it; `look` never waits, for a screen.
    """

    def __init__(self, one_shot: Callable[[Settings], tuple[str, ...]] = _one_shot) -> None:
        self._one_shot = one_shot
        self._lock = threading.Lock()
        self._answer: tuple[str, ...] | None = None
        self._failed: str | None = None
        self._slow_at: float | None = None
        self._starting = threading.Lock()
        self._behind: threading.Thread | None = None

    def ask(self, settings: Settings, feature: str) -> tuple[str, ...]:
        with self._lock:
            kept = self._kept(feature)
            if kept is not None:
                return kept
            try:
                self._answer = _from_a_running_child() or self._one_shot(settings)
                return self._answer
            except SlowStart as error:
                self._slow_at = time.monotonic()
                log.warning("ml.runtime.slow_start", detail=str(error))
                raise DeviceUnavailable(runtime_was_slow(feature)) from error
            except (DeviceUnavailable, RuntimeError) as error:
                self._failed = str(error)
                log.error("ml.runtime.wont_start", detail=self._failed)
                raise DeviceUnavailable(runtime_wont_start(feature, self._failed)) from error

    def look(self, settings: Settings, feature: str) -> tuple[str, ...] | None:
        """The answer kept, or None while there is none yet, and never a wait: with nothing kept
        the question is asked behind, once. A failure kept is raised, as `ask` raises it."""
        kept = self._kept(feature)
        if kept is None:
            self._ask_behind(settings, feature)
        return kept

    def _ask_behind(self, settings: Settings, feature: str) -> None:
        def asked() -> None:
            # Kept and logged by `ask`; the next look says it.
            with contextlib.suppress(DeviceUnavailable):
                self.ask(settings, feature)

        with self._starting:
            if self._behind is None or not self._behind.is_alive():
                self._behind = threading.Thread(target=asked, name="ml-devices", daemon=True)
                self._behind.start()

    def _kept(self, feature: str) -> tuple[str, ...] | None:
        """The answer kept, or None where the runtime is to be asked; a failure kept is raised."""
        if self._answer is not None:
            return self._answer
        if self._failed is not None:
            raise DeviceUnavailable(runtime_wont_start(feature, self._failed))
        slow_at = self._slow_at
        if slow_at is not None and time.monotonic() - slow_at < SLOW_START_HOLD_SECONDS:
            raise DeviceUnavailable(runtime_was_slow(feature))
        return None

    def known(self) -> tuple[str, ...] | None:
        """The answer already kept, or None: never starts a process, so a screen may ask."""
        return self._answer

    def forget(self) -> None:
        """Ask again next time, of a fresh child: a runtime was installed or removed."""
        with self._lock:
            self._answer = None
            self._failed = None
            self._slow_at = None
            _RUNNING.clear()


def _from_a_running_child() -> tuple[str, ...] | None:
    for runner in list(_RUNNING):
        # A child that stopped for its own reasons says nothing about the runtime: a new one does.
        with contextlib.suppress(DeviceUnavailable, RuntimeError):
            answer = runner.devices()
            if answer is not None:
                return answer
    return None


#: The one door to the device question, for every feature.
DEVICES = DeviceQuestion()


@waits_on_storage
def devices_here(settings: Settings, feature: str = _ANONYMOUS) -> tuple[str, ...]:
    """Which backends the runtime offers on this device, or `DeviceUnavailable` saying it can't
    start here, in the feature's words."""
    return DEVICES.ask(settings, feature)


def devices_known(settings: Settings, feature: str = _ANONYMOUS) -> tuple[str, ...] | None:
    """`devices_here` for a screen: None while the runtime has not answered yet, without waiting."""
    return DEVICES.look(settings, feature)


def forget_devices() -> None:
    DEVICES.forget()
