# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which files a run gave up on, kept in its own History line as it ends."""

from __future__ import annotations

import json
from typing import Any

import pytest

from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import run_failures
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.run_failures import RunFailures

pytestmark = pytest.mark.integration

UNREADABLE = "Invalid data found when processing input"
READ = "A file couldn't be read. It may be damaged or only partly downloaded."


async def _file(database: Database, name: str) -> str:
    asset_id = new_id()
    await database.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, ?, 'video', ?, 0)",
        (asset_id, f"digest-{asset_id}", name),
    )
    return asset_id


async def test_a_run_keeps_the_files_it_gave_up_on_and_why(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    await temp_db.initialize_schema()
    ledger = Ledger(temp_db, families_of={"probe": Family.SCAN})
    beach, dune = await _file(temp_db, "beach.mp4"), await _file(temp_db, "dune.mp4")
    # A try that is tried again is counted as a try and is no file's failure.
    ledger.finished("probe", duration_ms=1, ok=False, asset_id=beach)
    for one in (beach, dune, dune):
        ledger.finished("probe", duration_ms=1, ok=False, failed_with=UNREADABLE, asset_id=one)
    ledger.finished("probe", duration_ms=1, ok=False, failed_with="The folder went away.")
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0)
    await ledger.settle({}, settings={})

    (row,) = await temp_db.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    kept: dict[str, Any] = json.loads(row["payload"])["failed"]
    assert kept == {
        "total": 3,
        "files": [{"why": READ, "n": 2, "files": [[dune, "dune.mp4"], [beach, "beach.mp4"]]}],
        "others": [{"why": "The folder went away.", "n": 1}],
    }


async def test_a_run_that_failed_on_very_many_keeps_the_newest_and_counts_them_all(
    temp_db: Database, content_store: ContentStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_failures, "FAILED_KEPT", 2)
    failures = RunFailures()
    for name in ("a", "b", "c"):
        failures.add(name, READ)
    async with temp_db.write() as connection:
        kept = await failures.kept(connection)
    assert kept["total"] == 3
    assert kept["files"] == [{"why": READ, "n": 3, "files": [["c", None], ["b", None]]}]
