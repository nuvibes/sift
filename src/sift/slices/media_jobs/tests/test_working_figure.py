# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Tasks page says how many tasks of the whole queue are working, whatever page is in hand:
queued for now or running, of every kind but downloads and the upkeep no list shows."""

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
    already = client.get("/api/jobs").json()["working"]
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

    page = client.get("/api/jobs", params={"limit": 50}).json()

    assert len(page["jobs"]) <= 50
    assert page["working"] - already == _QUEUED + 1
