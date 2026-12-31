# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a count is one, the jobs routes name the task and hand over the way to what it was on."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs.worker_pool import job_name
from sift.slices.media_jobs.tests.test_api import (
    FOLDER_ID,
    ROOT_ID,
    _a_file_to_be_about,
    app,
    client,
    seed,
    sign_in,
)
from sift.testing.auth import hide_for_caller
from sift.testing.jobs import seed_job
from sift.testing.library import seed_root, write_rows

pytestmark = [pytest.mark.integration]

__all__ = ["app", "client"]

PILES = [
    ("cancel-all", "stopped", "blocked"),
    ("retry-canceled", "retried", "canceled"),
    ("clear-canceled", "cleared", "canceled"),
    ("retry-failed", "retried", "failed"),
    ("clear-failed", "cleared", "failed"),
]


def _one_about(client: TestClient, state: str, payload: dict[str, object]) -> None:
    """One task of this state about a file or a folder, over an otherwise empty queue."""
    client.post("/api/jobs/cancel-all")
    client.post("/api/jobs/clear-canceled")
    seed_job(
        client.app.state.database.path,  # type: ignore[attr-defined]
        "01HX0000000000000000000061",
        state=state,
        job_type="probe",
        payload=payload,
    )


@pytest.mark.parametrize(("press", "counted", "state"), PILES)
def test_a_press_that_took_one_task_names_it(
    client: TestClient, tmp_path: Path, press: str, counted: str, state: str
) -> None:
    asset_id = _a_file_to_be_about(client, tmp_path)
    sign_in(client, "admin")
    _one_about(client, state, {"asset_id": asset_id})

    assert client.post(f"/api/jobs/{press}").json() == {
        counted: 1,
        **({"runs": 1} if counted == "stopped" else {}),
        "task": {
            "name": job_name("probe"),
            "subject": "holiday.mp4",
            "subject_kind": "asset",
            "subject_id": asset_id,
        },
    }


def test_a_cancel_of_every_run_counts_them_as_the_page_does_and_names_the_one(
    client: TestClient, tmp_path: Path
) -> None:
    """One import with three tasks left, beside work Sift started by itself, which no list shows."""
    path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(path, ROOT_ID, folder_id=FOLDER_ID, path=tmp_path / "Films", name="Films")
    sign_in(client, "admin")
    client.post("/api/jobs/cancel-all")
    top = "01HX0000000000000000000071"
    seed_job(path, top, state="done", job_type="scan", payload={"root_id": ROOT_ID})
    for n in range(3):
        step = f"01HX000000000000000000008{n}"
        seed_job(path, step, state="paused", job_type="thumbnail", parent_id=top)
    seed_job(path, "01HX0000000000000000000091", state="running", job_type="scan_count")
    by = "UPDATE jobs SET requested_by = (SELECT id FROM users LIMIT 1) WHERE id = ?"
    write_rows(path, [(by, (top,))])

    page = client.get("/api/jobs", params={"fold": True}).json()
    took = client.post("/api/jobs/cancel-all").json()
    assert (took["stopped"], took["runs"], page["runs"]["unfinished"]) == (4, 1, 1)
    assert (took["task"]["name"], took["task"]["subject"]) == (job_name("scan"), "Films")


def test_a_press_on_one_task_never_names_a_file_in_hidden(
    client: TestClient, tmp_path: Path
) -> None:
    asset_id = _a_file_to_be_about(client, tmp_path)
    sign_in(client, "admin")
    hide_for_caller(client, "asset", asset_id)
    _one_about(client, "failed", {"asset_id": asset_id})

    assert client.get("/api/jobs").json()["failed_task"]["subject"] is None
    answer = client.post("/api/jobs/retry-failed")
    assert answer.json()["task"]["subject"] is None
    assert "holiday.mp4" not in answer.text


@pytest.mark.parametrize("asked", [{"fold": True}, {}, {"type": "probe"}, {"state": "queued"}])
def test_the_page_names_the_one_failed_run_wherever_it_is_listed(
    client: TestClient, tmp_path: Path, asked: dict[str, object]
) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(db_path, ROOT_ID, folder_id=FOLDER_ID, path=tmp_path / "Films", name="Films")
    sign_in(client, "admin")
    _one_about(client, "failed", {"root_id": ROOT_ID})

    page = client.get("/api/jobs", params=asked).json()
    assert page["tallies"]["failed"] == 1
    assert page["failed_task"]["subject_kind"] == "folder"
    assert page["failed_task"]["subject_id"] == FOLDER_ID


def test_a_pass_waiting_for_a_folder_names_it_and_hands_over_the_way_to_it(
    client: TestClient, tmp_path: Path
) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(db_path, ROOT_ID, folder_id=FOLDER_ID, path=tmp_path / "Films", name="Films")
    sign_in(client, "admin")
    client.post("/api/jobs/cancel-all")
    seed_job(
        db_path,
        "01HX0000000000000000000063",
        state="queued",
        job_type="scan",
        payload={"root_id": ROOT_ID},
        error="Waiting to reconnect to the library folder.",
    )
    # Beside a task that could run now: a run is counted from its oldest task that is due.
    seed(client, "01HX0000000000000000000064", state="blocked", job_type="thumbnail")
    write_rows(
        db_path,
        [
            ("UPDATE jobs SET created_at = unixepoch() WHERE id LIKE '%6_'", ()),
            ("UPDATE jobs SET run_after = unixepoch() + 900 WHERE id LIKE '%63'", ()),
        ],
    )

    later = client.get("/api/jobs").json()["families"]["scan"]["record"]["later"]
    assert later["said"] == "Waiting to connect to Films."
    assert later["folders"] == [{"id": FOLDER_ID, "name": "Films"}]


def test_two_failed_runs_are_counted_and_neither_is_named(client: TestClient) -> None:
    seed(client, "01HX0000000000000000000061")
    seed(client, "01HX0000000000000000000062")
    sign_in(client, "admin")

    page = client.get("/api/jobs", params={"fold": True}).json()
    assert (page["tallies"]["failed"], page["failed_task"]) == (2, None)
