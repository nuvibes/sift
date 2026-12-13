# SPDX-License-Identifier: AGPL-3.0-or-later
"""The walk of a file's index for its worst audio-to-video gap, run in a preparation process.

Only a step process imports this module (`kernel.ml.steps`); the backend names the step. The walk
is one Python step per sample, so an hour of video is hundreds of thousands of them.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sift.kernel import mp4
from sift.kernel.ml.steps import Infer


def worst_gap(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    """`mp4.worst_gap` of the file at `params["path"]`."""
    return {"gap": mp4.worst_gap(Path(str(params["path"])))}
