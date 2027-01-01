# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import numpy as np

from sift.kernel.ml import steps
from sift.kernel.ml.steps import Step

GROUPED = Step("sift.slices.faces.regroup_steps", "grouped")
MATCHED = Step("sift.slices.faces.regroup_steps", "matched")

TIMEOUT_SECONDS = 3600.0


async def ask(
    step: Step, vectors: np.ndarray, params: dict[str, Any], *, rows: Sequence[int] | None = None
) -> dict[str, Any]:

    def run() -> dict[str, Any]:
        chosen = vectors if rows is None else vectors[np.asarray(rows, dtype=np.intp)]
        frame = np.ascontiguousarray(chosen, dtype="<f4")
        return steps.POOL.run(step, steps.picture_frame(frame), params, timeout=TIMEOUT_SECONDS)

    return await asyncio.to_thread(run)
