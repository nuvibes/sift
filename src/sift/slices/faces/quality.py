# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import numpy as np

from sift.slices.faces import tuning
from sift.slices.faces.models import Box, Finding, Quality

MIN_SHARPNESS = 40.0
MIN_FRONTALITY = 0.30

MIN_PIXELS = tuning.MIN_PIXELS
MIN_CONTAINMENT = tuning.MIN_CONTAINMENT

_SHARPNESS_CEILING = 500.0

_PIXELS_CEILING = 200.0

_PROFILE_OFFSET = 0.50

AGREEMENT_WEIGHT = 0.15

_GREY = np.array([0.299, 0.587, 0.114], dtype=np.float32)


def sharpness(chip: np.ndarray) -> float:
    grey = chip.astype(np.float32) @ _GREY
    if grey.shape[0] < 3 or grey.shape[1] < 3:
        return 0.0
    laplacian = (
        -4.0 * grey[1:-1, 1:-1]
        + grey[:-2, 1:-1]
        + grey[2:, 1:-1]
        + grey[1:-1, :-2]
        + grey[1:-1, 2:]
    )
    return float(laplacian.var())


def frontality(landmarks: tuple[tuple[float, float], ...]) -> float:
    if len(landmarks) < 5:
        return 0.0
    left_eye = np.array(landmarks[0], dtype=np.float64)
    right_eye = np.array(landmarks[1], dtype=np.float64)
    nose = np.array(landmarks[2], dtype=np.float64)
    left_mouth = np.array(landmarks[3], dtype=np.float64)
    right_mouth = np.array(landmarks[4], dtype=np.float64)
    mouth = (left_mouth + right_mouth) / 2

    between = right_eye - left_eye
    span = float(np.hypot(*between))
    midpoint = (left_eye + right_eye) / 2
    drop = float(np.hypot(*(mouth - midpoint)))
    if span <= 0 or drop <= 0:
        return 0.0
    along = abs(float(np.dot(nose - midpoint, between / span)))
    return float(max(0.0, 1.0 - (along / drop) / _PROFILE_OFFSET))


def assess(
    box: Box,
    landmarks: tuple[tuple[float, float], ...],
    chip: np.ndarray,
    *,
    containment: float = 1.0,
    strength: float = 0.0,
    recognisability: float = 1.0,
    min_pixels: int = MIN_PIXELS,
    min_sharpness: float = MIN_SHARPNESS,
    min_frontality: float = MIN_FRONTALITY,
    min_containment: float = MIN_CONTAINMENT,
) -> Quality:
    pixels = box.long_side
    sharp = sharpness(chip)
    front = frontality(landmarks)

    reason = None
    failed: Finding | None = None
    if pixels < min_pixels:
        reason = f"the face is {pixels} pixels wide, and the minimum is {min_pixels}"
        failed = Finding.TOO_SMALL
    elif sharp < min_sharpness:
        reason = "the face is too blurry"
        failed = Finding.TOO_BLURRED
    elif front < min_frontality:
        reason = "the face is turned too far from the camera"
        failed = Finding.TURNED_AWAY
    elif containment < min_containment:
        reason = "part of the face is outside the picture"
        failed = Finding.RUNS_OFF_EDGE

    return Quality(
        pixels=pixels,
        sharpness=sharp,
        frontality=front,
        containment=containment,
        strength=strength,
        score=score(pixels, sharp, front, containment, recognisability),
        accepted=reason is None,
        reason=reason,
        failed=failed,
    )


def answered(measured: Quality, *, strength: float, recognisability: float) -> Quality:
    return replace(
        measured,
        strength=strength,
        score=score(
            measured.pixels,
            measured.sharpness,
            measured.frontality,
            measured.containment,
            recognisability,
        ),
    )


def own_long_side(box: Box, lift: Sequence[float]) -> float:
    return max(box.width * lift[0], box.height * lift[1])


def asked_only(measured: Quality, *, min_containment: float = MIN_CONTAINMENT) -> bool:
    return (
        measured.failed is Finding.TURNED_AWAY
        and measured.frontality > 0.0
        and measured.containment >= min_containment
    )


def with_agreement(measured: Quality, agreement: float) -> Quality:
    return replace(
        measured,
        agreement=agreement,
        score=measured.score * _agreed(agreement),
    )


def _agreed(agreement: float) -> float:
    return 1.0 - AGREEMENT_WEIGHT + AGREEMENT_WEIGHT * min(1.0, max(0.0, agreement))


def score(
    pixels: int,
    sharp: float,
    front: float,
    containment: float = 1.0,
    recognisability: float = 1.0,
) -> float:
    size = min(1.0, pixels / _PIXELS_CEILING)
    detail = min(1.0, max(0.0, sharp) / _SHARPNESS_CEILING)
    whole = min(1.0, max(0.0, containment))
    firm = min(1.0, max(0.0, recognisability))
    return float(size * detail**0.5 * front * whole * firm)
