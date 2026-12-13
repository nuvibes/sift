# SPDX-License-Identifier: AGPL-3.0-or-later
"""Describing one picture inside the model's own process: prepared, read and scaled there.

Only the model process imports this module (`kernel.ml.steps`); the backend names the step.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from sift.kernel.ml.steps import Infer
from sift.slices.semantic import weights
from sift.slices.semantic.embed import FRAME_SIZE, POOLED, to_unit_length


def picture_input(frame: np.ndarray) -> np.ndarray:
    """One decoded picture (height by width by colour bytes) as the model's batch of one."""
    if frame.shape != (FRAME_SIZE, FRAME_SIZE, 3):
        raise ValueError(
            f"a picture for this model has to be {FRAME_SIZE} by {FRAME_SIZE} in colour, "
            f"and this one is {frame.shape}"
        )
    pixels = frame.astype(np.float32) / 255.0
    pixels = (pixels - 0.5) / 0.5
    return np.transpose(pixels, (2, 0, 1))[None, ...].copy()


def describe(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """The step: one picture's numbers, at unit length, from the set named in `params`."""
    pictures, _, _ = weights.working_set(str(params["family"]))
    output = infer(pictures, picture_input(np.asarray(picture)), [POOLED])
    return {"vector": np.asarray(to_unit_length(np.asarray(output[0]).reshape(-1)))}
