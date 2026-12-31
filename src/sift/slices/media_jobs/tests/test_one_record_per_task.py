# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a task stands is said once, on Activity's row: its card on Tasks names the rows it is."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.slices.media_jobs.tests.support import counted_page
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.slices.media_jobs.tests.test_what_waits_for_a_run import FILES, _library, _row, _write
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]


def _records(client: TestClient) -> dict[str, Any]:
    """Each row's record, as Activity has it."""
    page = client.get("/api/jobs").json()
    rows = {key: one["record"] for key, one in page["families"].items()}
    return rows | {one["task"]: one["record"] for one in page["housekeeping"]}


def _seed(client: TestClient, n: int, job_type: str, **more: Any) -> str:
    """A task of this type, blocked, which no worker of the app takes."""
    job_id = f"01HY00000000000000000000B{n}"
    path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_job(path, job_id, state="blocked", job_type=job_type, payload=more)
    return job_id


def test_a_card_names_its_rows_and_says_nothing_of_its_own(client: TestClient) -> None:
    """Two answers read at two moments are two records however alike they are made: over an
    import of 60 files the card and the row disagreed on In progress in 29 of 135 readings."""
    sign_in(client, "admin")
    tasks = {one["id"]: one for one in client.get("/api/tasks").json()["tasks"]}
    page = counted_page(client)
    chores = {one["job_type"] for one in page["housekeeping"]}
    parts = {key: {part["type"] for part in one["parts"]} for key, one in page["families"].items()}
    rows = {key: [(row["key"], row["parts"]) for row in one["rows"]] for key, one in tasks.items()}
    assert rows["scan"] == [("scan", [])]
    assert rows["smart-search"] == [("semantic", [])]
    assert rows["identify"] == [("identify", []), ("semantic", [])]
    # The fingerprints of Generate's own run, and not the music's beside them on that row.
    assert rows["generate"] == [("generate", []), ("fingerprint", ["fingerprint_file"])]
    assert rows["music"] == [("fingerprint", ["audio_fingerprint"])]
    assert rows["faces"] == [("identify", ["face_scan"])]
    assert rows["backup"] == [("backup_run", [])]
    for key, one in tasks.items():
        assert (one["record"] is None) is bool(one["rows"]), key
        for row, of in rows[key]:
            assert row in parts or row in chores, (key, row)
            assert not of or set(of) <= parts[row], (key, row)


def test_a_file_that_cannot_be_made_is_refused_and_is_not_left(client: TestClient) -> None:
    sign_in(client, "admin")
    _library(client)
    _write(
        client,
        "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
        " VALUES (?, 'thumbnails', 'unreadable', 'test', 0, 1)",
        (FILES[0],),
    )
    _row(client, "generate")
    rows = _records(client)
    assert rows["generate"]["left"] == {"queued": 0, "coming": 0, "on_request": 2}
    assert rows["generate"]["refused"] == {"thumbnails": 1}
    assert rows["generate"]["total"] == 2, "in no part of what is left, done or wanted"
    assert rows["identify"]["refused"] == {}


def test_a_backup_due_tomorrow_is_later_with_nothing_to_calculate(client: TestClient) -> None:
    sign_in(client, "admin")
    due = int(time.time()) + 50_000
    job = _seed(client, 1, "backup_run", scheduled=True)
    _write(client, "UPDATE jobs SET state = 'queued', run_after = ? WHERE id = ?", (due, job))
    rows = _records(client)
    assert (rows["backup"]["state"], rows["backup"]["ends"]) == ("later", None)
    assert (rows["backup"]["later"]["at"], rows["backup"]["later"]["why"]) == (due, "schedule")


def test_a_run_that_left_some_of_its_files_is_not_done(client: TestClient) -> None:
    sign_in(client, "admin")
    job = _seed(client, 1, "dedup_scan")
    _write(
        client,
        "UPDATE jobs SET state = 'done', ending = 'partly', note = 'Some stayed.',"
        " started_at = 1, updated_at = 5 WHERE id = ?",
        (job,),
    )
    rows = _records(client)
    assert rows["duplicates"]["last"] == {
        "ended_at": 5,
        "seconds": 4,
        "outcome": "partly",
        "said": "Some stayed.",
    }


def test_work_held_for_quiet_hours_says_when_they_begin(client: TestClient) -> None:
    """A backup put off to them said Waiting for quiet hours, with no hour."""
    sign_in(client, "admin")
    tasks = client.get("/api/tasks").json()
    job = _seed(client, 1, "backup_run")
    # Open now or not is the clock's: the range is moved to begin an hour from now.
    begins = time.strftime("%H:00", time.localtime(time.time() + 7200))
    ends = time.strftime("%H:00", time.localtime(time.time() + 10800))
    values = {"tasks.quiet_from": begins, "tasks.quiet_until": ends}
    assert tasks["quiet_hours"]["starts"] != "", "the range is on"
    assert client.put("/api/settings", json={"values": values}).is_success
    _write(client, "UPDATE jobs SET state = 'queued', timing = 'quiet' WHERE id = ?", (job,))
    held = _records(client)["backup"]["held"]
    assert (held["by"], held["opens"]) == ("quiet_hours", begins)


def test_nothing_starts_while_the_database_is_checked_and_every_row_says_so(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A merge pressed just after a start waits for the check of the file, as every task does."""
    from sift.kernel.jobs.queue_reads import Reads

    sign_in(client, "admin")
    job = _seed(client, 1, "dedup_scan")
    assert client.get("/api/jobs").json()["checking_database"] is False
    assert client.get("/api/jobs/glance").json()["checking_database"] is False

    monkeypatch.setattr(Reads, "database_being_checked", True)
    _write(client, "UPDATE jobs SET state = 'queued' WHERE id = ?", (job,))
    assert client.get("/api/jobs").json()["checking_database"] is True
    assert client.get("/api/jobs/glance").json()["checking_database"] is True
    assert _records(client)["duplicates"]["held"]["by"] == "database_check"
