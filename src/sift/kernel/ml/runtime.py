# SPDX-License-Identifier: AGPL-3.0-or-later
"""Loading a model and running it, on a device chosen when it is loaded.

The runtime loads only in the model process; a missing device fails, never falls back."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

import numpy as np

from sift.kernel.budget import STEP_BACK_SHARE, WHOLE_DEVICE
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.ml.weights import Weight, WeightStore

if TYPE_CHECKING:
    from sift.kernel.config import Settings
    from sift.kernel.ml.steps import Picture, Step

log = get_logger(__name__)


class DeviceUnavailable(Exception):
    """A device was asked for and cannot be used. The message names it and says why."""


class DeviceLost(DeviceUnavailable):
    """The device stopped answering under a session; the queue holds work that needs it."""


class OutOfMemory(RuntimeError):
    """The card refused a run of several rows for memory: the rows are read again fewer at a
    time, and the card is not lost. One row refused is a lost card (`Runner.run`)."""


#: How the runtimes word a card's refusal for memory, lower case. A card removed or hung
#: (DXGI_ERROR_DEVICE_REMOVED, _HUNG, _RESET: 0x887a0005 to 7) is a lost card, never this.
_MEMORY_WORDS = (
    "out of memory",
    "failed to allocate",
    "e_outofmemory",
    "0x8007000e",
    "cudaerrormemoryallocation",
)
_LOST_WORDS = ("0x887a0005", "0x887a0006", "0x887a0007")


def refused_for_memory(said: str) -> bool:
    """Whether a runtime's error is a refusal for memory and not a lost card."""
    words = said.lower()
    if any(one in words for one in _LOST_WORDS):
        return False
    return any(one in words for one in _MEMORY_WORDS)


class StepFailed(RuntimeError):
    """A preparation step raised: `kind` is its error's class name, the message its words."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


def _device_errors(onnxruntime: Any) -> tuple[type[BaseException], ...]:
    """The runtime's own failure classes, named as they share no base, plus `RuntimeError`."""
    state = getattr(getattr(onnxruntime, "capi", None), "onnxruntime_pybind11_state", None)
    named = tuple(
        getattr(state, name)
        for name in ("EPFail", "RuntimeException", "Fail", "EngineError")
        if state is not None and hasattr(state, name)
    )
    return (*named, RuntimeError)


#: What each device needs, as the runtime names it; `cpu` is always there, so absent. In the
#: order `auto` tries them: the NVIDIA runtime is the one proved on a card here.
_DEVICES: dict[str, tuple[str, str]] = {
    "nvidia": ("CUDAExecutionProvider", "an NVIDIA graphics card"),
    "amd": ("DmlExecutionProvider", "an AMD GPU"),
}

#: The GPU if this machine has one that works, else the processor; settled when a model loads.
AUTO = "auto"

#: Every device a setting offers and its label, beside the table above so the features share it.
_OFFERED: dict[str, str] = {
    AUTO: "Automatic",
    "cpu": "CPU",
    "nvidia": "NVIDIA GPU",
    "amd": "AMD GPU",
}
DEVICES: tuple[str, ...] = tuple(_OFFERED)
DEVICE_LABELS: tuple[str, ...] = tuple(_OFFERED.values())
#: What a feature runs on when nobody chose: never a download, as `auto` takes only what is here.
DEFAULT_DEVICE = AUTO
#: The release whose update made Automatic the default, for its line on History.
DEFAULT_DEVICE_SINCE = "0.2.5"
#: Each device setting's help line, shared so the three features say it alike.
DEVICE_HELP = (
    "Automatic uses the GPU where this device has one Sift can use, and the CPU otherwise. "
    "You can't choose a GPU Sift can't reach."
)

#: Checked against each other at import, so no menu item fails only when picked.
if set(_DEVICES) - set(_OFFERED):  # pragma: no cover - a declaration error, caught at import
    raise RuntimeError(f"devices with no menu entry: {sorted(set(_DEVICES) - set(_OFFERED))}")
if set(_OFFERED) - set(_DEVICES) != {"cpu", AUTO}:  # pragma: no cover - same
    raise RuntimeError(
        f"menu entries with nothing driving them: "
        f"{sorted(set(_OFFERED) - set(_DEVICES) - {'cpu', AUTO})}"
    )

