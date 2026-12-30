# SPDX-License-Identifier: AGPL-3.0-or-later
"""A description and the record of it are one write, so no pass ever finds the one alone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic import writing
from sift.slices.semantic.records import Records
from sift.slices.semantic.store import DIMENSION
from sift.slices.semantic.tests import test_service as served
from sift.slices.semantic.tests.test_service import REVISION, _an_asset, picture

pytestmark = pytest.mark.integration

wired = served.wired


async def test_a_file_described_is_on_record_in_the_same_write(
    wired: Any,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dropped between the two, a file would be marked as described and no search would ever find
    it; refused with its record, it holds nothing."""
    service, preferences, _embedder, _reader = wired
    preferences.values[semantic_settings.ENABLED_KEY] = True
    asset_id = await _an_asset(content_store, settings, tmp_path)

    with monkeypatch.context() as patched:
        patched.setattr(writing, "mark_in", _refuses)
        with pytest.raises(RuntimeError, match="no record"):
            await service.describe_frames(asset_id, [(0, picture())])
    assert await service.indexed_frames() == 0

    assert await service.describe_frames(asset_id, [(0, picture())]) == 1
    assert await Records(temp_db).settled_ids(REVISION) == {asset_id}
    assert await service.prune_index() == 0

    found = await service.nearest([1.0] + [0.0] * (DIMENSION - 1), limit=5)
    assert [one.asset_id for one in found] == [asset_id]


def _refuses(*_: object, **__: object) -> None:
    raise RuntimeError("no record")
