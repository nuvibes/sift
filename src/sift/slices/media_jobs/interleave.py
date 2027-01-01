# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sift.kernel import mp4
from sift.kernel.ml.steps import Infer


def worst_gap(picture: Any, params: Mapping[str, Any], infer: Infer) -> dict[str, Any]:
    return {"gap": mp4.worst_gap(Path(str(params["path"])))}