#: Vague rather than wrong; every real caller passes its own word.
_ANONYMOUS = "This feature"

#: Where to turn the card on, shared by the disclosure and the refusal so they point alike.
_WHERE_TO_TURN_IT_ON = "under GPU in Settings > Performance"

DEVICE_DISCLOSURE = (
    "Automatic uses the GPU once its runtime is here, and the CPU otherwise; a GPU built into "
    "the CPU is never chosen by itself. If the GPU fails or runs out of memory, Sift carries on "
    "with the CPU and says so. Sift ships only the CPU's runtime; it can download the GPU's "
    f"{_WHERE_TO_TURN_IT_ON}: about 1.3 GB for an NVIDIA GPU, about 25 MB for an AMD GPU, kept "
    "next to your libraries so an update doesn't remove it. It needs a current driver, and "
    "nothing else installed by hand."
)


def _unknown_device(device: str) -> str:
    return (
        f"{device!r} is not a device Sift knows how to use. Choose the processor, or a "
        f"supported card: {', '.join(sorted(_DEVICES))}."
    )


def present(device: str, hardware: HardwareReport) -> bool:
    """Whether the card a device names is in this machine (the startup probe's answer)."""
    if device == "nvidia":
        return hardware.cuda
    if device == "amd":
        return hardware.dml_device is not None
    return device == "cpu"


def settle(device: str, hardware: HardwareReport, available: Sequence[str]) -> str:
    """The device a setting means here now: `auto` as the first card present whose runtime is
    here, else the processor; any other value as it was chosen, never second-guessed."""
    if device != AUTO:
        return device
    for card, (provider, _description) in _DEVICES.items():
        if present(card, hardware) and provider in available:
            return card
    return "cpu"


def card_name(device: str, hardware: HardwareReport) -> str | None:
    """What the card behind a device calls itself, for a screen; None for the processor."""
    if device == "nvidia":
        return next((one.name for one in hardware.gpu_cards if one.can_compute and one.name), None)
    if device == "amd":
        return hardware.dml_card
    return None


def runs_on_words(device: str, hardware: HardwareReport) -> str:
    """A settled device as a screen says it: `GPU: <the card's own name>`, or `CPU`."""
    if device == "cpu":
        return "CPU"
    name = card_name(device, hardware)
    return f"GPU: {name}" if name else "GPU"


def why_unusable(device: str, available: Sequence[str], *, feature: str = _ANONYMOUS) -> str | None:
    """Why this device cannot be used on this installation, or None; asked when it is chosen."""
    entry = _DEVICES.get(device)
    if entry is None:
        return None if device in ("cpu", AUTO) else _unknown_device(device)
    provider, description = entry
    if provider in available:
        return None
    return (
        f"{feature} cannot use {description} yet: the runtime that drives it is not installed. "
        f"Sift can fetch it for you {_WHERE_TO_TURN_IT_ON}, "
        f"and this setting will take the card once it has."
    )


def resolve_provider(
    device: str,
    hardware: HardwareReport,
    available: Sequence[str],
    *,
    feature: str = _ANONYMOUS,
) -> list[str]:
    """The runtime backends to load on, or a failure: no device, or no driving software."""
    device = settle(device, hardware, available)
    if device == "cpu":
        return ["CPUExecutionProvider"]

    entry = _DEVICES.get(device)
    if entry is None:
        raise DeviceUnavailable(_unknown_device(device))
    provider, description = entry

    if not present(device, hardware):
        raise DeviceUnavailable(
            f"{feature} was set to use {description}, and none is visible to Sift. If this "
            "machine has one, its driver has to be installed and working. Set the device "
            "back to the processor to carry on without it."
        )
    refusal = why_unusable(device, available, feature=feature)
    if refusal is not None:
        raise DeviceUnavailable(refusal)
    # The processor behind the device covers single operations it cannot do; not a fallback.
    return [provider, "CPUExecutionProvider"]


#: A measured cap; see `session_threads`.
MOST_DEVICE_THREADS = 4


