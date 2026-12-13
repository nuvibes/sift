# SPDX-License-Identifier: AGPL-3.0-or-later
"""A face pass's records as the plain values a step takes and answers (`prepare`)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sift.slices.faces.models import Box, Detection, Finding, Quality


def plain_detection(detection: Detection) -> dict[str, Any]:
    box = detection.box
    return {
        "box": [box.x, box.y, box.width, box.height],
        "score": detection.score,
        "landmarks": [[x, y] for x, y in detection.landmarks],
        "timestamp_ms": detection.timestamp_ms,
    }


def detection_of(value: Mapping[str, Any]) -> Detection:
    x, y, width, height = value["box"]
    return Detection(
        box=Box(x=int(x), y=int(y), width=int(width), height=int(height)),
        score=float(value["score"]),
        landmarks=tuple((float(px), float(py)) for px, py in value["landmarks"]),
        timestamp_ms=int(value["timestamp_ms"]),
    )


def plain_quality(measured: Quality) -> dict[str, Any]:
    return {
        "pixels": measured.pixels,
        "sharpness": measured.sharpness,
        "frontality": measured.frontality,
        "score": measured.score,
        "accepted": measured.accepted,
        "reason": measured.reason,
        "containment": measured.containment,
        "strength": measured.strength,
        "agreement": measured.agreement,
        "failed": None if measured.failed is None else measured.failed.value,
    }


def quality_of(value: Mapping[str, Any]) -> Quality:
    failed = value["failed"]
    return Quality(
        pixels=int(value["pixels"]),
        sharpness=float(value["sharpness"]),
        frontality=float(value["frontality"]),
        score=float(value["score"]),
        accepted=bool(value["accepted"]),
        reason=value["reason"],
        containment=float(value["containment"]),
        strength=float(value["strength"]),
        agreement=float(value["agreement"]),
        failed=None if failed is None else Finding(failed),
    )
