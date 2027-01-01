# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: A CUDA context once lost is dead for its process, where every later call fails and nothing exits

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
_CHILD_LOG = get_logger("sift.kernel.ml.worker")
_LEVELS = frozenset({"debug", "info", "warning", "error", "critical"})


def _record(line: str | bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) and isinstance(record.get("event"), str) else None


def relay_line(line: str, pid: int | None) -> None:
    record = _record(line)
    if record is None:
        _CHILD_LOG.warning("ml.child.said", child_pid=pid, line=line)
        return
    event = record.pop("event")
    level = record.pop("level", "info")
    record.pop("timestamp", None)
    said = getattr(_CHILD_LOG, level if level in _LEVELS else "info")
    said(event, child_pid=pid, **record)


_OBJECT_AT_THE_END = re.compile(rb'\{"[ -~]*\}\r?\n?\Z')


def _wide(said: bytes) -> bool:
    return b"\x00" in said[1:] or said.startswith(codecs.BOM_UTF16_LE)


def _lead(said: bytes) -> int:
    return int(said[::2].count(0) > said[1::2].count(0))


def _text_of(said: bytes) -> str:
    if not _wide(said):
        return said.removeprefix(b"\x00").decode("utf-8", "backslashreplace")
    lead = _lead(said)
    before = said[:lead].strip(b"\x00").decode("utf-8", "backslashreplace")
    words = said[lead:].decode("utf-16-le", "backslashreplace")
    return before + words.removeprefix("\ufeff")


def _record_behind(said: bytes) -> int:
    found = _OBJECT_AT_THE_END.search(said)
    if found is None or not found.start() or _record(found[0]) is None:
        return 0
    return found.start()


def lines_of(pipe: IO[bytes]) -> Iterator[str]:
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
            said += (after := pipe.read(1))
            if after not in (b"", b"\x00"):
                held = said
                continue
        yield _text_of(said)
    if held:
        yield _text_of(held)


def relay(pipe: IO[bytes] | None, pid: int | None) -> None:
    if pipe is None:
        return
    with contextlib.suppress(OSError, ValueError):
        for said in lines_of(pipe):
            line = said.strip()
            if line:
                relay_line(line, pid)


WORKER_MODULE = "sift.kernel.ml.worker"


def worker_command(*arguments: str) -> list[str]:
    return [sys.executable, "-I", "-m", WORKER_MODULE, *arguments]


def _secret(field: Any) -> bool:
    return "SecretStr" in str(field.annotation)


def worker_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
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


DEVICES_FLAG = "--devices"

DEVICES_TIMEOUT_SECONDS = 60.0

SLOW_START_HOLD_SECONDS = 60.0

LOST_DEVICE_HOLD_SECONDS = 60.0

ANSWER_TIMEOUT_SECONDS = 600.0

_HEADER = struct.Struct(">I")

_RECORDS: dict[str, type[Weight | HardwareReport | SharedArray]] = {
    "$weight": Weight,
    "$hardware": HardwareReport,
    "$shared": SharedArray,
}


class _Frame:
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
    if isinstance(value, dict):
        if len(value) == 1:
            (mark, inner), *_ = value.items()
            if mark == "$array":
                return arrays[int(inner)]
            if mark in _RECORDS:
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
        pipe.write(one.reshape(-1).view(np.uint8))
    pipe.flush()


def _exactly(pipe: IO[bytes], length: int) -> bytes | None:
    body = pipe.read(length)
    return body if len(body) == length else None


def receive(pipe: IO[bytes]) -> dict[str, Any] | None:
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
    def __init__(self, feature: str, how: str) -> None:
        super().__init__(
            f"The model stopped unexpectedly while {feature} was using it ({how}). Sift starts"
            " it again the next time a task needs it."
        )
        self.how = how


def _count_as_own(child: subprocess.Popen[bytes], pid: int | None = None) -> None:
    if not in_a_job(child):
        device_load.own_child(child, pid)


