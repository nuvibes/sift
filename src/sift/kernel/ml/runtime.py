# SPDX-License-Identifier: AGPL-3.0-or-later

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
from sift.kernel.threads import waits_on_storage

if TYPE_CHECKING:
    from sift.kernel.config import Settings
    from sift.kernel.ml.steps import Picture, Step

log = get_logger(__name__)


class DeviceUnavailable(Exception):
    pass


class DeviceLost(DeviceUnavailable):
    pass


class OutOfMemory(RuntimeError):
    pass


_MEMORY_WORDS = (
    "out of memory",
    "failed to allocate",
    "e_outofmemory",
    "0x8007000e",
    "cudaerrormemoryallocation",
)
_LOST_WORDS = ("0x887a0005", "0x887a0006", "0x887a0007")


def refused_for_memory(said: str) -> bool:
    words = said.lower()
    if any(one in words for one in _LOST_WORDS):
        return False
    return any(one in words for one in _MEMORY_WORDS)


class StepFailed(RuntimeError):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.message = message


def _device_errors(onnxruntime: Any) -> tuple[type[BaseException], ...]:
    state = getattr(getattr(onnxruntime, "capi", None), "onnxruntime_pybind11_state", None)
    named = tuple(
        getattr(state, name)
        for name in ("EPFail", "RuntimeException", "Fail", "EngineError")
        if state is not None and hasattr(state, name)
    )
    return (*named, RuntimeError)


_DEVICES: dict[str, tuple[str, str]] = {
    "nvidia": ("CUDAExecutionProvider", "an NVIDIA GPU"),
    "amd": ("DmlExecutionProvider", "an AMD GPU"),
}

AUTO = "auto"

_OFFERED: dict[str, str] = {
    AUTO: "Automatic",
    "cpu": "CPU",
    "nvidia": "NVIDIA GPU",
    "amd": "AMD GPU",
}
DEVICES: tuple[str, ...] = tuple(_OFFERED)
DEVICE_LABELS: tuple[str, ...] = tuple(_OFFERED.values())
DEFAULT_DEVICE = AUTO
DEFAULT_DEVICE_SINCE = "0.2.5"
DEVICE_HELP = "Choose whether to use the GPU or the CPU. The GPU is faster."
DEVICE_NOTES: dict[str, str] = {AUTO: "Uses the GPU if Sift supports it, and the CPU if it doesn't"}

if set(_DEVICES) - set(_OFFERED):  # pragma: no cover
    raise RuntimeError(f"devices with no menu entry: {sorted(set(_DEVICES) - set(_OFFERED))}")
if set(_OFFERED) - set(_DEVICES) != {"cpu", AUTO}:  # pragma: no cover
    raise RuntimeError(
        f"menu entries with nothing driving them: "
        f"{sorted(set(_OFFERED) - set(_DEVICES) - {'cpu', AUTO})}"
    )

_ANONYMOUS = "This feature"

_WHERE_TO_TURN_IT_ON = "in Settings > Performance"

DEVICE_DISCLOSURE = (
    "Automatic uses the GPU after you download GPU support, but not a GPU built into"
    " the CPU. If the GPU fails or runs out of memory, Sift uses the CPU and tells"
    f" you. You can download GPU support {_WHERE_TO_TURN_IT_ON}. It's about 1.3 GB for"
    " NVIDIA or 25 MB for AMD, needs an up-to-date driver, and stays installed when"
    " Sift updates."
)


def _unknown_device(device: str) -> str:
    return (
        f"{device!r} isn't a device Sift can use. Choose the CPU, or a supported GPU: "
        f"{', '.join(sorted(_DEVICES))}."
    )


def present(device: str, hardware: HardwareReport) -> bool:
    if device == "nvidia":
        return hardware.cuda
    if device == "amd":
        return hardware.dml_device is not None
    return device == "cpu"


def settle(device: str, hardware: HardwareReport, available: Sequence[str]) -> str:
    if device != AUTO:
        return device
    for card, (provider, _description) in _DEVICES.items():
        if present(card, hardware) and provider in available:
            return card
    return "cpu"


def card_name(device: str, hardware: HardwareReport) -> str | None:
    if device == "nvidia" and hardware.cuda:
        return next((one.name for one in hardware.gpu_cards if one.can_compute and one.name), None)
    if device == "amd":
        return hardware.dml_card
    return None


def runs_on_words(device: str, hardware: HardwareReport) -> str:
    if device == "cpu":
        return "CPU"
    name = card_name(device, hardware)
    return f"GPU: {name}" if name else "GPU"


def why_unusable(device: str, available: Sequence[str], *, feature: str = _ANONYMOUS) -> str | None:
    entry = _DEVICES.get(device)
    if entry is None:
        return None if device in ("cpu", AUTO) else _unknown_device(device)
    provider, description = entry
    if provider in available:
        return None
    return (
        f"You need to download GPU support {_WHERE_TO_TURN_IT_ON} before {feature} can use "
        f"{description}. Until then, choose Automatic or CPU."
    )


def resolve_provider(
    device: str,
    hardware: HardwareReport,
    available: Sequence[str],
    *,
    feature: str = _ANONYMOUS,
) -> list[str]:
    device = settle(device, hardware, available)
    if device == "cpu":
        return ["CPUExecutionProvider"]

    entry = _DEVICES.get(device)
    if entry is None:
        raise DeviceUnavailable(_unknown_device(device))
    provider, description = entry

    if not present(device, hardware):
        raise DeviceUnavailable(
            f"{feature} is set to use {description}, but Sift can't find it. Check its driver,"
            " or change the device to CPU."
        )
    refusal = why_unusable(device, available, feature=feature)
    if refusal is not None:
        raise DeviceUnavailable(refusal)
    return [provider, "CPUExecutionProvider"]


