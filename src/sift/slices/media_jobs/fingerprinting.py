# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np

from sift.kernel.content import perceptual
from sift.kernel.ml.steps import Infer


def frame_hashes(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    joined = np.asarray(picture).tobytes()
    hashes = []
    start = 0
    for length in params["lengths"]:
        hashes.append(perceptual.phash(joined[start : start + int(length)]))
        start += int(length)
    return {"hashes": hashes}


def scene_hash(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    try:
        shots = [Path(one).read_bytes() for one in params["files"]]
    except OSError as error:
        return {"unread": str(error)}
    if any(not shot for shot in shots):
        return {"hash": None}
    return {"hash": perceptual.video_phash(shots)}
