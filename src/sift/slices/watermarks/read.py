# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

DETECT_LONG_SIDE = 960

DETECT_STEP = 32

LINE_HEIGHT = 48

MAX_LINE_WIDTH = 1200

MIN_LINE_WIDTH = 16

LINE_STEP = 8

INK = 0.3

CONFIDENCE = 0.6

UNCLIP = 1.5

_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STANDARD_DEVIATION = np.array([0.229, 0.224, 0.225], np.float32)

_LOW_PERCENTILE = 2.0
_HIGH_PERCENTILE = 98.0

_FLAT = 8.0

_SAMPLE_STRIDE = 4

TINY = 4


@dataclass(frozen=True, slots=True)
class Piece:
    name: str
    pixels: np.ndarray


def pieces_of(frame: np.ndarray, layout: Sequence[tuple[str, int, int]]) -> list[Piece]:
    pieces = []
    at = 0
    for name, width, height in layout:
        pieces.append(Piece(name=name, pixels=frame[at : at + height, :width]))
        at += height
    return pieces


def detect_size(width: int, height: int) -> tuple[int, int]:
    scale = min(DETECT_LONG_SIDE / max(width, height), 1.0)
    return (
        max(DETECT_STEP, round(width * scale / DETECT_STEP) * DETECT_STEP),
        max(DETECT_STEP, round(height * scale / DETECT_STEP) * DETECT_STEP),
    )


def stretch_tables(crop: np.ndarray) -> np.ndarray:
    tables = np.empty((crop.shape[2], 256), np.uint8)
    sample = crop[::_SAMPLE_STRIDE, ::_SAMPLE_STRIDE]
    values = np.arange(256, dtype=np.float32)
    for channel in range(crop.shape[2]):
        low, high = np.percentile(sample[:, :, channel], (_LOW_PERCENTILE, _HIGH_PERCENTILE))
        if high - low < _FLAT:
            tables[channel] = np.arange(256, dtype=np.uint8)
            continue
        tables[channel] = np.clip((values - low) * 255.0 / (high - low), 0, 255).astype(np.uint8)
    return tables


def apply_tables(crop: np.ndarray, tables: np.ndarray) -> np.ndarray:
    out = np.empty_like(crop)
    for channel in range(crop.shape[2]):
        out[:, :, channel] = tables[channel][crop[:, :, channel]]
    return out


def stretch(crop: np.ndarray) -> np.ndarray:
    return apply_tables(crop, stretch_tables(crop))


def resample(picture: np.ndarray, width: int, height: int) -> np.ndarray:
    source_height, source_width = picture.shape[:2]
    if (source_width, source_height) == (width, height):
        return picture
    columns = (np.arange(width, dtype=np.float32) + 0.5) * source_width / width - 0.5
    rows = (np.arange(height, dtype=np.float32) + 0.5) * source_height / height - 0.5
    columns = np.clip(columns, 0, source_width - 1)
    rows = np.clip(rows, 0, source_height - 1)
    left = np.floor(columns).astype(np.int64)
    top = np.floor(rows).astype(np.int64)
    right = np.minimum(left + 1, source_width - 1)
    bottom = np.minimum(top + 1, source_height - 1)
    across = (columns - left)[None, :, None]
    down = (rows - top)[:, None, None]
    values = picture.astype(np.float32)
    upper = values[top[:, None], left[None, :]] * (1 - across) + (
        values[top[:, None], right[None, :]] * across
    )
    lower = values[bottom[:, None], left[None, :]] * (1 - across) + (
        values[bottom[:, None], right[None, :]] * across
    )
    blended = np.clip(upper * (1 - down) + lower * down, 0, 255)
    return np.asarray(blended, dtype=picture.dtype)


def for_detector(crop: np.ndarray) -> np.ndarray:
    width, height = detect_size(crop.shape[1], crop.shape[0])
    small = resample(crop, width, height).astype(np.float32) / 255.0
    return np.transpose((small - _MEAN) / _STANDARD_DEVIATION, (2, 0, 1))[None, ...].copy()


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    padded = np.concatenate(([False], flags, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return list(zip(edges[0::2].tolist(), edges[1::2].tolist(), strict=True))


def _joined(runs: list[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    joined: list[tuple[int, int]] = []
    for start, stop in runs:
        if joined and start - joined[-1][1] <= gap:
            joined[-1] = (joined[-1][0], stop)
        else:
            joined.append((start, stop))
    return joined


def strips(
    answer: np.ndarray, *, ink: float = INK, confidence: float = CONFIDENCE, unclip: float = UNCLIP
) -> list[tuple[int, int, int, int]]:
    mask = answer > ink
    height, width = mask.shape
    found: list[tuple[int, int, int, int]] = []
    for top, bottom in _runs(mask.any(axis=1)):
        tall = bottom - top
        if tall < 3:
            continue
        for left, right in _joined(_runs(mask[top:bottom].any(axis=0)), tall):
            wide = right - left
            if wide < 3:
                continue
            if float(answer[top:bottom, left:right].mean()) < confidence:
                continue
            grown = round(wide * tall * unclip / (2 * (wide + tall)))
            found.append(
                (
                    max(0, left - grown),
                    max(0, top - grown),
                    min(width, right + grown),
                    min(height, bottom + grown),
                )
            )
    return found


def cuts(crop: np.ndarray, answer: np.ndarray) -> list[np.ndarray]:
    tall, wide = crop.shape[0], crop.shape[1]
    down, across = answer.shape
    found = []
    for left, top, right, bottom in strips(answer):
        cut = crop[
            round(top * tall / down) : round(bottom * tall / down),
            round(left * wide / across) : round(right * wide / across),
        ]
        if cut.shape[0] < TINY or cut.shape[1] < TINY:
            continue
        found.append(cut)
    return found


def for_reader(pieces: list[np.ndarray]) -> np.ndarray:
    scaled = []
    widest = MIN_LINE_WIDTH
    for piece in pieces:
        tall, wide = piece.shape[:2]
        width = max(MIN_LINE_WIDTH, min(MAX_LINE_WIDTH, -(-wide * LINE_HEIGHT // tall)))
        scaled.append(resample(piece, width, LINE_HEIGHT))
        widest = max(widest, width)
    widest = -(-widest // LINE_STEP) * LINE_STEP
    batch = np.zeros((len(scaled), 3, LINE_HEIGHT, widest), np.float32)
    for at, piece in enumerate(scaled):
        centred = (piece[:, :, ::-1].astype(np.float32) / 255.0 - 0.5) / 0.5
        batch[at, :, :, : piece.shape[1]] = np.transpose(centred, (2, 0, 1))
    return batch
