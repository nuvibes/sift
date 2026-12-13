# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server's side of `regroup_steps`: the steps named, and asked of the preparation pool.

Named by string only (`Step`), so this process never imports the arithmetic it hands off. The
answer is waited for in a thread, so the event loop goes on answering requests meanwhile.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

import numpy as np

from sift.kernel.ml import steps
from sift.kernel.ml.steps import Step

#: Pile up the unnamed faces, work out each pile's middle and keep the old piles' identities.
GROUPED = Step("sift.slices.faces.regroup_steps", "grouped")
#: Every unnamed face against the gallery.
MATCHED = Step("sift.slices.faces.regroup_steps", "matched")

#: A rebuild compares every unnamed face with every other, which grows with the square of them:
#: far past the pool's usual two minutes at a large library, and nothing waits on it but the job.
TIMEOUT_SECONDS = 3600.0


async def ask(
    step: Step, vectors: np.ndarray, params: dict[str, Any], *, rows: Sequence[int] | None = None
) -> dict[str, Any]:
    """The step's answer for these faces (a row each, or the `rows` of them), from the
    preparation pool. The block is cut, copied and sent in a thread, never on the event loop, and
    crosses once, as one shared block."""

    def run() -> dict[str, Any]:
        chosen = vectors if rows is None else vectors[np.asarray(rows, dtype=np.intp)]
        frame = np.ascontiguousarray(chosen, dtype="<f4")
        return steps.POOL.run(step, steps.picture_frame(frame), params, timeout=TIMEOUT_SECONDS)

    return await asyncio.to_thread(run)
