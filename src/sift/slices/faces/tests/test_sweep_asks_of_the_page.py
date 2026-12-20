# SPDX-License-Identifier: AGPL-3.0-or-later
"""A sweep asks of each page which of its files still want a look, and a queued scan asks again
of its one file, so nothing already looked at under the settings is read or scanned twice."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.content.library import Root
from sift.kernel.db import Database
from sift.slices.faces.models import Depth, ScanStatus
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import PassRecord, Store
from sift.slices.faces.tests.conftest import many_files
from sift.testing.fixtures import create_user

FILES = 1000
PAGE = 100


async def _looked_at(service: FaceService, store: Store, asset_ids: list[str]) -> None:
    """Each file looked at to the end under the settings in force, with no face in it."""
    configured = await service.configuration()
    record = PassRecord(
        status=ScanStatus.NO_FACES,
        depth=configured.depth.value,
        coverage=1.0,
        frames_sampled=1,
        detector="test-detector",
        recognizer="test-recognizer",
        settings_digest=configured.digest,
        settings_shape=configured.shape,
        settings_density=configured.density,
    )
    for asset_id in asset_ids:
        await store.replace_pass(asset_id, [], [], record)


async def test_a_sweep_over_a_library_already_looked_at_reads_one_row_a_file(
    service: FaceService,
    store: Store,
    temp_db: Database,
    library: Root,
    monkeypatch: pytest.MonkeyPatch,
    record_property: Callable[[str, object], None],
) -> None:
    """Each page reads the scan rows of its own files, never every file looked at."""
    admin = await create_user(temp_db, Role.ADMIN)
    await _looked_at(service, store, await many_files(temp_db, library, FILES))
    read = 0
    real = temp_db.fetch_all

    async def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal read
        rows = await real(*args, **kwargs)
        if "face_scans" in str(args[0]):
            read += len(rows)
        return rows

    monkeypatch.setattr(temp_db, "fetch_all", counted)

    offset, waiting = 0, []
    while True:
        page, total, walked = await service.needs_scanning_page(admin, offset=offset, limit=PAGE)
        waiting += page
        offset += walked
        if walked == 0 or offset >= total:
            break

    assert waiting == []
    record_property("scan_rows_read", read)
    assert read <= FILES


async def test_a_file_looked_at_under_the_settings_wants_no_second_look(
    service: FaceService, clip: Ingested
) -> None:
    """Asked as `scan` would run: a deeper look than the one made still wants one."""
    assert await service.wants_a_look(clip.asset.id)
    await service.scan(clip.asset.id)

    assert not await service.wants_a_look(clip.asset.id)
    assert await service.wants_a_look(clip.asset.id, depth=Depth.DEEP)