MOST_DEVICE_THREADS = 4


def session_threads(device: str, cpu_count: int) -> int:
    if device == "cpu":
        return 1
    stepped = cpu_count * STEP_BACK_SHARE // WHOLE_DEVICE
    return max(1, min(MOST_DEVICE_THREADS, cpu_count // 2, stepped))


loader: ModuleType | None = None


def _native() -> ModuleType:
    if loader is None:
        raise DeviceUnavailable("The model runtime is loaded only in the model process.")
    return loader


def _runtime(settings: Settings, device: str = "cpu") -> Any:
    return _native().load_runtime(settings, device)


def corrected(weight: Weight, model: bytes) -> bytes:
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
    # quirk: DirectML plans its work from the batch a model declares and fails on the second row of a wrong one
    first = session.get_inputs()[0].shape
    if not first or isinstance(first[0], int):
        return
    if any(output.shape and isinstance(output.shape[0], int) for output in session.get_outputs()):
        raise DeviceUnavailable(
            f"The {weight.role} model ({weight.id}) takes any number of rows but says it answers "
            "one, which an AMD GPU can't run. Choose the CPU for this feature."
        )


def device_refusal(feature: str) -> Callable[[Any], str | None]:

    def check(value: Any) -> str | None:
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
    weight: Weight
    session: Any
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    device: str


DML_GROUP = 8
DML_PAD_FROM = 4


def _group_figures(weight: Weight) -> tuple[int, int]:
    if weight.group_rows <= 0:
        return DML_GROUP, DML_PAD_FROM
    return weight.group_rows, weight.pad_from if weight.group_rows > 1 else 0


class Runner:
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
        self._groups: dict[str, Loaded | None] = {}
        self._vocabularies: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._broken: str | None = None

    @property
    def device(self) -> str:
        return self._device

    @property
    def broken(self) -> str | None:
        return self._broken

    @property
    def runs_on(self) -> str | None:
        return None if self._device == AUTO else self._device

    def group_size(self, weight: Weight) -> int:
        from sift.kernel.ml import tuned

        if self._device not in ("nvidia", "amd"):
            return 1
        return tuned.chosen(weight, self._device, self._hardware).rows

    def load(self, weight: Weight) -> Loaded:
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
        self._device = settle(self._device, self._hardware, available)

        providers = resolve_provider(self._device, self._hardware, available, feature=self._feature)
        options = onnxruntime.SessionOptions()
        threads = session_threads(self._device, self._hardware.cpu_count)
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = threads
        options.log_severity_level = 3
        chosen: list[Any] = list(providers)
        model: str | bytes = str(path)
        if self._device == "amd":
            # quirk: DirectML takes no memory pattern or parallel execution, and its device 0 may be the processor's own chip
            options.enable_mem_pattern = False
            options.execution_mode = onnxruntime.ExecutionMode.ORT_SEQUENTIAL
            chosen[0] = (providers[0], {"device_id": str(self._hardware.dml_device)})
            for at, size in enumerate(weight.fixed_sizes):
                name, _, value = size.partition("=")
                options.add_free_dimension_override_by_name(name, rows if at == 0 else int(value))
            model = corrected(weight, path.read_bytes())
        try:
            session = onnxruntime.InferenceSession(
                model, options, providers=chosen, enable_fallback=False
            )
        except _device_errors(onnxruntime) as error:
            if self._device == "cpu":
                raise
            raise DeviceUnavailable(
                f"{_DEVICES[self._device][1]} couldn't open a model ({error}). Change the device"
                " to CPU, or check the GPU's driver."
            ) from error
        opened = tuple(session.get_providers())
        if not opened or opened[0] != providers[0]:
            raise DeviceUnavailable(
                f"You chose {_DEVICES.get(self._device, ('', self._device))[1]}, but the model"
                f" opened on {opened[0] if opened else 'nothing'}. Change the device to CPU, or"
                " check the GPU's driver."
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
                    f"The GPU ran out of memory for {len(blob)} rows together ({error})."
                ) from error
            self._broken = (
                f"{_DEVICES.get(self._device, ('', self._device))[1]} stopped responding ({error}"
                "). Sift doesn't use the GPU again until you restart Sift."
            )
            log.error(
                "ml.device.lost", device=self._device, feature=self._feature, detail=str(error)
            )
            self.unload()
            raise DeviceLost(self._broken) from error

    def step(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        from sift.kernel.ml import steps

        def infer(
            weight: Weight, blob: np.ndarray, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            return self.run(self.load(weight), blob, outputs=outputs)

        return steps.run_here(step, picture, params, infer=infer)

    def encode(self, weight: Weight, text: str) -> tuple[list[int], int]:
        with self._lock:
            vocabulary = self._vocabularies.get(weight.id)
            if vocabulary is None:
                self._store.verify(weight)
                vocabulary = _native().load_vocabulary(self._store.path_of(weight))
                self._vocabularies[weight.id] = vocabulary
                log.info("ml.vocabulary.loaded", weight=weight.id, revision=weight.revision)
        return [int(one) for one in vocabulary.encode(text)], int(vocabulary.eos_id())

    def _run_rows(self, loaded: Loaded, blob: np.ndarray, names: list[str]) -> list[np.ndarray]:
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

    @waits_on_storage
    def unload(self) -> None:
        with self._lock:
            self._loaded.clear()
            self._groups.clear()
            self._vocabularies.clear()
