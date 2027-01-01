# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping, Sequence

import numpy as np

from sift.slices.faces import tuning
from sift.slices.faces.crop import CHIP_SIZE, LANDMARK_TEMPLATE, Aligned, AlignmentError
from sift.slices.faces.detect import moved
from sift.slices.faces.models import Box, Detection

_STRIDES = (8, 16, 32)

_ANCHOR_BOXES = 2
_PYRAMID_BOXES = 1

REFINE_MARGIN = 0.8


def letterbox(frame: np.ndarray, size: int) -> tuple[np.ndarray, float]:
    height, width = frame.shape[:2]
    scale = min(size / height, size / width)
    new_height = max(1, round(height * scale))
    new_width = max(1, round(width * scale))
    canvas = np.zeros((size, size, 3), dtype=np.uint8)
    canvas[:new_height, :new_width] = _resize(frame, new_width, new_height)
    return canvas, scale


def _resize(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    source_height, source_width = frame.shape[:2]
    rows = (np.arange(height) * (source_height / height)).astype(np.int64)
    columns = (np.arange(width) * (source_width / width)).astype(np.int64)
    picked = frame[np.clip(rows, 0, source_height - 1)][:, np.clip(columns, 0, source_width - 1)]
    return np.asarray(picked, dtype=np.uint8)


def add_border(frame: np.ndarray, fraction: float) -> tuple[np.ndarray, int, int]:
    height, width = frame.shape[:2]
    pad_y = int(height * fraction)
    pad_x = int(width * fraction)
    bordered = np.zeros((height + 2 * pad_y, width + 2 * pad_x, 3), dtype=np.uint8)
    bordered[pad_y : pad_y + height, pad_x : pad_x + width] = frame
    return bordered, pad_x, pad_y


def suppress(boxes: np.ndarray, scores: np.ndarray, threshold: float) -> list[int]:
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size:
        best = int(order[0])
        keep.append(best)
        rest = order[1:]
        if rest.size == 0:
            break
        left = np.maximum(x1[best], x1[rest])
        top = np.maximum(y1[best], y1[rest])
        right = np.minimum(x2[best], x2[rest])
        bottom = np.minimum(y2[best], y2[rest])
        overlap_area = np.maximum(0.0, right - left) * np.maximum(0.0, bottom - top)
        union = areas[best] + areas[rest] - overlap_area
        order = rest[(overlap_area / np.maximum(union, 1e-9)) <= threshold]
    return keep


def anchor_blob(canvas: np.ndarray) -> np.ndarray:
    return ((canvas.astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[None].copy()


def pyramid_blob(canvas: np.ndarray) -> np.ndarray:
    return canvas[:, :, ::-1].astype(np.float32).transpose(2, 0, 1)[None].copy()


BLOBS: dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "accurate": anchor_blob,
    "permissive": pyramid_blob,
}


def fit(
    frame: np.ndarray, family: str, size: int = tuning.DETECTOR_INPUT
) -> tuple[np.ndarray, float]:
    canvas, scale = letterbox(frame, size)
    return BLOBS[family](canvas), scale


@functools.lru_cache(maxsize=16)
def _grid(size: int, stride: int, anchors: int) -> np.ndarray:
    side = size // stride
    rows, columns = np.mgrid[:side, :side]
    points = np.stack([columns.ravel(), rows.ravel()], axis=-1).astype(np.float32)
    if anchors > 1:
        points = np.repeat(points, anchors, axis=0)
    points.setflags(write=False)
    return points


def read_anchor(
    outputs: Sequence[np.ndarray], scale: float, threshold: float, size: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    levels = len(_STRIDES)
    boxes: list[np.ndarray] = []
    points: list[np.ndarray] = []
    scores: list[np.ndarray] = []
    for index, stride in enumerate(_STRIDES):
        score = outputs[index].reshape(-1)
        chosen = np.nonzero(score >= threshold)[0]
        if chosen.size == 0:
            continue
        edges = outputs[index + levels].reshape(-1, 4)[chosen] * stride
        marks = outputs[index + levels * 2].reshape(-1, 5, 2)[chosen] * stride
        centres = _grid(size, stride, _ANCHOR_BOXES)[chosen] * stride
        boxes.append(
            np.stack(
                [
                    centres[:, 0] - edges[:, 0],
                    centres[:, 1] - edges[:, 1],
                    centres[:, 0] + edges[:, 2],
                    centres[:, 1] + edges[:, 3],
                ],
                axis=-1,
            )
        )
        points.append(centres[:, None, :] + marks)
        scores.append(score[chosen])
    return _gather(boxes, points, scores, scale)


def read_pyramid(
    named: Mapping[str, np.ndarray], scale: float, threshold: float, size: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    boxes: list[np.ndarray] = []
    points: list[np.ndarray] = []
    scores: list[np.ndarray] = []
    for stride in _STRIDES:
        objectness = named[f"obj_{stride}"].reshape(-1)
        face = named[f"cls_{stride}"].reshape(-1)
        score = np.sqrt(np.clip(objectness, 0.0, 1.0) * np.clip(face, 0.0, 1.0))
        chosen = np.nonzero(score >= threshold)[0]
        if chosen.size == 0:
            continue
        shape = named[f"bbox_{stride}"].reshape(-1, 4)[chosen]
        marks = named[f"kps_{stride}"].reshape(-1, 5, 2)[chosen]
        centres = _grid(size, stride, _PYRAMID_BOXES)[chosen]
        centre_x = (centres[:, 0] + shape[:, 0]) * stride
        centre_y = (centres[:, 1] + shape[:, 1]) * stride
        width = np.exp(shape[:, 2]) * stride
        height = np.exp(shape[:, 3]) * stride
        boxes.append(
            np.stack(
                [
                    centre_x - width / 2,
                    centre_y - height / 2,
                    centre_x + width / 2,
                    centre_y + height / 2,
                ],
                axis=-1,
            )
        )
        points.append((centres[:, None, :] + marks) * stride)
        scores.append(score[chosen])
    return _gather(boxes, points, scores, scale)


def read(
    family: str,
    outputs: Sequence[np.ndarray],
    names: Sequence[str],
    *,
    scale: float,
    threshold: float,
    timestamp_ms: int,
    size: int = tuning.DETECTOR_INPUT,
) -> list[Detection]:
    if family == "permissive":
        named = dict(zip(names, outputs, strict=True))
        boxes, landmarks, scores = read_pyramid(named, scale, threshold, size)
    else:
        boxes, landmarks, scores = read_anchor(outputs, scale, threshold, size)
    if len(boxes) == 0:
        return []
    keep = suppress(boxes, scores, tuning.DETECTOR_OVERLAP)
    found = []
    for index in keep:
        x1, y1, x2, y2 = boxes[index]
        found.append(
            Detection(
                box=Box(
                    x=round(float(x1)),
                    y=round(float(y1)),
                    width=max(1, round(float(x2 - x1))),
                    height=max(1, round(float(y2 - y1))),
                ),
                score=float(scores[index]),
                landmarks=tuple((float(px), float(py)) for px, py in landmarks[index]),
                timestamp_ms=timestamp_ms,
            )
        )
    return found


def closer_window(
    height: int, width: int, box: Box, margin: float = REFINE_MARGIN
) -> tuple[int, int, int, int] | None:
    centre_x, centre_y = box.centre()
    half = max(box.width, box.height) * (1 + margin) / 2
    left = int(max(0, centre_x - half))
    top = int(max(0, centre_y - half))
    right = int(min(width, centre_x + half))
    bottom = int(min(height, centre_y + half))
    if right - left < 24 or bottom - top < 24:
        return None
    return left, top, right, bottom


def sharpened(detection: Detection, found: Sequence[Detection], left: int, top: int) -> Detection:
    if not found:
        return detection
    best = moved(max(found, key=lambda item: item.box.area), left, top)
    return Detection(
        box=best.box,
        score=detection.score,
        landmarks=best.landmarks,
        timestamp_ms=detection.timestamp_ms,
    )


def _gather(
    boxes: list[np.ndarray], points: list[np.ndarray], scores: list[np.ndarray], scale: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not boxes:
        empty = np.zeros((0, 4), dtype=np.float32)
        return empty, np.zeros((0, 5, 2), dtype=np.float32), np.zeros((0,), dtype=np.float32)
    return (
        np.concatenate(boxes) / scale,
        np.concatenate(points) / scale,
        np.concatenate(scores),
    )


def similarity_transform(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    if source.shape != (5, 2) or target.shape != (5, 2):
        raise AlignmentError("alignment needs five landmarks")

    source = source.astype(np.float64)
    target = target.astype(np.float64)
    source_mean = source.mean(axis=0)
    target_mean = target.mean(axis=0)
    source_centred = source - source_mean
    target_centred = target - target_mean

    variance = float((source_centred**2).sum(axis=1).mean())
    if variance <= 0:
        raise AlignmentError("the five landmarks are all in the same place")

    covariance = target_centred.T @ source_centred / len(source)
    u, singular, vt = np.linalg.svd(covariance)
    correction = np.ones(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        correction[1] = -1.0
    rotation = u @ np.diag(correction) @ vt
    scale = float(singular @ correction) / variance

    matrix = np.eye(3, dtype=np.float64)
    matrix[:2, :2] = scale * rotation
    matrix[:2, 2] = target_mean - scale * rotation @ source_mean
    return matrix


_CORE_MARGIN = 0.5


def _core_of_the_template() -> tuple[float, float, float, float]:
    points = np.array(LANDMARK_TEMPLATE, dtype=np.float64)
    eyes = points[:2].mean(axis=0)
    mouth = points[3:].mean(axis=0)
    margin = float(np.hypot(*(mouth - eyes))) * _CORE_MARGIN
    left, top = points.min(axis=0) - margin
    right, bottom = points.max(axis=0) + margin
    return float(left), float(top), float(right), float(bottom)


_CORE = _core_of_the_template()


def _core_bounds(size: int) -> tuple[int, int, int, int]:
    scale = size / CHIP_SIZE
    left, top, right, bottom = (round(edge * scale) for edge in _CORE)
    return max(0, left), max(0, top), min(size, right), min(size, bottom)


def _mirror(index: np.ndarray, size: int) -> np.ndarray:
    if size == 1:
        return np.zeros_like(index)
    period = 2 * size - 2
    folded = np.abs(index) % period
    return np.where(folded >= size, period - folded, folded)


def warp(frame: np.ndarray, matrix: np.ndarray, *, size: int = CHIP_SIZE) -> Aligned:
    inverse = np.linalg.inv(matrix)
    ys, xs = np.mgrid[:size, :size]
    grid = np.stack([xs.ravel(), ys.ravel(), np.ones(size * size)], axis=-1)
    mapped = grid @ inverse.T

    height, width = frame.shape[:2]
    source_x = mapped[:, 0]
    source_y = mapped[:, 1]
    left = np.floor(source_x).astype(np.int64)
    top = np.floor(source_y).astype(np.int64)
    fraction_x = (source_x - left)[:, None]
    fraction_y = (source_y - top)[:, None]

    left_clamped = _mirror(left, width)
    right_clamped = _mirror(left + 1, width)
    top_clamped = _mirror(top, height)
    bottom_clamped = _mirror(top + 1, height)

    pixels = frame.astype(np.float32)
    upper = (
        pixels[top_clamped, left_clamped] * (1 - fraction_x)
        + pixels[top_clamped, right_clamped] * fraction_x
    )
    lower = (
        pixels[bottom_clamped, left_clamped] * (1 - fraction_x)
        + pixels[bottom_clamped, right_clamped] * fraction_x
    )
    blended = upper * (1 - fraction_y) + lower * fraction_y
    chip = np.clip(blended, 0, 255).astype(np.uint8).reshape(size, size, 3)

    inside = (source_x >= 0) & (source_x <= width - 1) & (source_y >= 0) & (source_y <= height - 1)
    left_edge, top_edge, right_edge, bottom_edge = _core_bounds(size)
    core = inside.reshape(size, size)[top_edge:bottom_edge, left_edge:right_edge]
    return Aligned(chip=chip, containment=float(core.mean()) if core.size else float(inside.mean()))


def align(
    frame: np.ndarray,
    landmarks: tuple[tuple[float, float], ...],
    *,
    size: int = CHIP_SIZE,
) -> Aligned:
    template = np.array(LANDMARK_TEMPLATE, dtype=np.float64) * (size / CHIP_SIZE)
    matrix = similarity_transform(np.array(landmarks, dtype=np.float64), template)
    return warp(frame, matrix, size=size)
