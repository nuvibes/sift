# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import string
from collections.abc import Sequence

import numpy as np

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.log import timing_hook
from sift.kernel.ml import gather, steps
from sift.kernel.ml.child import ChildRunner, ChildStopped, runtime_wont_start
from sift.kernel.ml.runtime import DeviceUnavailable, Loaded, Runner
from sift.kernel.ml.steps import Step
from sift.kernel.threads import waits_on_storage
from sift.slices.semantic import weights

FEATURE = "Smart Search"

FRAME_SIZE = 224

MAX_SYMBOLS = 64

_PADDING = 0

_PUNCTUATION = str.maketrans("", "", string.punctuation)

POOLED = "pooler_output"

DESCRIBE = Step("sift.slices.semantic.prepare", "describe")
DESCRIBE_MANY = Step("sift.slices.semantic.prepare", "describe_many")


def canonical(text: str) -> str:
    return " ".join(text.translate(_PUNCTUATION).lower().split())


def to_unit_length(values: np.ndarray) -> list[float]:
    return [float(value) for value in unit_length(values)]


def unit_length(values: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(values))
    return values if length == 0.0 else values / length


class Embedder:
    def __init__(
        self,
        settings: Settings,
        hardware: HardwareReport,
        *,
        family: str = weights.STANDARD,
        device: str = "cpu",
    ) -> None:
        self._settings = settings
        self._family = family
        self._runner: Runner | ChildRunner = ChildRunner(
            weights.store(settings), hardware, device=device, feature=FEATURE
        )
        self._words_refused: str | None = None
        self._gathered = gather.Gatherer(self._describe_group, self._group_size)

    @property
    def family(self) -> str:
        return self._family

    @property
    def device_name(self) -> str:
        return self._runner.device

    @property
    def broken(self) -> str | None:
        return self._runner.broken

    @property
    def words_refused(self) -> str | None:
        return self._words_refused

    @property
    def revision(self) -> str:
        return weights.working_set(self._family)[0].revision

    def installed(self) -> bool:
        store = weights.store(self._settings)
        return all(store.installed(weight) for weight in weights.working_set(self._family))

    def unload(self) -> None:
        self._runner.unload()

    async def describe_pictures(self, frames: Sequence[np.ndarray]) -> list[list[float]]:
        if not frames:
            return []
        return await self._gathered.ask(list(frames))

    def _describe_group(self, frames: list[np.ndarray]) -> list[list[float]]:
        pictures, _, _ = weights.working_set(self._family)
        self._runner.load(pictures)
        params = {"family": self._family}
        if len(frames) == 1:
            answer = self._runner.step(DESCRIBE, steps.picture_frame(frames[0]), params)
            return [np.asarray(answer["vector"]).tolist()]
        stacked = steps.picture_frame(np.stack(frames))
        vectors = np.asarray(self._runner.step(DESCRIBE_MANY, stacked, params)["vectors"])
        return [row.tolist() for row in vectors]

    def _group_size(self) -> int:
        if self._family == "compact":
            return 1
        return self._runner.group_size(weights.working_set(self._family)[0])

    async def describe_words(self, text: str) -> list[float]:
        with timing_hook("semantic.words"):
            return await asyncio.to_thread(self._describe_words, text)

    async def load_words(self) -> None:
        await asyncio.to_thread(self._load_words)

    @waits_on_storage
    def _load_words(self) -> Loaded:
        _, words, _ = weights.working_set(self._family)
        return self._runner.load(words)

    @waits_on_storage
    def _describe_words(self, text: str) -> list[float]:
        symbols = np.array([self._symbols(text)], dtype=np.int64)
        loaded = self._load_words()
        output = self._runner.run(loaded, symbols, outputs=[POOLED])
        return to_unit_length(np.asarray(output[0]).reshape(-1))

    def _symbols(self, text: str) -> list[int]:
        if self._words_refused is not None:
            raise DeviceUnavailable(self._words_refused)
        _, _, vocabulary = weights.working_set(self._family)
        try:
            encoded, end = self._runner.encode(vocabulary, canonical(text))
        except (DeviceUnavailable, RuntimeError) as failure:
            why = failure.how if isinstance(failure, ChildStopped) else str(failure)
            self._words_refused = runtime_wont_start(FEATURE, why)
            raise DeviceUnavailable(self._words_refused) from failure
        symbols = [*encoded[: MAX_SYMBOLS - 1], end]
        return symbols + [_PADDING] * (MAX_SYMBOLS - len(symbols))

    def loaded_picture_model(self) -> Loaded:
        return self._runner.load(weights.working_set(self._family)[0])
