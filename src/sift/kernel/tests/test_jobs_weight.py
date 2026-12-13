# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run's weight per product, on its top row, raised by what a running step of it hands out."""

from __future__ import annotations

import pytest

from sift.kernel.jobs import JobQueue
from sift.kernel.tests.jobs_helpers import noop_handler

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def test_a_running_step_raises_its_runs_weight_and_nothing_else(job_queue: JobQueue) -> None:
    noop_handler("probe")
    top = await job_queue.enqueue("probe", {"each": {"faces": 3}})
    bare = await job_queue.enqueue("probe", {"left": 1})
    first = await job_queue.claim("w")
    assert first is not None and first.id == top

    raised = await job_queue.add_to_weight(top, "w", {"faces": 2, "meaning": 1, "music": 0})
    assert raised
    row = await job_queue.get(top)
    assert row is not None and row.payload["each"] == {"faces": 5, "meaning": 1}

    assert not await job_queue.add_to_weight(top, "somebody-else", {"faces": 1}), "fenced"
    second = await job_queue.claim("w")
    assert second is not None and second.id == bare
    assert not await job_queue.add_to_weight(bare, "w", {"faces": 1}), "a run with no weight"
    plain = await job_queue.get(bare)
    assert plain is not None and plain.payload == {"left": 1}
