# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer that nothing gone before it was kept was ever hidden outlives a restore: a backup from
before it, whichever version saved it, comes back with it, and another library's does not."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (a backup's file, changed)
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
    """Take out of a backup's file what the version that first kept this added to it."""
    file = sqlite3.connect(backup)
    names = file.execute(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%gone_from_hidden%'"
    ).fetchall()
    for (name,) in names:
        # nosemgrep: sift-no-string-built-sql (a trigger's name, read from this file's schema)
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


@pytest.mark.parametrize("older", [True, False], ids=["before the record", "before the answer"])
@pytest.mark.parametrize("answered", [True, False])
async def test_a_backup_from_before_the_answer_comes_back_with_it(
    backup: BackupService,
    prepared_db: Database,
    actors: Actors,
    tmp_path: Path,
    older: bool,
    answered: bool,
) -> None:
    for statement in NAMED:
        await prepared_db.execute(statement)
    saved = tmp_path / "saved.sqlite3"
    await backup.export_to(saved)
    saved = database_in(saved)
    if older:
        _from_before_it_was_kept(saved)
    if answered:
        await gone_from_hidden.say_never_hidden(prepared_db)
    said = await gone_from_hidden.said_never_hidden(prepared_db)

    await backup.restore(saved, actors.admin)

    assert await prepared_db.fetch_one("SELECT 1 FROM file_departures") is not None, "it came back"
    assert (await _not_known(prepared_db) == 0) is answered
    assert await gone_from_hidden.said_never_hidden(prepared_db) == said
    if not older:
        known = await prepared_db.fetch_all("SELECT 1 FROM gone_from_hidden WHERE known = 1")
        assert known, "what is known is held whatever was said of the rest"
    # Restored once more from the same file, it is not asked for again.
    await backup.restore(saved, actors.admin)
    assert (await _not_known(prepared_db) == 0) is answered


async def test_a_backup_that_holds_the_answer_keeps_it_where_the_library_running_has_none(
    backup: BackupService, prepared_db: Database, actors: Actors, tmp_path: Path
) -> None:
    await gone_from_hidden.say_never_hidden(prepared_db)
    saved = tmp_path / "saved.sqlite3"
    await backup.export_to(saved)
    await prepared_db.execute("DELETE FROM gone_never_hidden")
    await backup.restore(saved, actors.admin)
    assert await gone_from_hidden.said_never_hidden(prepared_db) is not None


async def test_another_librarys_backup_is_not_given_the_answer(
    backup: BackupService, prepared_db: Database, actors: Actors, tmp_path: Path
) -> None:
    """Nobody said anything of what went from that one."""
    for statement in NAMED:
        await prepared_db.execute(statement)
    saved = tmp_path / "saved.sqlite3"
    await backup.export_to(saved)
    await gone_from_hidden.say_never_hidden(prepared_db)
    saved = database_in(saved)
    file = sqlite3.connect(saved)
    file.execute("UPDATE users SET id = 'x' || substr(id, 2)")
    file.execute("UPDATE gone_from_hidden SET user_id = 'x' || substr(user_id, 2)")
    file.commit()
    file.close()
    await backup.restore(saved, actors.admin)
    assert await gone_from_hidden.said_never_hidden(prepared_db) is None
    assert await _not_known(prepared_db) > 0
