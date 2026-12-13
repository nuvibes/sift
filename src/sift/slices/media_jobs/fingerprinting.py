# SPDX-License-Identifier: AGPL-3.0-or-later
"""The near-duplicate fingerprints' arithmetic, run in a preparation process.

Only a step process imports this module (`kernel.ml.steps`); the backend names the steps. The
frames arrive as one block of shared memory and only the hashes come back.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from sift.kernel.content import perceptual
from sift.kernel.ml.steps import Infer


def frame_hashes(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """The fingerprint of each frame, cut from one run of bytes at the lengths in `params`."""
    joined = np.asarray(picture).tobytes()
    hashes = []
    start = 0
    for length in params["lengths"]:
        hashes.append(perceptual.phash(joined[start : start + int(length)]))
        start += int(length)
    return {"hashes": hashes}


def scene_hash(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """The stash-box fingerprint of the stills written to `params["files"]`, in order.

    A still that could not be read is said in `unread`, so the asker raises it as it was."""
    try:
        shots = [Path(one).read_bytes() for one in params["files"]]
    except OSError as error:
        return {"unread": str(error)}
    if any(not shot for shot in shots):
        return {"hash": None}
    return {"hash": perceptual.video_phash(shots)}
