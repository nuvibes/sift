# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
from abc import ABC
from collections.abc import Mapping
from typing import Any, ClassVar, Protocol

import numpy as np

from sift.kernel.ml import steps
from sift.kernel.ml.steps import Step
from sift.kernel.threads import waits_on_storage
from sift.slices.faces import plain, tuning
from sift.slices.faces.crop import Aligned, AlignmentError
from sift.slices.faces.models import Box, Detection, Quality
from sift.slices.faces.runner import Loaded, RunnerLike

FIT_FRAME = Step("sift.slices.faces.prepare", "fit_frame")
READ_FRAME = Step("sift.slices.faces.prepare", "read_frame")
FIT_CLOSER = Step("sift.slices.faces.prepare", "fit_closer")
READ_CLOSER = Step("sift.slices.faces.prepare", "read_closer")


class Preparer(Protocol):
    def run(
        self, step: Step, picture: steps.Picture, params: Mapping[str, Any], *, timeout: float
    ) -> dict[str, Any]: ...


class Detector(ABC):
    FAMILY: ClassVar[str]

    def __init__(
        self,
        runner: RunnerLike,
        loaded: Loaded,
        *,
        size: int = tuning.DETECTOR_INPUT,
        preparer: Preparer = steps.POOL,
    ) -> None:
        self._runner = runner
        self._loaded = loaded
        self._preparer = preparer
        self._model = {
            "weight": dataclasses.asdict(loaded.weight),
            "names": list(loaded.outputs),
            "family": self.FAMILY,
            "size": size,
        }

    def _ask(
        self, step: Step, picture: steps.SharedBlock, params: Mapping[str, Any]
    ) -> dict[str, Any]:
        try:
            return self._preparer.run(
                step,
                picture,
                {**self._model, **params},
                timeout=steps.STEP_TIMEOUT_SECONDS,
            )
        except steps.StepFailed as error:
            if error.kind == AlignmentError.__name__:
                raise AlignmentError(error.message) from error
            raise

    def detect(
        self,
        frame: np.ndarray,
        *,
        timestamp_ms: int = 0,
        threshold: float = tuning.DETECTOR_CONFIDENCE,
        retry: bool = True,
    ) -> list[Detection]:
        return [
            face
            for face, _ in self.find(
                frame, timestamp_ms=timestamp_ms, retry=retry, threshold=threshold
            )
        ]

    @waits_on_storage
    def find(
        self,
        frame: np.ndarray,
        *,
        timestamp_ms: int = 0,
        threshold: float = tuning.DETECTOR_CONFIDENCE,
        retry: bool = True,
        lift: tuple[float, float] = (1.0, 1.0),
        bar: tuple[int, float, float] | None = None,
    ) -> list[tuple[Detection, float | None]]:
        with steps.place(frame) as picture:
            answer = self._look(picture, 0.0, timestamp_ms, threshold, lift, bar)
            if not answer["faces"] and retry and tuning.RETRY_BORDER > 0:
                answer = self._look(
                    picture, tuning.RETRY_BORDER, timestamp_ms, threshold, lift, bar
                )
        faces = [plain.detection_of(one) for one in answer["faces"]]
        scores = answer.get("scores") or [None] * len(faces)
        return [
            (face, None if score is None else float(score))
            for face, score in zip(faces, scores, strict=True)
        ]

    def _look(
        self,
        picture: steps.SharedBlock,
        border: float,
        timestamp_ms: int,
        threshold: float,
        lift: tuple[float, float],
        bar: tuple[int, float, float] | None,
    ) -> dict[str, Any]:
        fitted = self._ask(FIT_FRAME, picture, {"border": border})
        try:
            outputs = self._runner.run_shared(self._loaded, fitted["blob"])
        finally:
            steps.release_all(fitted)
        try:
            return self._ask(
                READ_FRAME,
                picture,
                {
                    "outputs": outputs,
                    "scale": fitted["scale"],
                    "pad": fitted["pad"],
                    "threshold": threshold,
                    "timestamp_ms": timestamp_ms,
                    "lift": list(lift),
                    "bar": None if bar is None else list(bar),
                },
            )
        finally:
            steps.release_all(outputs)

    def _closer(
        self, frame: np.ndarray, detection: Detection, bar: list[float] | None
    ) -> dict[str, Any]:
        plain_detection = plain.plain_detection(detection)
        with steps.place(frame) as picture:
            fitted = self._ask(FIT_CLOSER, picture, {"detection": plain_detection})
            read: dict[str, Any] = {
                "detection": plain_detection,
                "window": fitted["window"],
                "bar": bar,
            }
            try:
                if fitted["window"] is not None:
                    read["outputs"] = self._runner.run_shared(self._loaded, fitted["blob"])
                    read["scale"] = fitted["scale"]
            finally:
                steps.release_all(fitted)
            try:
                return self._ask(READ_CLOSER, picture, read)
            finally:
                steps.release_all(read)

    def refine(self, frame: np.ndarray, detection: Detection) -> Detection:
        return plain.detection_of(self._closer(frame, detection, None)["detection"])

    def look_closer(
        self, picture: np.ndarray, detection: Detection, bar: tuple[int, float, float]
    ) -> tuple[Detection, Aligned, Quality]:
        answer = self._closer(picture, detection, list(bar))
        aligned = Aligned(chip=np.asarray(answer["chip"]), containment=float(answer["containment"]))
        return (
            plain.detection_of(answer["detection"]),
            aligned,
            plain.quality_of(answer["quality"]),
        )


def moved(detection: Detection, dx: int, dy: int) -> Detection:
    box = detection.box
    return Detection(
        box=Box(x=box.x + dx, y=box.y + dy, width=box.width, height=box.height),
        score=detection.score,
        landmarks=tuple((x + dx, y + dy) for x, y in detection.landmarks),
        timestamp_ms=detection.timestamp_ms,
    )


class AnchorDetector(Detector):
    FAMILY = "accurate"


class PyramidDetector(Detector):
    FAMILY = "permissive"


FAMILIES: dict[str, type[Detector]] = {
    "accurate": AnchorDetector,
    "permissive": PyramidDetector,
}


def build(runner: RunnerLike, loaded: Loaded) -> Detector:
    try:
        family = FAMILIES[loaded.weight.family]
    except KeyError:
        raise ValueError(f"no detector reader for {loaded.weight.family!r}") from None
    return family(runner, loaded)
