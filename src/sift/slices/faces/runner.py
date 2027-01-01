# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from contextvars import ContextVar

import numpy as np

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import get_logger
from sift.kernel.ml.child import ChildRunner as _ChildRunner
from sift.kernel.ml.runtime import DeviceLost, DeviceUnavailable, Loaded
from sift.kernel.ml.runtime import Runner as _Runner
from sift.kernel.ml.runtime import resolve_provider as _resolve_provider
from sift.kernel.ml.shared import SharedBlock
from sift.slices.faces import weights

__all__ = [
    "IN_FLIGHT",
    "ChildRunner",
    "DeviceUnavailable",
    "Loaded",
    "Runner",
    "RunnerLike",
    "resolve_provider",
]

log = get_logger(__name__)

FEATURE = "Recognition"

IN_FLIGHT: ContextVar[str | None] = ContextVar("faces_in_flight", default=None)


def _said_the_input(loaded: Loaded, blob: np.ndarray | SharedBlock) -> None:
    log.error(
        "faces.device.lost_on",
        weight=loaded.weight.id,
        shape=list(blob.shape),
        dtype=str(blob.dtype),
        input=IN_FLIGHT.get(),
    )


def resolve_provider(device: str, hardware: HardwareReport, available: Sequence[str]) -> list[str]:
    return _resolve_provider(device, hardware, available, feature=FEATURE)


class Runner(_Runner):
    def __init__(
        self, settings: Settings, hardware: HardwareReport, *, device: str = "cpu"
    ) -> None:
        super().__init__(weights.store(settings), hardware, device=device, feature=FEATURE)

    def run(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[np.ndarray]:
        array = blob.array if isinstance(blob, SharedBlock) else blob
        try:
            return super().run(loaded, array, outputs=outputs)
        except DeviceLost:
            _said_the_input(loaded, array)
            raise

    def run_shared(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[SharedBlock]:
        return [SharedBlock.create(one) for one in self.run(loaded, blob, outputs=outputs)]


class ChildRunner(_ChildRunner):
    def __init__(
        self, settings: Settings, hardware: HardwareReport, *, device: str = "cpu"
    ) -> None:
        super().__init__(weights.store(settings), hardware, device=device, feature=FEATURE)

    def run(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[np.ndarray]:
        try:
            return super().run(loaded, blob, outputs=outputs)
        except DeviceLost:
            _said_the_input(loaded, blob)
            raise

    def run_shared(
        self,
        loaded: Loaded,
        blob: np.ndarray | SharedBlock,
        *,
        outputs: Sequence[str] | None = None,
    ) -> list[SharedBlock]:
        try:
            return super().run_shared(loaded, blob, outputs=outputs)
        except DeviceLost:
            _said_the_input(loaded, blob)
            raise


RunnerLike = Runner | ChildRunner
