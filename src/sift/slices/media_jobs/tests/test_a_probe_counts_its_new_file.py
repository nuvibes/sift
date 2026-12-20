# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file is counted new by the probe that counts it as a file, and only where it was handed out as
new; a scan and an import mark it, and every shape of a waiting probe is still found."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import JobContext, JobQueue, register_handler
from sift.slices.library_roots import taking_in
from sift.slices.media_jobs import jobs
from sift.slices.media_jobs.probing import NEW_FILE, probe_is_coming, probe_shapes
from sift.slices.media_jobs.tests.support import Context


@pytest.mark.parametrize(("payload", "new"), [({NEW_FILE: True}, 1), ({}, 0)])
async def test_a_probe_counts_its_file_new_only_where_it_was_handed_out_as_new(
    ingested_video: Ingested,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    payload: dict[str, object],
    new: int,
) -> None:
    context = await context_for("probe", {"asset_id": ingested_video.asset.id, **payload})

    await jobs.probe(context, settings=settings, hardware=hardware)

    assert context.files_arrived == new


async def test_a_scan_marks_the_probe_of_a_new_file_by_the_same_field() -> None:
    assert taking_in.NEW_FILE == NEW_FILE


A_FILE = "01HQ00000000000000000000AA"
SHAPES = [
    {"asset_id": A_FILE},
    {"asset_id": A_FILE, "scan_only": True},
    {"asset_id": A_FILE, NEW_FILE: True},
    {"asset_id": A_FILE, "scan_only": True, NEW_FILE: True},
]


def test_every_shape_a_probe_is_queued_in_is_named() -> None:
    assert sorted(map(str, probe_shapes(A_FILE))) == sorted(map(str, SHAPES))


@pytest.mark.parametrize("shape", SHAPES)
async def test_a_waiting_probe_is_found_in_every_shape(
    job_queue: JobQueue, shape: dict[str, object]
) -> None:
    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("probe", nothing, name="Reading file")
    await job_queue.enqueue("probe", shape)

    assert await probe_is_coming(job_queue, A_FILE)
