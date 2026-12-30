# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task's card on Tasks and its row on Activity are one record, whatever the task is doing."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.slices.media_jobs.tests.test_what_waits_for_a_run import FILES, _library, _row, _write
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]


def _records(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """Each task's record as Tasks has it, and each row's as Activity has it."""
    cards = {one["id"]: one["record"] for one in client.get("/api/tasks").json()["tasks"]}
    page = client.get("/api/jobs").json()
    rows = {key: one["record"] for key, one in page["families"].items()}
    return cards, rows | {one["task"]: one["record"] for one in page["housekeeping"]}


def _seed(client: TestClient, n: int, job_type: str, **more: Any) -> str:
    """A task of this type, blocked, which no worker of the app takes."""
    job_id = f"01HY00000000000000000000B{n}"
    path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_job(path, job_id, state="blocked", job_type=job_type, payload=more)
    return job_id


def test_a_card_and_its_row_are_one_record(client: TestClient) -> None:
    sign_in(client, "admin")
    _library(client)
    _seed(client, 1, "thumbnail", asset_id=FILES[0])
    _seed(client, 2, "dedup_scan")
    _row(client, "generate")
    cards, rows = _records(client)
    for task, row in (
        ("scan", "scan"),
        ("smart-search", "semantic"),
        ("duplicates", "duplicates"),
        ("suggestions", "suggestions"),
        ("backup", "backup"),
    ):
        assert cards[task] == rows[row], task
    # Generate runs the pictures and the fingerprints together: the card is both rows'.
    generate = cards["generate"]
    assert generate["state"] == rows["generate"]["state"] == "due"
    assert generate["left"] == {"queued": 1, "coming": 0, "on_request": 3}
    assert rows["generate"]["left"] == {"queued": 1, "coming": 0, "on_request": 2}
    assert rows["generate"]["total"] == 3
    assert cards["duplicates"]["state"] == "due" and cards["duplicates"]["waiting"] == 1
    # A part of a pass says its own: recognition is not turned on.
    assert cards["faces"]["state"] == "off"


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
    cards, rows = _records(client)
    assert rows["generate"]["left"] == {"queued": 0, "coming": 0, "on_request": 2}
    assert rows["generate"]["refused"] == {"thumbnails": 1}
    assert rows["generate"]["total"] == 2, "in no part of what is left, done or wanted"
    assert cards["generate"]["refused"] == {"thumbnails": 1}
    assert rows["identify"]["refused"] == {}


def test_a_backup_due_tomorrow_is_later_with_nothing_to_calculate(client: TestClient) -> None:
    sign_in(client, "admin")
    due = int(time.time()) + 50_000
    job = _seed(client, 1, "backup_run", scheduled=True)
    _write(client, "UPDATE jobs SET state = 'queued', run_after = ? WHERE id = ?", (due, job))
    cards, rows = _records(client)
    assert cards["backup"] == rows["backup"]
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
    cards, rows = _records(client)
    assert rows["duplicates"]["last"] == {
        "ended_at": 5,
        "seconds": 4,
        "outcome": "partly",
        "said": "Some stayed.",
    }
    assert cards["duplicates"]["last"] == rows["duplicates"]["last"]