class ChildRunner:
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
        self._lost_at: float | None = None
        self._lost_why: str | None = None
        self._aside = False
        self._pid = 0
        self._runs_on: str | None = None
        self._weights: dict[str, Weight] = {}
        self._rows: dict[str, int] = {}
        self._loading: Weight | None = None

    @property
    def device(self) -> str:
        return self._device

    @property
    def runs_on(self) -> str | None:
        return self._runs_on

    def group_size(self, weight: Weight) -> int:
        on = self._runs_on
        if on is None or on == "cpu":
            return 1
        rows = self._rows.get(weight.id)
        return rows if rows is not None else tuned.chosen(weight, on, self._hardware).rows

    @property
    def broken(self) -> str | None:
        if self._lost_at is None:
            return None
        if time.monotonic() - self._lost_at >= LOST_DEVICE_HOLD_SECONDS:
            self._lost_at = None
            self._lost_why = None
            return None
        return self._lost_why

    @contextlib.contextmanager
    def _free(self) -> Iterator[None]:
        if not self._lock.acquire(blocking=False):
            asked = time.perf_counter()
            self._lock.acquire()
            note_model_wait(asked, time.perf_counter())
        try:
            yield
        finally:
            self._lock.release()

    def load(self, weight: Weight) -> Loaded:
        from sift.kernel.jobs.time_left import loaded as loaded_now

        with self._free():
            held = self.broken
            if held is not None:
                raise DeviceUnavailable(held)
            existing = self._loaded.get(weight.id)
            if existing is not None:
                return existing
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
        return [np.asarray(one) for one in self._run(loaded, blob, outputs, share=False)]

    def run_shared(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[SharedBlock]:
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
        with timing_hook("ml.run", level="debug", feature=self._feature) as timing, self._free():
            timing.acquired()
            if loaded.weight.id not in self._loaded:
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
        if self._child is None:
            raise OSError("the model process has ended")
        send(_pipes(self._child)[0], frame)

    def encode(self, weight: Weight, text: str) -> tuple[list[int], int]:
        with self._free():
            answer = self._ask({"op": "encode", "weight": weight, "text": text})
        return [int(one) for one in answer["ids"]], int(answer["eos"])

    @waits_on_storage
    def peak_memory(self) -> int | None:
        with self._lock:
            return read_peak(self._child)

    @waits_on_storage
    def unload(self) -> None:
        with self._lock:
            self._loaded.clear()
            self._weights.clear()
            self._rows.clear()
            self._end()

    def _ask(self, frame: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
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
        self._end(patience=0)
        self._lost_at = None
        self._lost_why = None
        FELL_BACK[self._feature] = (
            f"The GPU stopped working for {self._feature} ({why}). Sift uses the CPU until you"
            " restart Sift."
        )
        log.warning("ml.device.fell_back", feature=self._feature, detail=why)

    def _ask_once(self, frame: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        child = self._child
        if child is None:
            with GROUP.let_through(foreground.serving()):
                child = self._start()
        stdin, stdout = _pipes(child)
        limit = ANSWER_TIMEOUT_SECONDS if timeout is None else timeout
        try:
            with GROUP.let_through(foreground.serving()):
                patience = patience_with(child, limit)
                send(stdin, frame)
                answer = answer_within(stdout, limit, longer=patience.longer)
        except TimeoutError:
            self._end(patience=0)
            raise DeviceUnavailable(
                f"The model for {self._feature} didn't respond within {limit:.0f} seconds, so Sift"
                " stopped it. Sift starts it again the next time a task needs it."
            ) from None
        except (OSError, ValueError, KeyError, TypeError) as error:
            self._end()
            raise DeviceUnavailable(
                f"The model stopped unexpectedly while {self._feature} was using it ({error})."
                " Sift starts it again the next time a task needs it."
            ) from error
        if answer is None:
            self._end()
            raise ChildStopped(self._feature, how_it_ended(child.returncode))
        if not self._aside:
            step_aside(child)
            own = PriorityHandle(self._pid)
            own.step_aside()
            own.close()
            self._aside = True
        if "error" not in answer or answer.get("kind") == "step":
            return answer
        why = str(answer["error"])
        if answer.get("kind") == "weight":
            raise WeightError(why)
        if answer.get("kind") == "memory":
            raise OutOfMemory(why)
        if answer.get("kind") == "device":
            lost = self._runs_on or self._device
            self._end()
            self._lost_at = time.monotonic()
            self._lost_why = (
                f"{_DEVICES.get(lost, ('', lost))[1]} stopped responding ({why}). Sift tries the"
                " GPU again in a minute."
            )
            log.error("ml.device.lost", device=self._device, feature=self._feature, detail=why)
            raise DeviceLost(self._lost_why)
        raise RuntimeError(why)

    def _settled(self) -> str:
        if self._device != AUTO:
            return self._device
        if self._feature in FELL_BACK:
            return "cpu"
        try:
            available = devices_here(self._store.settings, self._feature)
        except DeviceUnavailable:
            return "cpu"
        card = settle(self._device, self._hardware, available)
        if card == "cpu":
            return card
        named = [*self._weights.values(), *([self._loading] if self._loading else [])]
        return tuned.automatic(named, card, self._hardware) or card

    def _start(self) -> subprocess.Popen[bytes]:
        runs_on = self._settled()
        argv = [*launch_prefix(Priority.BACKGROUND), *worker_command()]

        def start(paused: int) -> subprocess.Popen[bytes]:
            return subprocess.Popen(  # noqa: S603
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=worker_environment(),
                creationflags=creation_flags(Priority.BACKGROUND) | paused,
            )

        try:
            child = started_contained(start, background=True)
        except OSError as error:
            raise DeviceUnavailable(f"Sift couldn't start the model ({error}).") from error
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
                    "log_level": level_name(),
                    "redact_personal": redacts_personal(),
                },
            )
            answer = answer_within(stdout, ANSWER_TIMEOUT_SECONDS, longer=patience.longer)
        except (TimeoutError, OSError, ValueError, KeyError, TypeError) as error:
            self._end(patience=0)
            why = str(error) or type(error).__name__
            raise DeviceUnavailable(f"The model didn't respond ({why}).") from error
        if answer is None or "error" in answer:
            self._end()
            why = "it exited" if answer is None else str(answer["error"])
            raise DeviceUnavailable(f"Sift couldn't start the model ({why}).")
        self._pid = int(answer.get("pid") or child.pid)
        _count_as_own(child, self._pid)
        self._runs_on = runs_on
        log.info("ml.child.started", pid=child.pid, device=runs_on, feature=self._feature)
        return child

    def devices(self) -> tuple[str, ...] | None:
        if not self._lock.acquire(blocking=False):
            return None
        try:
            if self._child is None:
                return None
            return tuple(self._ask_once({"op": "devices"})["devices"])
        finally:
            self._lock.release()

    def _end(self, *, patience: float = 5.0) -> None:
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
    box: list[dict[str, Any] | BaseException | None] = []

    def read() -> None:
        try:
            box.append(receive(pipe))
        except BaseException as error:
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
    assert child.stdin is not None and child.stdout is not None  # noqa: S101
    return child.stdin, child.stdout


_RUNNING: weakref.WeakSet[ChildRunner] = weakref.WeakSet()

FELL_BACK: dict[str, str] = {}


def runtime_wont_start(feature: str, why: str) -> str:
    return (
        f"{feature} can't run because Sift couldn't start its models ({why}). Restart Sift"
        " to try again."
    )


STILL_CHECKING = "Sift is checking whether the models can use the GPU."


def runtime_was_slow(feature: str) -> str:
    return (
        f"{feature} can't run right now because its models didn't start within "
        f"{DEVICES_TIMEOUT_SECONDS:.0f} seconds. Sift tries again in a minute."
    )


class SlowStart(DeviceUnavailable):
    pass


def how_it_ended(code: int) -> str:
    if code < 0:
        return f"it was ended by signal {-code}"
    return f"it stopped with code 0x{code:08X}" if code > 0xFFFF else f"it stopped with code {code}"


def _one_shot(settings: Settings) -> tuple[str, ...]:
    argv = [
        *launch_prefix(Priority.NORMAL),
        *worker_command(DEVICES_FLAG, str(settings.data_dir), str(settings.cache_dir)),
    ]

    def start(paused: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(  # noqa: S603
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=worker_environment(),
            creationflags=creation_flags(Priority.NORMAL) | paused,
        )

    try:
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
        kept = self._kept(feature)
        if kept is None:
            self._ask_behind(settings, feature)
        return kept

    def _ask_behind(self, settings: Settings, feature: str) -> None:
        def asked() -> None:
            with contextlib.suppress(DeviceUnavailable):
                self.ask(settings, feature)

        with self._starting:
            if self._behind is None or not self._behind.is_alive():
                self._behind = threading.Thread(target=asked, name="ml-devices", daemon=True)
                self._behind.start()

    def _kept(self, feature: str) -> tuple[str, ...] | None:
        if self._answer is not None:
            return self._answer
        if self._failed is not None:
            raise DeviceUnavailable(runtime_wont_start(feature, self._failed))
        slow_at = self._slow_at
        if slow_at is not None and time.monotonic() - slow_at < SLOW_START_HOLD_SECONDS:
            raise DeviceUnavailable(runtime_was_slow(feature))
        return None

    def known(self) -> tuple[str, ...] | None:
        return self._answer

    def forget(self) -> None:
        with self._lock:
            self._answer = None
            self._failed = None
            self._slow_at = None
            _RUNNING.clear()


def _from_a_running_child() -> tuple[str, ...] | None:
    for runner in list(_RUNNING):
        with contextlib.suppress(DeviceUnavailable, RuntimeError):
            answer = runner.devices()
            if answer is not None:
                return answer
    return None


DEVICES = DeviceQuestion()


@waits_on_storage
def devices_here(settings: Settings, feature: str = _ANONYMOUS) -> tuple[str, ...]:
    return DEVICES.ask(settings, feature)


def devices_known(settings: Settings, feature: str = _ANONYMOUS) -> tuple[str, ...] | None:
    return DEVICES.look(settings, feature)


def forget_devices() -> None:
    DEVICES.forget()
