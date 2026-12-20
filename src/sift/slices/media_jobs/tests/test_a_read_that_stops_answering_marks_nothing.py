# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file whose storage stopped answering while it was read again is not judged: no verdict says
its bytes are broken, and the pass stops for the storage rather than stepping over the file."""

from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Ingested, VerdictProduct
from sift.kernel.hardware import HardwareReport
from sift.slices.media_jobs import activity_families, corrections, jobs, tuning
from sift.slices.media_jobs.tests.support import Context
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = [pytest.mark.integration]


async def test_a_file_read_again_as_its_storage_stops_answering_gets_no_verdict(
    ingested_video: Ingested,
    context_for: Context,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tuning, "REIDENTIFY_BATCH", 1)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", 0.3)
    asset_id = ingested_video.asset.id
    await content_store._db.execute(
        "UPDATE assets SET identity = 'old', identity_version = 0 WHERE id = ?", (asset_id,)
    )
    content_store._legacy_remaining = None
    released = threading.Event()

    def hangs(path: Path, **options: object) -> object:
        released.wait(EVENTUALLY_SECONDS)
        raise AssertionError("never read")

    monkeypatch.setattr(corrections, "verify_ingress", hangs)
    try:
        with pytest.raises(lanes.StoppedAnswering):
            await jobs.reidentify(
                await context_for(jobs.REIDENTIFY, {}), settings=settings, hardware=hardware
            )
        assert await content_store.verdict_of(asset_id, VerdictProduct.IDENTITY) is None
    finally:
        released.set()
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while lanes.stuck():
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)


class _Folders:
    def __init__(self, *where: str) -> None:
        self.where = where

    async def roots(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=path.rsplit("/", 1)[-1], abs_path=path) for path in self.where]


async def test_activity_says_which_library_folders_stopped_answering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lanes, "installed", lambda: SimpleNamespace(readings=dict))
    monkeypatch.setattr(activity_families._SHARE_WAITS, "busiest", lambda *_: None)
    monkeypatch.setattr(lanes, "storage_for", lambda path: SimpleNamespace(key=path.parts[1]))
    monkeypatch.setattr(lanes, "stuck", lambda: {"nas": 1})

    folders: Any = _Folders("/nas/Films", "/disk/Local", "/nas/Trips")
    said = await activity_families._paced_by(folders)
    assert said == activity_families.NOT_ANSWERING.format(folders="Films and Trips")
    local: Any = _Folders("/disk/Local")
    assert await activity_families._paced_by(local) is None
