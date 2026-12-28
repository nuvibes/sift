# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a scan already handed on when its process goes, with no cleanup of its own run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import Root
from sift.kernel.db import Database
from sift.slices.library_roots import jobs, scan_pass, taking_in
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests import test_scan_resume as resuming
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_scan_resume import Context, Halt, pictures, rows, taking

small_plan = resuming.small_plan


async def test_every_file_below_a_scans_checkpoint_has_its_read_queued_when_the_process_goes(
    context_for: Context,
    root: Root,
    root_path: Path,
    settings: Settings,
    service: LibraryService,
    temp_db: Database,
    reindexer: RecordingReindexer,
    small_plan: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The next claim starts past the checkpoint, so a read not queued by then is never asked for:
    the file stays without its length, its size and its picture."""
    names = pictures(root_path, 6)
    context = await context_for(jobs.SCAN, {"root_id": root.id})
    taking(monkeypatch, halt_at=5)

    async def nothing_runs(*_args: object) -> None:
        return None

    monkeypatch.setattr(scan_pass, "ask_again_after_cancel", nothing_runs)
    with pytest.raises(Halt):
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    assert await rows(temp_db, "SELECT settled FROM job_plan_marks") == [(3,)]
    placed = dict(await rows(temp_db, "SELECT rel_path, asset_id FROM asset_locations"))
    queued = await rows(temp_db, "SELECT payload FROM jobs WHERE type = ?", taking_in.PROBE)
    settled = {placed[name] for name in names[:3]}
    assert {json.loads(payload)["asset_id"] for (payload,) in queued} == settled
    assert set(reindexer.told) == settled
