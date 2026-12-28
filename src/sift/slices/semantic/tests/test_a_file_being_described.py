# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file whose description is written and not yet recorded keeps it through a pass's first step."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic.records import Records
from sift.slices.semantic.store import DIMENSION
from sift.slices.semantic.tests import test_service as served
from sift.slices.semantic.tests.test_service import REVISION, _an_asset, picture

pytestmark = pytest.mark.integration

wired = served.wired


async def test_a_pass_that_starts_while_a_file_is_described_leaves_its_description(
    wired: Any,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    temp_db: Database,
) -> None:
    """The description and the record of it are two writes. Dropped between them, the file would
    be marked as described and no search would ever find it."""
    service, preferences, _embedder, _reader = wired
    preferences.values[semantic_settings.ENABLED_KEY] = True
    asset_id = await _an_asset(content_store, settings, tmp_path)
    assert await service.describe_frames(asset_id, [(0, picture())]) == 1

    assert await service.prune_index() == 0

    await Records(temp_db).mark(asset_id, revision=REVISION, frames=1, at_ms=1)
    found = await service.nearest([1.0] + [0.0] * (DIMENSION - 1), limit=5)
    assert [one.asset_id for one in found] == [asset_id]
