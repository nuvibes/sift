# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np

from sift.kernel.ml.shared import share
from sift.kernel.ml.steps import Infer
from sift.kernel.ml.weights import Weight
from sift.slices.faces import crop as cropping
from sift.slices.faces import detect, fitting, tuning
from sift.slices.faces import quality as quality_module
from sift.slices.faces.models import Detection, Quality
from sift.slices.faces.plain import detection_of, plain_detection, plain_quality
from sift.slices.faces.recognize import normalise


def _weight(params: Mapping[str, Any]) -> Weight:
    return Weight(**params["weight"])


def measure(
    detection: Detection,
    aligned: cropping.Aligned,
    bar: Sequence[float],
    *,
    strength: float = 0.0,
    recognisability: float = 1.0,
) -> Quality:
    min_pixels, min_sharpness, min_frontality = bar
    return quality_module.assess(
        detection.box,
        detection.landmarks,
        aligned.chip,
        containment=aligned.containment,
        strength=strength,
        recognisability=recognisability,
        min_pixels=int(min_pixels),
        min_sharpness=float(min_sharpness),
        min_frontality=float(min_frontality),
    )


def ranked(
    frame: np.ndarray, found: Sequence[Detection], lift: Sequence[float], bar: Sequence[float]
) -> list[float | None]:
    scores: list[float | None] = []
    for detection in found:
        if quality_module.own_long_side(detection.box, lift) < bar[0]:
            scores.append(None)
            continue
        aligned = fitting.align(frame, detection.landmarks)
        scores.append(measure(detection, aligned, bar).score)
    return scores


def looked_closer(
    picture: np.ndarray,
    detection: Detection,
    bar: Sequence[float],
    refine: Callable[[np.ndarray, Detection], Detection],
) -> tuple[Detection, cropping.Aligned, Quality]:
    sharpened = refine(picture, detection)
    aligned = fitting.align(picture, sharpened.landmarks)
    return sharpened, aligned, measure(sharpened, aligned, bar)


def _found(params: Mapping[str, Any], *, threshold: float, timestamp_ms: int) -> list[Detection]:
    return fitting.read(
        str(params["family"]),
        list(params["outputs"]),
        tuple(params["names"]),
        scale=float(params["scale"]),
        threshold=threshold,
        timestamp_ms=timestamp_ms,
        size=int(params["size"]),
    )


def fit_frame(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    frame = np.asarray(picture)
    border = float(params["border"])
    pad_x = pad_y = 0
    if border > 0:
        frame, pad_x, pad_y = fitting.add_border(frame, border)
    blob, scale = fitting.fit(frame, str(params["family"]), int(params["size"]))
    return {"blob": share(blob), "scale": scale, "pad": [pad_x, pad_y]}


def read_frame(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    frame = np.asarray(picture)
    pad_x, pad_y = params["pad"]
    found = [
        detect.moved(one, -int(pad_x), -int(pad_y))
        for one in _found(
            params, threshold=float(params["threshold"]), timestamp_ms=int(params["timestamp_ms"])
        )
    ]
    answer: dict[str, Any] = {"faces": [plain_detection(one) for one in found]}
    bar = params.get("bar")
    if bar is not None:
        answer["scores"] = ranked(frame, found, params["lift"], bar)
    return answer


def fit_closer(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    frame = np.asarray(picture)
    detection = detection_of(params["detection"])
    window = fitting.closer_window(frame.shape[0], frame.shape[1], detection.box)
    if window is None:
        return {"window": None}
    left, top, right, bottom = window
    blob, scale = fitting.fit(
        frame[top:bottom, left:right], str(params["family"]), int(params["size"])
    )
    return {"window": list(window), "blob": share(blob), "scale": scale}


def read_closer(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    frame = np.asarray(picture)
    detection = detection_of(params["detection"])
    window = params.get("window")
    sharpened = detection
    if window is not None:
        found = _found(
            params, threshold=tuning.DETECTOR_CONFIDENCE, timestamp_ms=detection.timestamp_ms
        )
        sharpened = fitting.sharpened(detection, found, int(window[0]), int(window[1]))
    bar = params.get("bar")
    if bar is None:
        return {"detection": plain_detection(sharpened)}
    aligned = fitting.align(frame, sharpened.landmarks)
    return {
        "detection": plain_detection(sharpened),
        "chip": aligned.chip,
        "containment": aligned.containment,
        "quality": plain_quality(measure(sharpened, aligned, bar)),
    }


def describe(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    chips = np.asarray(params["chips"])
    count = len(chips)
    pixels = chips.astype(np.float32)
    if params["centre"]:
        pixels = (pixels - 127.5) / 127.5
    blob = np.ascontiguousarray(pixels.transpose(0, 3, 1, 2))
    answered = np.asarray(infer(_weight(params), blob)[0])
    if answered.shape[0] != count:
        raise ValueError(
            f"the {params['weight']['family']} recognizer answered {answered.shape[0]} "
            f"descriptions for {count} faces, so it does not read a batch"
        )
    raw = answered.reshape(count, -1)
    return {
        "vectors": [normalise(one) for one in raw],
        "strengths": [float(np.linalg.norm(one)) for one in raw],
    }
