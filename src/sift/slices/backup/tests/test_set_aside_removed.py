# SPDX-License-Identifier: AGPL-3.0-or-later
"""A repair's set-aside database goes once two backups taken after it are kept, never sooner."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from sift.kernel.db import Database
from sift.kernel.db_repair import set_aside_name
from sift.slices.backup.service import BackupService
from sift.testing.fixtures import FakeClock

pytestmark = pytest.mark.anyio

DAY = 24 * 3600


def _set_aside(beside: Path, name: str) -> Path:
    folder = beside / name
    folder.mkdir()
    (folder / "sift.sqlite3").write_bytes(b"damaged")
    return folder


async def test_the_set_aside_copy_goes_after_the_second_backup_taken_after_it(
    backup: BackupService, prepared_db: Database, fake_clock: FakeClock
) -> None:
    beside = prepared_db.path.parent
    now = fake_clock.now()
    repaired = _set_aside(beside, set_aside_name(now - 60))
    # Written before it carried its offset: the machine's local time.
    legacy = datetime.fromtimestamp(now - 120).strftime("%Y-%m-%d-%H%M%S")
    older = _set_aside(beside, f"damaged-{legacy}")
    later = _set_aside(beside, set_aside_name(now + DAY + 60))
    other = _set_aside(beside, "damaged-notes")

    await backup.run_scheduled()
    assert repaired.exists() and older.exists(), "one backup after it is not two"

    fake_clock.advance(DAY)
    await backup.run_scheduled(pressed=True)

    assert not repaired.exists() and not older.exists()
    assert later.exists(), "a repair after the backups waits for its own two"
    assert other.exists(), "only a name a repair writes is ever taken"


async def test_a_folder_that_cannot_be_read_after_the_backup_is_saved_ends_the_run_well(
    backup: BackupService,
    prepared_db: Database,
    fake_clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The backup is on disk by then: the tidy of old set-asides waits for the next run."""
    from sift.slices.backup import service

    repaired = _set_aside(prepared_db.path.parent, set_aside_name(fake_clock.now() - 60))

    def unread(folder: Path) -> list[Path]:
        raise PermissionError(folder)

    monkeypatch.setattr(service, "_listing", unread)
    saved = await backup.run_scheduled(pressed=True)

    assert saved.exists()
    assert repaired.exists()
