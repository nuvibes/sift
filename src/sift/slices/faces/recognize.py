# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turning one aligned face into unit-length numbers compared by one dot product; each family
wants its pixels arranged its own way, and the wrong way quietly matches nothing."""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence

import numpy as np

from sift.kernel.ml import gather, steps
from sift.kernel.ml.steps import Step
from sift.kernel.threads import waits_on_storage
from sift.slices.faces.models import Description, Vector
from sift.slices.faces.runner import Loaded, RunnerLike

#: Describing aligned faces, run beside the models (`sift.slices.faces.prepare`).
DESCRIBE = Step("sift.slices.faces.prepare", "describe")

#: How each family wants its pixels: whether to centre them around zero, and by how much.
_CENTRED = {"accurate": True, "permissive": False}

#: The ramp turning a family's raw output length into a 0-to-1 term; it ranks, never refuses.
_STRENGTH_RAMP = {"accurate": (14.0, 21.0)}


class Recognizer:
    """One loaded recognizer, and the arrangement its family expects."""

    def __init__(self, runner: RunnerLike, loaded: Loaded) -> None:
        self._runner = runner
        self._loaded = loaded
        try:
            self._centre = _CENTRED[loaded.weight.family]
        except KeyError:
            raise ValueError(f"no recognizer reader for {loaded.weight.family!r}") from None
        #: Faces from every file being scanned on a card, read together (`ml.gather`).
        self._gathered = gather.Gatherer(self.embed_many, lambda: runner.group_size(loaded.weight))

    @property
    def revision(self) -> str:
        return self._loaded.weight.revision

    @property
    def dimension(self) -> int:
        return self._loaded.weight.dimension

    @waits_on_storage
    def embed(self, chip: np.ndarray) -> Description:
        """The numbers describing one aligned face, and how firmly the model answered."""
        return self.embed_many([chip])[0]

    async def describe(self, chips: Sequence[np.ndarray]) -> list[Description]:
        """Faces on a card, read in runs shared with every other file's faces queued when the
        model is free, so one file's single face does not take a run of its own."""
        return await self._gathered.ask(list(chips))

    @waits_on_storage
    def embed_many(self, chips: Sequence[np.ndarray]) -> list[Description]:
        """Aligned faces, from one file or several, described in one run of the model."""
        if not chips:
            return []
        try:
            answer = self._runner.step(
                DESCRIBE,
                None,
                {
                    "weight": dataclasses.asdict(self._loaded.weight),
                    "centre": self._centre,
                    # As they are: the step reads them as four-byte floats, as the model does.
                    "chips": np.stack([np.asarray(chip) for chip in chips]),
                },
                timeout=steps.STEP_TIMEOUT_SECONDS,
            )
        except steps.StepFailed as error:
            # A model that does not read a batch is refused as it always was.
            if error.kind == ValueError.__name__:
                raise ValueError(error.message) from error
            raise
        return [
            Description(vector=tuple(np.asarray(vector).tolist()), strength=float(strength))
            for vector, strength in zip(answer["vectors"], answer["strengths"], strict=True)
        ]

    def recognisability(self, strength: float) -> float:
        """One raw length as a 0-to-1 term for the quality score; 1.0 for an uncalibrated family."""
        return recognisability(strength, _STRENGTH_RAMP.get(self._loaded.weight.family))


def recognisability(strength: float, ramp: tuple[float, float] | None) -> float:
    """The ramp itself, apart from the class so a stand-in recognizer applies the same rule."""
    if ramp is None or strength <= 0:
        return 1.0
    floor, ceiling = ramp
    return float(min(1.0, max(0.0, (strength - floor) / (ceiling - floor))))


def normalise(vector: np.ndarray) -> np.ndarray:
    """Scale to unit length; all zeros is handed back unchanged, matching nothing."""
    length = float(np.linalg.norm(vector))
    return vector / length if length > 0 else vector


#: How far from unit length a description may be and still be taken as it is.
_NEAR_UNIT = 1e-3


def from_outside(raw: bytes) -> Vector | None:
    """A description another install made, at unit length, or None where it describes nothing. One
    value that isn't a number would make its person the best match for every face."""
    vector = np.frombuffer(raw, dtype="<f4")
    length = float(np.linalg.norm(vector.astype(np.float64)))
    if not np.isfinite(length) or length <= 0:
        return None
    if abs(length - 1.0) > _NEAR_UNIT:
        vector = (vector.astype(np.float64) / length).astype("<f4")
    return tuple(vector.tolist())


def similarity(first: Vector, second: Vector) -> float:
    """How alike two faces are, from -1 to 1. Both are unit length, so this is their dot product."""
    if len(first) != len(second):
        raise ValueError("two faces described by different numbers of values cannot be compared")
    return float(np.dot(np.asarray(first, dtype=np.float32), np.asarray(second, dtype=np.float32)))


def pack(vector: Vector | np.ndarray) -> bytes:
    """A vector as bytes for storage: little-endian four-byte floats."""
    return np.asarray(vector, dtype="<f4").tobytes()


def unpack(raw: bytes) -> Vector:
    """A stored vector, back."""
    return tuple(np.frombuffer(raw, dtype="<f4").tolist())


def unpack_rows(raws: Sequence[bytes]) -> np.ndarray:
    """Stored vectors of one recognizer, back as one block, a row each: one read of all the bytes
    joined, never a number at a time. No rows is a block of no rows."""
    if not raws:
        return np.zeros((0, 0), dtype="<f4")
    width = len(raws[0])
    if any(len(raw) != width for raw in raws):
        raise ValueError("descriptions of different lengths cannot share one block")
    return np.frombuffer(b"".join(raws), dtype="<f4").reshape(len(raws), width // 4)
