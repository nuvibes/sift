# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finding faces in a frame, and where their eyes, nose and mouth are.

A detector answers two questions together and the second one matters more than it looks. The box
says a face is here; the five points say *how it is arranged*, and everything downstream is
aligned by those five points, so a detector with slightly worse points produces measurably worse
recognition even when it finds exactly the same faces. That is not a theory: swapping only the
detector, holding the recognizer fixed, moved the share of appearances correctly identified by
several points.

Two families are supported and they decode their answers differently, which is why there are two
classes here rather than one with a flag. What they have in common (squaring the frame up for the
model, discarding the same face found twice, and looking again with a border when nothing was found)
lives outside both of them.
"""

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

#: The steps a detector asks for around each model run (`sift.slices.faces.prepare`).
FIT_FRAME = Step("sift.slices.faces.prepare", "fit_frame")
READ_FRAME = Step("sift.slices.faces.prepare", "read_frame")
FIT_CLOSER = Step("sift.slices.faces.prepare", "fit_closer")
READ_CLOSER = Step("sift.slices.faces.prepare", "read_closer")


class Preparer(Protocol):
    """Where a step runs: the preparation pool (`steps.POOL`), or this process in a test."""

    def run(
        self, step: Step, picture: steps.Picture, params: Mapping[str, Any], *, timeout: float
    ) -> dict[str, Any]: ...


class Detector(ABC):
    """What every detector family offers: faces in a frame, in that frame's own pixels.

    The picture work runs in the preparation pool (`prepare`), on both sides of each model run:
    fitting the picture into the model's input, then reading its answer against the picture.
    Only the model runs on this side's runner.
    """

    #: Which family's answers this class reads; a key of `BLOBS`.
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
            # The one refusal a caller can act on keeps its own type across the process line.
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
        """Every face in a frame, with the second look when the first found nothing.

        **Kept on a measurement.** The border costs nothing on a frame where the first look
        succeeded; what it costs is a second forward pass on every frame that found nothing. On a
        sample of frames, each fitted into the square exactly as the pass fits one, the first look
        found nothing on about a third, so the border makes 1.36 detector passes a frame rather
        than 1.00, and it then finds a face on about one empty frame in twenty, 2.4 percent more
        faces than the first look finds on its own.

        So it is a third more of the cheapest step of the pass for one face in forty. It stays,
        and the reason is the asymmetry rather than the ratio: a detector pass is about 2.4 ms on
        a card and 3 ms on the processor against a decode that costs tens of times that, while a
        face nobody found is not found again: the file is recorded as looked at, and only a
        rescan would ever revisit it.
        """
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
        """`detect`, and with a bar each face's score for the closer look, None under the size
        floor in the file's own pixels (`lift`)."""
        # The frame is placed in a shared block once, for every ask about it.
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
        # Placed once for both asks; the fitted input and the model's answer cross as names.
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
        """Look again at just this face, filling the input, for landmarks worth aligning by.

        A face occupying forty pixels of a 4K frame is eight pixels across once the frame has been
        reduced to the square the model reads, and its five points are pinned to that eight-pixel
        grid. Alignment inherits every bit of that error, and alignment is what recognition is most
        sensitive to. Looking again at a crop around the face puts the points back where they
        belong for one more small forward pass, so it is done only for the faces about to be
        recognized, never for every detection.
        """
        return plain.detection_of(self._closer(frame, detection, None)["detection"])

    def look_closer(
        self, picture: np.ndarray, detection: Detection, bar: tuple[int, float, float]
    ) -> tuple[Detection, Aligned, Quality]:
        """`refine`, then the face aligned by its new landmarks and measured against the bar."""
        answer = self._closer(picture, detection, list(bar))
        aligned = Aligned(chip=np.asarray(answer["chip"]), containment=float(answer["containment"]))
        return (
            plain.detection_of(answer["detection"]),
            aligned,
            plain.quality_of(answer["quality"]),
        )


def moved(detection: Detection, dx: int, dy: int) -> Detection:
    """The same face, its box and landmarks moved by `dx` and `dy`."""
    box = detection.box
    return Detection(
        box=Box(x=box.x + dx, y=box.y + dy, width=box.width, height=box.height),
        score=detection.score,
        landmarks=tuple((x + dx, y + dy) for x, y in detection.landmarks),
        timestamp_ms=detection.timestamp_ms,
    )


class AnchorDetector(Detector):
    """The accurate family. Reports, at each position, how far the box's four edges are from it."""

    FAMILY = "accurate"


class PyramidDetector(Detector):
    """The permissive family. Reports a centre and a size, and names its outputs rather than
    relying on their order."""

    FAMILY = "permissive"


#: Which class reads which family's answers.
FAMILIES: dict[str, type[Detector]] = {
    "accurate": AnchorDetector,
    "permissive": PyramidDetector,
}


def build(runner: RunnerLike, loaded: Loaded) -> Detector:
    """The reader for whichever detector was loaded."""
    try:
        family = FAMILIES[loaded.weight.family]
    except KeyError:
        raise ValueError(f"no detector reader for {loaded.weight.family!r}") from None
    return family(runner, loaded)