def session_threads(device: str, cpu_count: int) -> int:
    """Threads per loaded model: one on the processor, half the machine up to four on a card.

    On a card they run what the card cannot, and one throttles it; never past the step back."""
    if device == "cpu":
        return 1
    stepped = cpu_count * STEP_BACK_SHARE // WHOLE_DEVICE
    return max(1, min(MOST_DEVICE_THREADS, cpu_count // 2, stepped))


#: Loads the native libraries; set only in the model process, so `Runner` refuses elsewhere.
loader: ModuleType | None = None


def _native() -> ModuleType:
    if loader is None:
        raise DeviceUnavailable("The model runtime is loaded only in the model process.")
    return loader


def _runtime(settings: Settings, device: str = "cpu") -> Any:
    """The runtime for a device: the first one imported in a process is the one it keeps."""
    return _native().load_runtime(settings, device)


def corrected(weight: Weight, model: bytes) -> bytes:
    """The model with the declaration its publisher got wrong put right, for DirectML; the bytes
    as they are where nothing is declared wrong. Found by its exact bytes, once, or refused."""
    if not weight.declared:
        return model
    wrong = bytes.fromhex(weight.declared)
    found = model.count(wrong)
    if found != 1:
        raise DeviceUnavailable(
            f"The {weight.role} model ({weight.id}) isn't the file Sift corrects for an AMD GPU: "
            f"what it corrects is there {found} times, not once. Choose the CPU for this feature."
        )
    return model.replace(wrong, bytes.fromhex(weight.corrected))


def batch_declared_wrongly(weight: Weight, session: Any) -> None:
    """Refuse a model that takes any number of rows but says it answers one: DirectML plans its
    work from what is declared and fails on the second row (Sift corrects the models it knows)."""
    first = session.get_inputs()[0].shape
    if not first or isinstance(first[0], int):
        return
    if any(output.shape and isinstance(output.shape[0], int) for output in session.get_outputs()):
        raise DeviceUnavailable(
            f"The {weight.role} model ({weight.id}) takes any number of rows but says it answers "
            "one, which an AMD GPU can't run. Choose the CPU for this feature."
        )


def device_refusal(feature: str) -> Callable[[Any], str | None]:
    """Why a `*.device` setting may not take this value, or None: the `refuse` hook.

    Not a validator, which would rewrite a stored card to the processor on every read."""

    def check(value: Any) -> str | None:
        # The processor needs no lookup, which keeps the runtime unimported for most installs;
        # Automatic never refuses, as it settles on the processor where no card can be used.
        if value in ("cpu", AUTO):
            return None
        from sift.kernel.config import get_settings
        from sift.kernel.ml.child import devices_here

        try:
            available = devices_here(get_settings(), feature)
        except DeviceUnavailable as refused:
            return str(refused)
        return why_unusable(value, available, feature=feature)

    return check


@dataclass(frozen=True, slots=True)
class Loaded:
    """A model that is ready to be run, and what it was loaded from."""

    weight: Weight
    session: Any
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    device: str


#: On DirectML a model whose sizes are fixed (`Weight.fixed_sizes`) reads a group through a
#: second session fixed at this many rows, a shorter group padded up to it, until the model's own
#: figures are measured (`ml.tuned`, carried on `Weight.group_rows` and `Weight.pad_from`). 8
#: cost 18.4 ms on a 7800 XT and one costs 5.0, so padding pays from 4 rows.
DML_GROUP = 8
DML_PAD_FROM = 4


def _group_figures(weight: Weight) -> tuple[int, int]:
    """The rows a group is read at on DirectML and the fewest rows padded up to them (0: never)."""
    if weight.group_rows <= 0:
        return DML_GROUP, DML_PAD_FROM
    return weight.group_rows, weight.pad_from if weight.group_rows > 1 else 0


class Runner:
    """Holds the loaded models, kept per feature per process, one thread per session."""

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
        self._loaded: dict[str, Loaded] = {}
        #: DirectML's sessions fixed at `DML_GROUP` rows, opened when a group first comes; None
        #: where opening one failed (for memory, most likely), so groups go one at a time.
        self._groups: dict[str, Loaded | None] = {}
        self._vocabularies: dict[str, Any] = {}
        self._lock = threading.Lock()
        #: Why the device is dead, for the life of the process: a lost context never comes back.
        self._broken: str | None = None

    @property
    def device(self) -> str:
        return self._device

    @property
    def broken(self) -> str | None:
        """Why the device stopped answering, or None while it has not."""
        return self._broken

    @property
    def runs_on(self) -> str | None:
        """The device work runs on; None while Automatic has not settled, before a model loads."""
        return None if self._device == AUTO else self._device

    def group_size(self, weight: Weight) -> int:
        """How many pictures `weight` reads in one run here: as measured (`ml.tuned`), one on
        the processor."""
        from sift.kernel.ml import tuned  # the tuned figures name `gather`, which names this

        if self._device not in ("nvidia", "amd"):
            return 1
        return tuned.chosen(weight, self._device, self._hardware).rows

    def load(self, weight: Weight) -> Loaded:
        """Load one verified model once; refused after the device has died."""
        with self._lock:
            if self._broken is not None:
                raise DeviceUnavailable(self._broken)
            existing = self._loaded.get(weight.id)
            if existing is not None:
                return existing

            self._store.verify(weight)
            path = self._store.path_of(weight)
            loaded = self._open(weight, path)
            self._loaded[weight.id] = loaded
            log.info(
                "ml.model.loaded",
                namespace=self._store.namespace,
                weight=weight.id,
                revision=weight.revision,
                device=self._device,
            )
            return loaded

    def _open(self, weight: Weight, path: Path, *, rows: int = 1) -> Loaded:
        onnxruntime = _runtime(self._store.settings, self._device)
        available = onnxruntime.get_available_providers()
        # Settled here too, so a runner built in this process with `auto` loads somewhere real.
        self._device = settle(self._device, self._hardware, available)

        providers = resolve_provider(self._device, self._hardware, available, feature=self._feature)
        options = onnxruntime.SessionOptions()
        threads = session_threads(self._device, self._hardware.cpu_count)
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = threads
        # Startup chatter nobody running Sift can act on.
        options.log_severity_level = 3
        chosen: list[Any] = list(providers)
        model: str | bytes = str(path)
        if self._device == "amd":
            # DirectML takes neither a memory pattern nor parallel execution, and its adapter is
            # named, never left to its default: device 0 may be the chip built into the processor.
            options.enable_mem_pattern = False
            options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
            chosen[0] = (providers[0], {"device_id": str(self._hardware.dml_device)})
            for at, size in enumerate(weight.fixed_sizes):
                name, _, value = size.partition("=")
                # The first fixed size is the rows (`Weight.fixed_sizes`).
                options.add_free_dimension_override_by_name(name, rows if at == 0 else int(value))
            model = corrected(weight, path.read_bytes())
        # No fallback at either moment the runtime would make one; a missing device fails.
        try:
            session = onnxruntime.InferenceSession(
                model, options, providers=chosen, enable_fallback=False
            )
        except _device_errors(onnxruntime) as error:
            if self._device == "cpu":
                raise
            raise DeviceUnavailable(
                f"{_DEVICES[self._device][1]} could not open a model ({error}). Set the device "
                "to the processor, or check the card's driver."
            ) from error
        # Read back, never assumed: the first backend must be the one asked for.
        opened = tuple(session.get_providers())
        if not opened or opened[0] != providers[0]:
            raise DeviceUnavailable(
                f"{_DEVICES.get(self._device, ('', self._device))[1]} was asked for and the model "
                f"opened on {opened[0] if opened else 'nothing'} instead. Set the device to the "
                "processor, or check the card's driver."
            )
        if self._device == "amd":
            batch_declared_wrongly(weight, session)
        return Loaded(
            weight=weight,
            session=session,
            inputs=tuple(item.name for item in session.get_inputs()),
            outputs=tuple(item.name for item in session.get_outputs()),
            device=self._device,
        )

    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        """Run one input through a model; a device failure marks it dead and drops every session."""
        from sift.kernel.jobs.time_left import made_with

        made_with(f"{loaded.weight.id}@{self._device}x{self.group_size(loaded.weight)}")
        try:
            names = list(loaded.outputs) if outputs is None else list(outputs)
            if self._device == "amd" and loaded.weight.fixed_sizes and len(blob) > 1:
                return self._run_rows(loaded, blob, names)
            return list(loaded.session.run(names, {loaded.inputs[0]: blob}))
        except _device_errors(_runtime(self._store.settings, self._device)) as error:
            if self._device == "cpu":
                raise
            if len(blob) > 1 and refused_for_memory(str(error)):
                raise OutOfMemory(
                    f"The card had no memory for {len(blob)} rows at once ({error})."
                ) from error
            self._broken = (
                f"{_DEVICES.get(self._device, ('', self._device))[1]} stopped answering "
                f"({error}). Restart Sift to use it again; until then nothing runs on it."
            )
            log.error(
                "ml.device.lost", device=self._device, feature=self._feature, detail=str(error)
            )
            self.unload()
            raise DeviceLost(self._broken) from error

    def step(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        """A preparation step in this process, with this runner's models (`ml.steps`)."""
        from sift.kernel.ml import steps

        def infer(
            weight: Weight, blob: np.ndarray, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            return self.run(self.load(weight), blob, outputs=outputs)

        return steps.run_here(step, picture, params, infer=infer)

    def encode(self, weight: Weight, text: str) -> tuple[list[int], int]:
        """Text as the symbols of a vocabulary file, and that vocabulary's end symbol."""
        with self._lock:
            vocabulary = self._vocabularies.get(weight.id)
            if vocabulary is None:
                self._store.verify(weight)
                vocabulary = _native().load_vocabulary(self._store.path_of(weight))
                self._vocabularies[weight.id] = vocabulary
                log.info("ml.vocabulary.loaded", weight=weight.id, revision=weight.revision)
        return [int(one) for one in vocabulary.encode(text)], int(vocabulary.eos_id())

    def _run_rows(self, loaded: Loaded, blob: np.ndarray, names: list[str]) -> list[np.ndarray]:
        """Several rows through a model whose sizes DirectML holds fixed: a group's rows at a
        time through the group's session, a short group padded from `pad_from` rows, fewer rows
        one at a time (`_group_figures`)."""
        rows, pad_from = _group_figures(loaded.weight)
        answered: list[list[np.ndarray]] = []
        for start in range(0, len(blob), rows):
            part = blob[start : start + rows]
            grouped = rows > 1 and (len(part) == rows or 0 < pad_from <= len(part))
            group = self._group_of(loaded.weight) if grouped else None
            if group is None:
                answered.extend(
                    loaded.session.run(names, {loaded.inputs[0]: part[row : row + 1]})
                    for row in range(len(part))
                )
                continue
            padding = np.zeros((rows - len(part), *part.shape[1:]), part.dtype)
            try:
                whole = group.session.run(names, {group.inputs[0]: np.concatenate([part, padding])})
            except _device_errors(_runtime(self._store.settings, self._device)) as error:
                if not refused_for_memory(str(error)):
                    raise
                # No room for the group's session to run: one row at a time from here on.
                log.warning("ml.group.no_memory", weight=loaded.weight.id, detail=str(error))
                with self._lock:
                    self._groups[loaded.weight.id] = None
                answered.extend(
                    loaded.session.run(names, {loaded.inputs[0]: part[row : row + 1]})
                    for row in range(len(part))
                )
                continue
            answered.append([np.asarray(one)[: len(part)] for one in whole])
        return [np.concatenate([one[at] for one in answered]) for at in range(len(names))]

    def _group_of(self, weight: Weight) -> Loaded | None:
        """The session fixed at a group's rows, opened once; None, and said once, where it
        could not be opened: the pass goes on one row at a time."""
        with self._lock:
            if weight.id in self._groups:
                return self._groups[weight.id]
            try:
                group: Loaded | None = self._open(
                    weight, self._store.path_of(weight), rows=_group_figures(weight)[0]
                )
            except DeviceUnavailable as refused:
                group = None
                log.warning(
                    "ml.group.refused", weight=weight.id, device=self._device, detail=str(refused)
                )
            self._groups[weight.id] = group
            return group

    def unload(self) -> None:
        """Drop every session. Called when a feature is switched off, so the memory goes back."""
        with self._lock:
            self._loaded.clear()
            self._groups.clear()
            self._vocabularies.clear()
