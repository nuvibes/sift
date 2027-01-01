# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from sift.kernel.ml.steps import Infer
from sift.slices.semantic import weights
from sift.slices.semantic.embed import FRAME_SIZE, POOLED, to_unit_length, unit_length


def picture_input(frame: np.ndarray) -> np.ndarray:
    if frame.shape != (FRAME_SIZE, FRAME_SIZE, 3):
        raise ValueError(
            f"a picture for this model has to be {FRAME_SIZE} by {FRAME_SIZE} in colour, "
            f"and this one is {frame.shape}"
        )
    return pictures_input(frame[None, ...])


def pictures_input(frames: np.ndarray) -> np.ndarray:
    if frames.ndim != 4 or frames.shape[1:] != (FRAME_SIZE, FRAME_SIZE, 3):
        raise ValueError(
            f"pictures for this model have to be {FRAME_SIZE} by {FRAME_SIZE} in colour, "
            f"and these are {frames.shape[1:]}"
        )
    pixels = np.empty((len(frames), 3, FRAME_SIZE, FRAME_SIZE), dtype=np.float32)
    np.copyto(pixels, np.transpose(frames, (0, 3, 1, 2)))
    pixels /= 255.0
    pixels -= 0.5
    pixels /= 0.5
    return pixels


def describe(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    pictures, _, _ = weights.working_set(str(params["family"]))
    output = infer(pictures, picture_input(np.asarray(picture)), [POOLED])
    return {"vector": np.asarray(to_unit_length(np.asarray(output[0]).reshape(-1)))}


def describe_many(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    pictures, _, _ = weights.working_set(str(params["family"]))
    output = np.asarray(infer(pictures, pictures_input(np.asarray(picture)), [POOLED])[0])
    return {"vectors": np.stack([unit_length(row) for row in output])}
