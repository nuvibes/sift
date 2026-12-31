# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Scan run's new files are a part of its files: its History line never says more new than files.

A walk hands each file it imports to a probe of its own, which is where the file is counted; the
file is new where it is counted, so a probe still waiting when the run closes counts in neither.
"""

from __future__ import annotations

import json

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger

FAMILIES = {"scan": Family.SCAN, "probe": Family.SCAN}


@pytest.fixture(autouse=True)
def _a_run_ends_when_its_family_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0.0)


async def _said(temp_db: Database) -> dict[str, object]:
    (event,) = await temp_db.fetch_all("SELECT payload FROM workbench_decisions WHERE verb = 'ran'")
    return dict(json.loads(event["payload"]))


async def test_a_job_never_says_more_files_new_than_it_finished(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    ledger = Ledger(
        temp_db, machine="a box", profile="abc123", version="0.1.0", families_of=FAMILIES
    )
    await ledger.start()

    # The walk read six files and handed each to a probe; four of those probes ran in this run.
    ledger.finished("scan", duration_ms=10, ok=True, units=0, arrived=6)
    for _ in range(4):
        ledger.finished("probe", duration_ms=10, ok=True, media_type="video", arrived=1)
    await ledger.settle({"scan": 0, "probe": 0}, settings={})

    said = await _said(temp_db)
    assert said["files"] == 4
    assert said["new"] == 4


async def test_a_run_that_touched_no_file_has_no_line_unless_it_is_a_scan(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    book = Ledger(temp_db, families_of={**FAMILIES, "generate": Family.GENERATE})
    for job_type, units, ok in (("generate", 0, True), ("generate", 0, False), ("scan", 0, True)):
        book.finished(job_type, duration_ms=1, ok=ok, units=units)
        await book.settle({}, settings={})
    rows = await temp_db.fetch_all(
        "SELECT payload FROM workbench_decisions WHERE verb = 'ran' ORDER BY rowid"
    )
    said = [json.loads(row["payload"]) for row in rows]
    assert [(one["family"], one["jobs_failed"]) for one in said] == [("generate", 1), ("scan", 0)]
