# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every page draws of the queue counts the whole of it: what works for the gear, what brings
files for a wall, and the kinds followed apart, with nothing put off to later in any."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.jobs import unlisted_job_types
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.slices.media_jobs.tests.test_api import sign_in
from sift.testing.jobs import seed_job
from sift.testing.library import write_rows

pytestmark = [pytest.mark.integration]

#: More than one page of the list holds.
_QUEUED = 60


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    app: FastAPI = create_app()
    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()


def test_the_figure_is_the_whole_queue_not_the_page(client: TestClient) -> None:
    database = client.app.state.database.path  # type: ignore[attr-defined]
    sign_in(client, "admin")
    already = client.get("/api/jobs/glance").json()["working"]
    for n in range(_QUEUED):
        seed_job(database, f"01HX00000000000000000{n:05}", state="queued", job_type="probe")
    seed_job(database, "01HX0000000000000000099001", state="running", job_type="probe")
    seed_job(database, "01HX0000000000000000099002", state="queued", job_type="download")
    seed_job(database, "01HX0000000000000000099003", state="queued", job_type="probe")
    write_rows(
        database,
        [("UPDATE jobs SET run_after = 4102444800 WHERE id = ?", ("01HX0000000000000000099003",))],
    )
    seed_job(database, "01HX0000000000000000099004", state="failed", job_type="probe")
    upkeep = sorted(unlisted_job_types())
    if upkeep:
        seed_job(database, "01HX0000000000000000099005", state="queued", job_type=upkeep[0])

    said = client.get("/api/jobs/glance").json()

    assert said["working"] - already == _QUEUED + 1
    assert said["arriving"] == _QUEUED + 2, "the download brings a file too"
    assert said["followed"]["download"] == {"queued": 1}
    listed = client.get("/api/jobs").json()["counts"]
    assert said["running"] == listed.get("running", 0), "the leaf counts what the list draws"


def test_running_work_nobody_pressed_draws_no_leaf(client: TestClient) -> None:
    """A scan Sift began by itself is on no list, so it is not counted as running: a pressed one
    is. Both are scans on their way."""
    database = client.app.state.database.path  # type: ignore[attr-defined]
    sign_in(client, "admin")
    seed_job(database, "01HX0000000000000000099101", state="running", job_type="scan")
    by_itself = client.get("/api/jobs/glance").json()
    seed_job(database, "01HX0000000000000000099102", state="running", job_type="scan")
    write_rows(
        database,
        [
            (
                "UPDATE jobs SET requested_by = (SELECT id FROM users LIMIT 1) WHERE id = ?",
                ("01HX0000000000000000099102",),
            )
        ],
    )
    pressed = client.get("/api/jobs/glance").json()

    assert (by_itself["running"], by_itself["scanning"]) == (0, 1)
    assert (pressed["running"], pressed["scanning"]) == (1, 2)
