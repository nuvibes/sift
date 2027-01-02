# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest

from sift.kernel.access import gone_from_hidden
from sift.kernel.db import Database
from sift.slices.backup.service import BackupService
from sift.testing.fixtures import Actors

from .conftest import database_in

pytestmark = pytest.mark.anyio

NAMED = (
    "INSERT INTO file_departures (asset_id, ended_at, viewers_known) VALUES ('a-gone', 0, 0)",
    "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known, held)"
    " SELECT id, 'tag', 't-gone', 0, 1 FROM users",
    "INSERT INTO gone_from_hidden (user_id, kind, thing_id)"
    " SELECT id, 'tag', 't-hidden' FROM users",
)


def _from_before_it_was_kept(backup: Path) -> None:
    file = sqlite3.connect(backup)
    names = file.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%gone_from_hidden%'"
    ).fetchall()
    for (name,) in names:
        # nosemgrep: sift-no-string-built-sql
        file.execute(f"DROP TRIGGER {name}")
    file.execute("DROP TABLE gone_from_hidden")
    file.execute("DROP TABLE gone_never_hidden")
    file.execute("DELETE FROM schema_version WHERE component = 'gone_from_hidden'")
    file.execute("UPDATE schema_version SET version = 10 WHERE component = 'insights'")
    file.commit()
    file.close()


async def _not_known(db: Database) -> int:
    async with db.write() as connection:
        return (await gone_from_hidden.not_known(connection)).rows


@pytest.mark.parametrize("older", [True, False], ids=["before the record", "with the record"])
async def test_what_a_backup_holds_back_is_held_back_when_it_is_restored(
    backup: BackupService, prepared_db: Database, actors: Actors, tmp_path: Path, older: bool
) -> None:
    for statement in NAMED:
        await prepared_db.execute(statement)
    saved = tmp_path / "saved.sqlite3"
    await backup.export_to(saved)
    saved = database_in(saved)
    if older:
        _from_before_it_was_kept(saved)

    for _ in range(2):
        await backup.restore(saved, actors.admin)
        assert await prepared_db.fetch_one("SELECT 1 FROM file_departures") is not None
        assert await _not_known(prepared_db) > 0
        known = await prepared_db.fetch_all("SELECT 1 FROM gone_from_hidden WHERE known = 1")
        assert bool(known) is not older
