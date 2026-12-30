# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turning a picture, and a typed sentence, into numbers in one shared space."""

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

#: ASCII punctuation only, exactly what the publisher's preparation removes.
_PUNCTUATION = str.maketrans("", "", string.punctuation)

#: Named, not by position: the FIRST output is per patch or per word, a confidently wrong shape.
POOLED = "pooler_output"

#: A picture is prepared, read and scaled in the model's process; only its numbers come back.
DESCRIBE = Step("sift.slices.semantic.prepare", "describe")
DESCRIBE_MANY = Step("sift.slices.semantic.prepare", "describe_many")


def canonical(text: str) -> str:
    """A typed query as the word model was trained on: lower case, no punctuation, one space."""
    return " ".join(text.translate(_PUNCTUATION).lower().split())


def to_unit_length(values: np.ndarray) -> list[float]:
    """Scaled to unit length so two vectors compare by direction; all zeros come back as is."""
    return [float(value) for value in unit_length(values)]


def unit_length(values: np.ndarray) -> np.ndarray:
    """`to_unit_length` in the model's own numbers, for many rows to be stacked."""
    length = float(np.linalg.norm(values))
    return values if length == 0.0 else values / length


class Embedder:
    """The two models and the vocabulary, loaded on first use and kept."""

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
        #: Kept: a vocabulary that crashed its process crashes the next one the same way.
        self._words_refused: str | None = None
        #: Pictures from every file being described, read together on a card (`ml.gather`).
        self._gathered = gather.Gatherer(self._describe_group, self._group_size)

    @property
    def family(self) -> str:
        return self._family

    @property
    def device_name(self) -> str:
        """What the models are loaded on, read back so a changed setting rebuilds the sessions."""
        return self._runner.device

    @property
    def broken(self) -> str | None:
        """Why the device stopped answering, or None while it has not."""
        return self._runner.broken

    @property
    def words_refused(self) -> str | None:
        """Why a typed query can't be read on this device, or None while it can."""
        return self._words_refused

    @property
    def revision(self) -> str:
        """What described a file; numbers from two revisions are not comparable."""
        return weights.working_set(self._family)[0].revision

    def installed(self) -> bool:
        """Whether all three files of the chosen set are on disk (loading checks their content)."""
        store = weights.store(self._settings)
        return all(store.installed(weight) for weight in weights.working_set(self._family))

    def unload(self) -> None:
        """Give the memory back. What switching the feature off does."""
        self._runner.unload()

    # --- pictures ---------------------------------------------------------------------------

    async def describe_pictures(self, frames: Sequence[np.ndarray]) -> list[list[float]]:
        """Describe several decoded pictures, off the event loop, read together with every other
        file's pictures queued when the model is free (`ml.gather`)."""
        if not frames:
            return []
        return await self._gathered.ask(list(frames))

    def _describe_group(self, frames: list[np.ndarray]) -> list[list[float]]:
        """Pictures, from one file or several, in one run; one alone by the single step.

        Frames cross as a block of shared memory and are prepared beside the model, so the
        float input is never built in this process."""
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
        """How many pictures go in one run: the picture model's measured group on a card, one
        on the processor (136.5 ms a picture alone, 138.5 at 8). The `compact` set never: its
        int8 scales are worked out over the whole batch, so a group would change every vector."""
        if self._family == "compact":
            return 1
        return self._runner.group_size(weights.working_set(self._family)[0])

    # --- words ------------------------------------------------------------------------------

    async def describe_words(self, text: str) -> list[float]:
        """Describe a typed query, off the event loop; timed, as a new query waits on it."""
        with timing_hook("semantic.words"):
            return await asyncio.to_thread(self._describe_words, text)

    async def load_words(self) -> None:
        """Load the word model now, off the event loop, so the first typed query finds it."""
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
        """A sentence as the model's symbols, padded to the length it reads, the end marker kept."""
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

    # --- for tests and for the settings screen ------------------------------------------------

    def loaded_picture_model(self) -> Loaded:
        """The picture model, loading it if it is not loaded. Raises if it is not installed."""
        return self._runner.load(weights.working_set(self._family)[0])
