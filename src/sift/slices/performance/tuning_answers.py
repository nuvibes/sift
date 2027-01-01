# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import numpy as np

from sift.kernel.ml.runtime import Loaded
from sift.kernel.ml.weights import Weight
from sift.kernel.threads import waits_on_storage
from sift.slices.performance.measure_models import Ask

AGREE = {"picture reader": 0.998, "word reader": 0.998}
AGREE_ELSE = 0.995
_DISTINCT = 8


class Runs(Protocol):
    def load(self, weight: Weight) -> Loaded: ...
    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]: ...
    def unload(self) -> None: ...


def picture_like(shape: Sequence[int], count: int, *, seed: int = 0) -> np.ndarray:
    numbers = np.random.default_rng(seed)
    if len(shape) != 3:
        return numbers.integers(1, 1000, (count, *shape)).astype(np.int64)
    channels, height, width = shape
    y = np.linspace(-1.0, 1.0, height)[:, None]
    x = np.linspace(-1.0, 1.0, width)[None, :]
    rows = []
    for _ in range(count):
        a, b, f = numbers.uniform(-1.0, 1.0, 3)
        base = np.sin(3 * f * x + 2 * a) * np.cos(2 * f * y + 3 * b)
        rows.append(
            np.stack(
                [
                    base * numbers.uniform(0.4, 1.0)
                    + numbers.uniform(-0.3, 0.3)
                    + numbers.normal(0.0, 0.05, (height, width))
                    for _ in range(channels)
                ]
            )
        )
    clipped: np.ndarray = np.clip(np.stack(rows), -1.0, 1.0).astype(np.float32)
    return clipped


def agreement(card: np.ndarray, processor: np.ndarray) -> float:
    a = card.reshape(len(card), -1).astype(np.float64)
    b = processor.reshape(len(processor), -1).astype(np.float64)
    norms = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
    cosines = np.where(norms > 0, (a * b).sum(axis=1) / np.where(norms > 0, norms, 1.0), 1.0)
    return float(cosines.min())


def _row_shape(ask: Ask) -> tuple[int, ...]:
    return tuple(ask.shape[1:])


def as_frames(inputs: np.ndarray) -> np.ndarray:
    scaled = np.rint((np.transpose(inputs, (0, 2, 3, 1)) * 0.5 + 0.5) * 255.0)
    frames: np.ndarray = np.clip(scaled, 0, 255).astype(np.uint8)
    return frames


def from_frames(frames: np.ndarray) -> np.ndarray:
    pixels = np.transpose(frames, (0, 3, 1, 2)).astype(np.float32) / 255.0
    prepared: np.ndarray = (pixels - 0.5) / 0.5
    return prepared


@waits_on_storage
def expected_answers(
    runner: Runs,
    weight: Weight,
    shape: tuple[int, ...],
    outputs: Sequence[str] | None = None,
    framed: bool = False,
) -> np.ndarray:
    loaded = runner.load(weight)
    inputs = picture_like(shape, _DISTINCT)
    if framed:
        inputs = from_frames(as_frames(inputs))
    rows = [
        np.asarray(runner.run(loaded, inputs[at : at + 1], outputs=outputs)[0])
        for at in range(_DISTINCT)
    ]
    return np.concatenate(rows)


def answers_agree(on_card: Runs, on_cpu: Runs, ask: Ask) -> bool:
    tolerance = AGREE.get(ask.weight.role, AGREE_ELSE)
    inputs = picture_like(_row_shape(ask), max(1, ask.shape[0]))
    card = on_card.run(on_card.load(ask.weight), inputs, outputs=ask.outputs)
    processor = on_cpu.run(on_cpu.load(ask.weight), inputs, outputs=ask.outputs)
    if len(card) != len(processor):
        return False
    for mine, theirs in zip(card, processor, strict=True):
        a, b = np.asarray(mine), np.asarray(theirs)
        if a.shape != b.shape:
            return False
        if a.size and agreement(a.reshape(1, -1), b.reshape(1, -1)) < tolerance:
            return False
    return True
