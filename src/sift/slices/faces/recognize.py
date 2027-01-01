# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

import numpy as np

from sift.kernel.ml import gather, steps
from sift.kernel.ml.steps import Step
from sift.kernel.threads import waits_on_storage
from sift.slices.faces.models import Description, Vector
from sift.slices.faces.runner import Loaded, RunnerLike

DESCRIBE = Step("sift.slices.faces.prepare", "describe")

_CENTRED = {"accurate": True, "permissive": False}

_STRENGTH_RAMP = {"accurate": (14.0, 21.0)}


class Recognizer:
    def __init__(self, runner: RunnerLike, loaded: Loaded) -> None:
        self._runner = runner
        self._loaded = loaded
        try:
            self._centre = _CENTRED[loaded.weight.family]
        except KeyError:
            raise ValueError(f"no recognizer reader for {loaded.weight.family!r}") from None
        self._gathered = gather.Gatherer(self.embed_many, lambda: runner.group_size(loaded.weight))

    @property
    def revision(self) -> str:
        return self._loaded.weight.revision

    @property
    def dimension(self) -> int:
        return self._loaded.weight.dimension

    @waits_on_storage
    def embed(self, chip: np.ndarray) -> Description:
        return self.embed_many([chip])[0]

    async def describe(self, chips: Sequence[np.ndarray]) -> list[Description]:
        return await self._gathered.ask(list(chips))

    @waits_on_storage
    def embed_many(self, chips: Sequence[np.ndarray]) -> list[Description]:
        if not chips:
            return []
        try:
            answer = self._runner.step(
                DESCRIBE,
                None,
                {
                    "weight": dataclasses.asdict(self._loaded.weight),
                    "centre": self._centre,
                    "chips": np.stack([np.asarray(chip) for chip in chips]),
                },
                timeout=steps.STEP_TIMEOUT_SECONDS,
            )
        except steps.StepFailed as error:
            if error.kind == ValueError.__name__:
                raise ValueError(error.message) from error
            raise
        return [
            Description(vector=tuple(np.asarray(vector).tolist()), strength=float(strength))
            for vector, strength in zip(answer["vectors"], answer["strengths"], strict=True)
        ]

    def recognisability(self, strength: float) -> float:
        return recognisability(strength, _STRENGTH_RAMP.get(self._loaded.weight.family))


def recognisability(strength: float, ramp: tuple[float, float] | None) -> float:
    if ramp is None or strength <= 0:
        return 1.0
    floor, ceiling = ramp
    return float(min(1.0, max(0.0, (strength - floor) / (ceiling - floor))))


def normalise(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    return vector / length if length > 0 else vector


_NEAR_UNIT = 1e-3


def from_outside(raw: bytes) -> Vector | None:
    vector = np.frombuffer(raw, dtype="<f4")
    length = float(np.linalg.norm(vector.astype(np.float64)))
    if not np.isfinite(length) or length <= 0:
        return None
    if abs(length - 1.0) > _NEAR_UNIT:
        vector = (vector.astype(np.float64) / length).astype("<f4")
    return tuple(vector.tolist())


def similarity(first: Vector, second: Vector) -> float:
    if len(first) != len(second):
        raise ValueError("two faces described by different numbers of values cannot be compared")
    return float(np.dot(np.asarray(first, dtype=np.float32), np.asarray(second, dtype=np.float32)))


def pack(vector: Vector | np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


def unpack(raw: bytes) -> Vector:
    return tuple(np.frombuffer(raw, dtype="<f4").tolist())


def unpack_rows(raws: Sequence[bytes]) -> np.ndarray:
    if not raws:
        return np.zeros((0, 0), dtype="<f4")
    width = len(raws[0])
    if any(len(raw) != width for raw in raws):
        raise ValueError("descriptions of different lengths cannot share one block")
    return np.frombuffer(b"".join(raws), dtype="<f4").reshape(len(raws), width // 4)
