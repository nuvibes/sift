# SPDX-License-Identifier: AGPL-3.0-or-later
"""Start and Stop over the wire, an admin's only, with the browser's half joined by its ids."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.wiring import HARDWARE, part_of_app, provide
from sift.main import create_app
from sift.slices.diagnosis import RECORDER, kept
from sift.slices.diagnosis.router import PROBE_BYTES, sifts_own_device
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration

PASSWORD = "A-Recording-Test-Passw0rd!"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    app: FastAPI = create_app()
    with TestClient(app) as running:
        yield running
    get_settings.cache_clear()


def sign_in(client: TestClient, role: str) -> None:
    path = client.app.state.database.path  # type: ignore[attr-defined]
    _user, token, csrf = establish_session(
        path, role=role, username=f"recording-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def test_a_guest_can_neither_start_nor_read_a_recording(client: TestClient) -> None:
    sign_in(client, "guest")
    assert client.post("/api/diagnosis/start").status_code == 403
    assert client.get("/api/diagnosis").status_code == 403
    assert client.get("/api/diagnosis/probe/download").status_code == 403
    assert RECORDER.running is None


def test_start_stop_joins_the_browsers_request_to_its_server_line(client: TestClient) -> None:
    sign_in(client, "admin")
    started = client.post("/api/diagnosis/start").json()
    assert "/diagnosis" in started["routes"]
    assert client.post("/api/diagnosis/start").status_code == 409
    asked = client.get("/api/diagnosis")
    cid = asked.headers["x-correlation-id"]
    assert asked.json()["running"]["id"] == started["id"]
    assert client.get("/api/diagnosis/probe").status_code == 204
    reading = client.get("/api/auth/me").headers["x-correlation-id"]
    assert len(client.get("/api/diagnosis/probe/download").content) == PROBE_BYTES
    seen = {
        "correlation_id": cid,
        "route": "/diagnosis",
        "started_ms": 1.0,
        "queued_ms": 0.0,
        "waiting_ms": 1900.0,
        "download_ms": 50.0,
        "total_ms": 1950.0,
    }
    stopped = client.post(
        f"/api/diagnosis/{started['id']}/stop", json={"browser": {"requests": [seen]}}
    )
    assert stopped.status_code == 200, stopped.text
    shown = stopped.json()
    joined = [one for one in shown["requests"] if one["correlation_id"] == cid]
    assert joined and joined[0]["server_ms"] is not None and joined[0]["browser_ms"] == 1950.0
    assert shown["findings"][0]["name"] == "network"
    assert RECORDER.running is None
    again = client.get(f"/api/diagnosis/{started['id']}").json()
    assert again["findings"] == shown["findings"]
    out = client.get(f"/api/diagnosis/{started['id']}/export")
    assert out.headers["content-disposition"].startswith("attachment")
    assert json.loads(out.content)["id"] == started["id"]
    assert client.get("/api/diagnosis").json()["kept"][0]["id"] == started["id"]
    # The statements a request ran carry its id, so they join to it with no clock involved.
    document = kept.load(Path(client.app.state.settings.data_dir), started["id"])  # type: ignore[attr-defined]
    assert document is not None and document["server"]["statements"].get(reading)
    assert client.post(f"/api/diagnosis/{started['id']}/stop", json={}).status_code == 404
    gone = "01HX0000000000000000000099"
    assert client.get(f"/api/diagnosis/{gone}").status_code == 404
    assert client.get(f"/api/diagnosis/{gone}/export").status_code == 404
    # Stopped from a browser that did not press Start: the server's half alone, said so.
    again_id = client.post("/api/diagnosis/start").json()["id"]
    alone = client.post(f"/api/diagnosis/{again_id}/stop", json={"browser": None}).json()
    assert any("didn't get data from this browser" in note for note in alone["notes"])


@pytest.mark.parametrize(
    ("caller", "line"),
    [
        (
            "127.0.0.1",
            "This device is the computer running Sift, with 24 CPU threads and 64 GB of memory.",
        ),
        (
            "192.168.1.20",
            "This device's browser reports at least 8 CPU threads and about 16 GB of memory.",
        ),
    ],
    ids=["on_sifts_own_device", "on_another_device"],
)
def test_sifts_own_device_is_described_by_its_hardware_report(
    client: TestClient, caller: str, line: str
) -> None:
    app: FastAPI = client.app  # type: ignore[assignment]
    found = part_of_app(app, HARDWARE)
    # What Windows can address of 64 GB is a little less: the line says what is installed.
    provide(
        app,
        HARDWARE,
        replace(
            found, cpu_count=24, installed_ram_bytes=64 * 1024**3, total_ram_bytes=62 * 1024**3
        ),
    )
    sign_in(client, "admin")
    started = client.post("/api/diagnosis/start").json()
    browser = {
        "long_tasks": [{"started_ms": 1.0, "duration_ms": 900.0}],
        "device": {"cores": 8, "memory_gb": 16},
    }
    there = TestClient(app, client=(caller, 50000), cookies=client.cookies, headers=client.headers)
    stopped = there.post(f"/api/diagnosis/{started['id']}/stop", json={"browser": browser})
    assert stopped.status_code == 200, stopped.text
    (said,) = stopped.json()["findings"]
    assert said["context"] == line
    # The kept copy says the same, read later from anywhere.
    kept_copy = client.get(f"/api/diagnosis/{started['id']}").json()
    assert kept_copy["findings"][0]["context"] == line
    assert kept_copy["device"] == stopped.json()["device"]


def test_a_device_whose_installed_memory_is_unknown_says_what_it_can_use() -> None:
    from sift.kernel.hardware import HardwareReport

    report = HardwareReport(
        cpu_count=4,
        total_ram_bytes=int(15.6 * 1024**3),
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )
    assert sifts_own_device(report).memory_gb == 16
    assert sifts_own_device(replace(report, total_ram_bytes=None)).memory_gb is None
