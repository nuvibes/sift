# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.slices.backup.service import BackupService
from sift.testing.fixtures import World

from .test_restore import wipe

pytestmark = pytest.mark.anyio


async def test_a_restore_with_no_cache_left_keeps_everything_needed_to_rebuild_it(
    backup: BackupService,
    prepared_db: Database,
    settings: Settings,
    world: World,
    tmp_path: Path,
) -> None:
    thumbnail = settings.cache_dir / "thumbs" / f"{world.solo}.webp"
    thumbnail.parent.mkdir(parents=True, exist_ok=True)
    thumbnail.write_bytes(b"a picture of a frame")
    await prepared_db.execute(
        "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at) "
        "VALUES ('01D', ?, 'thumb', ?, 1)",
        (world.solo, f"thumbs/{world.solo}.webp"),
    )

    exported = tmp_path / "export.sqlite3"
    await backup.export_to(exported)

    await wipe(prepared_db)
    shutil.rmtree(settings.cache_dir)
    assert not settings.cache_dir.exists()

    await backup.restore(exported)

    asset = await prepared_db.fetch_one("SELECT identity FROM assets WHERE id = ?", (world.solo,))
    assert asset is not None and asset["identity"]

    location = await prepared_db.fetch_one(
        "SELECT rel_path, root_id FROM asset_locations WHERE asset_id = ?", (world.solo,)
    )
    assert location is not None and location["rel_path"]
    assert await prepared_db.fetch_one(
        "SELECT abs_path FROM library_roots WHERE id = ?", (location["root_id"],)
    )

    derivative = await prepared_db.fetch_one(
        "SELECT rel_cache_path FROM derivatives WHERE asset_id = ?", (world.solo,)
    )
    assert derivative is not None
    assert not (settings.cache_dir / str(derivative["rel_cache_path"])).exists()


async def test_the_backup_carries_no_cache_bytes(
    backup: BackupService, settings: Settings, world: World, prepared_db: Database, tmp_path: Path
) -> None:
    picture = b"THUMBNAIL-PIXELS-WHICH-BELONG-IN-THE-CACHE"
    thumbnail = settings.cache_dir / "thumbs" / f"{world.solo}.webp"
    thumbnail.parent.mkdir(parents=True, exist_ok=True)
    thumbnail.write_bytes(picture)
    await prepared_db.execute(
        "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at) "
        "VALUES ('01D', ?, 'thumb', ?, 1)",
        (world.solo, f"thumbs/{world.solo}.webp"),
    )

    exported = tmp_path / "export.sqlite3"
    await backup.export_to(exported)

    assert picture not in exported.read_bytes()
