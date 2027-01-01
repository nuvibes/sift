# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.main import create_app
from sift.slices.update_notify.service import Release
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration

PASSWORD = "An-Update-Test-Passw0rd!"
NEWER = "99.0.0"
NOTES = "Faster thumbnails.\n\nFixes a crash when a folder disappears mid-scan."


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str) -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"update-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def publish(client: TestClient, release: Release | None) -> None:

    async def feed() -> Release | None:
        return release

    client.app.state.update_notify._fetch = feed  # type: ignore[attr-defined]
    client.app.state.update_notify._last_checked = 0  # type: ignore[attr-defined]
    client.app.state.update_notify._known = release  # type: ignore[attr-defined]


def test_the_check_surfaces_the_release_notes_and_its_page(client: TestClient) -> None:
    sign_in(client, "admin")
    page = "https://releases.example/sift/tag/v99.0.0"
    publish(client, Release(version=NEWER, notes=NOTES, page=page))

    body = client.get("/api/update/check").json()

    assert body["update_available"] is True
    assert body["latest_version"] == NEWER
    assert body["notes"] == NOTES
    assert body["release_page"] == page
    assert "command" not in body


def test_with_no_network_the_check_answers_and_nothing_is_blocked(client: TestClient) -> None:
    sign_in(client, "admin")
    publish(client, None)

    response = client.get("/api/update/check")

    assert response.status_code == 200
    body = response.json()
    assert body["update_available"] is False
    assert body["latest_version"] is None
    assert body["notes"] == ""

    assert client.get("/health").status_code == 200
    assert client.get("/api/settings").status_code == 200


def test_repeated_checks_do_not_repeat_the_request(client: TestClient) -> None:
    sign_in(client, "admin")
    calls = []

    async def feed() -> Release | None:
        calls.append(1)
        return None

    client.app.state.update_notify._fetch = feed  # type: ignore[attr-defined]
    client.app.state.update_notify._last_checked = 0  # type: ignore[attr-defined]

    for _ in range(10):
        assert client.get("/api/update/check").status_code == 200

    assert calls == []


def test_a_guest_may_not_check(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/update/check").status_code == 403


def test_a_stranger_may_not_check(client: TestClient) -> None:
    assert client.get("/api/update/check").status_code == 401


def test_dismissing_hides_the_notice_for_that_version_only(client: TestClient) -> None:
    sign_in(client, "admin")
    publish(client, Release(version=NEWER, notes=NOTES))

    assert client.post("/api/update/dismiss", json={"version": NEWER}).status_code == 204

    body = client.get("/api/update/check").json()
    assert body["dismissed"] is True
    assert body["update_available"] is True
    assert body["latest_version"] == NEWER

    publish(client, Release(version="99.1.0", notes=NOTES))
    assert client.get("/api/update/check").json()["dismissed"] is False


def test_a_guest_may_not_dismiss(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.post("/api/update/dismiss", json={"version": NEWER}).status_code == 403


def test_dismissing_needs_a_version(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.post("/api/update/dismiss", json={"version": ""}).status_code == 422
    assert client.post("/api/update/dismiss", json={}).status_code == 422


def test_the_running_version_is_readable_by_any_account(client: TestClient) -> None:
    sign_in(client, "guest")

    answer = client.get("/api/update/version")

    assert answer.status_code == 200
    assert isinstance(answer.json()["version"], str)


def test_a_stranger_is_not_told_which_version_is_running(client: TestClient) -> None:
    assert client.get("/api/update/version").status_code == 401


def test_there_is_no_route_that_applies_an_update(client: TestClient) -> None:
    paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
    update_paths = {path for path in paths if path.startswith("/api/update")}

    assert update_paths == {"/api/update/check", "/api/update/dismiss", "/api/update/version"}

    for forbidden in ("upgrade", "self-update", "selfupdate", "reboot"):
        assert not any(forbidden in path for path in paths), forbidden

    restarts = {path for path in paths if "restart" in path}
    assert restarts == {"/api/performance/restart"}, restarts

    verbs = paths["/api/performance/restart"]
    assert set(verbs) == {"post"}, verbs
    parameters = verbs["post"].get("parameters") or []
    assert [(p["name"], p["in"]) for p in parameters] == [("device", "query")], parameters
    label = parameters[0]["schema"]["anyOf"]
    assert {"type": "string", "maxLength": 256} in label, "the name is a bounded label"
    assert {kind.get("type") for kind in label} <= {"string", "null"}, label
    assert not verbs["post"].get("requestBody"), "the restart takes a body"
