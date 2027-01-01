# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

import numpy as np

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.ml import steps
from sift.kernel.ml.child import ChildRunner
from sift.kernel.threads import waits_on_storage
from sift.slices.watermarks import weights
from sift.slices.watermarks.frames import Stacked

FEATURE = "Watermark recognition"

FINDER_INPUTS = steps.Step("sift.slices.watermarks.prepare", "finder_inputs")
READER_INPUT = steps.Step("sift.slices.watermarks.prepare", "reader_input")


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    confidence: float
    crop: str


class Reader:
    def __init__(
        self, settings: Settings, hardware: HardwareReport, *, device: str = "cpu"
    ) -> None:
        self._settings = settings
        self._runner: ChildRunner = ChildRunner(
            weights.store(settings), hardware, device=device, feature=FEATURE
        )
        self._pool: steps.StepPool = steps.POOL

    @property
    def broken(self) -> str | None:
        return self._runner.broken

    def installed(self) -> bool:
        store = weights.store(self._settings)
        return all(store.installed(weight) for weight in weights.working_set())

    def unload(self) -> None:
        self._runner.unload()

    async def read_frame(self, stacked: Stacked | None) -> list[Line]:
        if stacked is None:
            return []
        return await asyncio.to_thread(self._read_frame, stacked)

    @waits_on_storage
    def _read_frame(self, stacked: Stacked) -> list[Line]:
        from sift.slices.watermarks import spoken

        finder, reader = weights.working_set()
        found = self._runner.load(finder)
        layout = [list(place) for place in stacked.layout]
        held: list[Any] = []
        try:
            with steps.place(stacked.frame) as frame:
                fitted = self._pool.run(FINDER_INPUTS, frame, {"layout": layout})
                held.append(fitted)
                maps = []
                for blob in fitted["blobs"]:
                    answer = self._runner.run_shared(found, blob)
                    held.append(answer)
                    maps.append(answer[0])
                cut = self._pool.run(
                    READER_INPUT,
                    frame,
                    {"layout": layout, "tables": fitted["tables"], "answers": maps},
                )
                held.append(cut)
            if cut["batch"] is None:
                return []
            said = self._runner.run(self._runner.load(reader), cut["batch"])[0]
            return [
                Line(text=text, confidence=confidence, crop=str(crop))
                for (text, confidence), crop in zip(
                    spoken.decode(np.asarray(said)), cut["whose"], strict=True
                )
                if text.strip()
            ]
        finally:
            steps.release_all(held)
