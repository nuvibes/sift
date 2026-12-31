# SPDX-License-Identifier: AGPL-3.0-or-later
"""The watermark endpoints, called over HTTP against a real application.

Everything that reports on this feature or spends the machine's time and network on it takes an
admin, and that is checked as a raw request rather than through a screen: the failure worth catching
is a route that never asked.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs.worker_pool import registered_alone
from sift.main import create_app
from sift.slices.watermarks import settings as watermark_settings
from sift.slices.watermarks.jobs import WATERMARK_FETCH_MODELS
from sift.slices.watermarks.service import WatermarkService
from sift.testing.auth import establish_session
from sift.testing.jobs import pressed_by
from sift.testing.library import seed_asset, seed_root
from sift.testing.settings import set_app_setting

pytestmark = pytest.mark.integration

PASSWORD = "A-Watermarks-Test-Passw0rd!"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    app: FastAPI = create_app()
    with TestClient(app) as running:
        yield running
    get_settings.cache_clear()


@pytest.fixture
def fetch_held_open(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fetch that downloads nothing and stays open until the test ends."""
    release = threading.Event()

    async def held(self: WatermarkService, **_: object) -> list[str]:
        await asyncio.to_thread(release.wait)
        return []

    monkeypatch.setattr(WatermarkService, "install_models", held)
    yield
    # Before the app stops, which waits for the job.
    release.set()


def _db(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def _sign_in(client: TestClient, role: str) -> None:
    _, token, csrf = establish_session(
        _db(client), role=role, username=f"marks-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def _queued(client: TestClient) -> list[tuple[str, str]]:
    """Every job waiting, read out of the queue itself rather than through a stand-in."""
    path = _db(client)

    async def run() -> list[tuple[str, str]]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all("SELECT type, payload FROM jobs ORDER BY id")
            return [(str(row["type"]), str(row["payload"])) for row in rows]
        finally:
            await database.close()

    return asyncio.run(run())


def test_a_guest_is_refused_every_endpoint(client: TestClient) -> None:
    """There is no file a caller chooses in any of these, so refusing outright leaks nothing."""
    _sign_in(client, "guest")
    assert client.get("/api/watermarks/status").status_code == 403
    assert client.post("/api/watermarks/models/fetch").status_code == 403
    assert client.delete("/api/watermarks/reads").status_code == 403


def test_an_admin_is_answered_by_every_endpoint_in_the_order_a_fresh_install_meets_them(
    client: TestClient, fetch_held_open: None
) -> None:
    """One application for the whole walk, because each one costs seconds to boot.

    Off: the status says so with no problem to report, a fetch is refused and queues nothing
    (downloading models for a feature nobody switched on is the network call the switch exists to
    prevent) and forgetting what was read still answers, because clearing what an earlier decision
    left behind is what somebody does after switching it off. On without models: the status says
    to fetch them rather than that something is broken, and a fetch hands back the job doing it.
    """
    _sign_in(client, "admin")

    body = client.get("/api/watermarks/status").json()
    assert (body["enabled"], body["ready"], body["problem"]) == (False, False, None)
    assert (body["read_files"], body["marks_found"], body["running_jobs"]) == (0, 0, 0)
    assert body["installed"] == []

    refused = client.post("/api/watermarks/models/fetch")
    assert refused.status_code == 409
    assert "Watermark recognition is off. Turn it on in Settings > Watermarks." in refused.text
    assert not any(kind == WATERMARK_FETCH_MODELS for kind, _ in _queued(client))

    forgot = client.delete("/api/watermarks/reads")
    assert forgot.status_code == 200
    assert forgot.json() == {"removed": 0}

    set_app_setting(_db(client), watermark_settings.ENABLED_KEY, "true")
    body = client.get("/api/watermarks/status").json()
    assert body["enabled"] is True and body["ready"] is False
    assert "You need to download the watermark models first." in body["problem"]

    fetching = client.post("/api/watermarks/models/fetch?again=true")
    assert fetching.status_code == 200
    fetches = [payload for kind, payload in _queued(client) if kind == WATERMARK_FETCH_MODELS]
    assert [json.loads(payload) for payload in fetches] == [{"again": True}]
    assert fetching.json()["job_id"]
    # A second press joins it: two downloads would append to one partial file.
    joined = client.post("/api/watermarks/models/fetch")
    assert joined.json()["job_id"] == fetching.json()["job_id"]
    assert sum(kind == WATERMARK_FETCH_MODELS for kind, _ in _queued(client)) == 1
    assert [who is not None for who in pressed_by(_db(client), WATERMARK_FETCH_MODELS)] == [True]
    assert WATERMARK_FETCH_MODELS in registered_alone()


def test_the_status_counts_the_files_not_read_yet_once_it_can_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root, folder = "01HX00000000000000000000R1", "01HX00000000000000000000F1"
    seed_root(_db(client), root, folder_id=folder, path=tmp_path / "library")
    seed_asset(
        _db(client),
        "01HX00000000000000000000A1",
        root_id=root,
        folder_id=folder,
        root_path=tmp_path / "library",
        cache_dir=tmp_path / "cache",
    )
    _sign_in(client, "admin")
    assert client.get("/api/watermarks/status").json()["unread_files"] == 0

    async def can_read(self: WatermarkService) -> tuple[bool, str | None]:
        return True, None

    monkeypatch.setattr(WatermarkService, "ready", can_read)

    assert client.get("/api/watermarks/status").json()["unread_files"] == 1


async def test_files_being_read_count_identifys_tasks_for_arriving_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    from sift.kernel.jobs.families import Family

    router = importlib.import_module("sift.slices.watermarks.router")

    families = {
        "identify_file": Family.IDENTIFY,
        "watermark_read": Family.IDENTIFY,
        "thumbnail": Family.GENERATE,
    }
    monkeypatch.setattr(router, "family_of", families.__getitem__)

    class _Queue:
        async def unfinished_by_type(self) -> dict[str, int]:
            return {"identify_file": 3, "watermark_read": 2, "thumbnail": 7}

    assert await router._reading(_Queue()) == 5


def test_the_running_service_asks_the_folders_as_the_pass_does(client: TestClient) -> None:
    """Settings' figure leaves out a file only in a folder refusing this read, as the pass does,
    so the app hands the service the import policy's answer rather than the default of none."""
    from sift.kernel import wiring
    from sift.slices.watermarks import SERVICE
    from sift.slices.watermarks import service as marks

    running = wiring.part_of_app(client.app, SERVICE)  # type: ignore[arg-type]

    assert running._within is not marks._every_folder_wants_it
