# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from sift.kernel import attention
from sift.kernel import log as log_module
from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.slices.auth.crypto import derive_csrf_token
from sift.testing.auth import establish_session
from sift.testing.logs import uncached_log

pytestmark = [pytest.mark.integration]

BEAT = "/api/jobs/in-use"


class _Clock:
    def __init__(self) -> None:
        self.at = 500.0

    def __call__(self) -> float:
        return self.at


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    now = _Clock()
    monkeypatch.setattr(attention, "USED", attention.Used(clock=now))
    return now


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def _sign_in(client: TestClient, role: str) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, csrf = establish_session(
        db_path, role=role, username=f"beat-{role}", password="Beat-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def test_signed_out_the_beat_is_refused_and_marks_nothing(
    client: TestClient, clock: _Clock
) -> None:
    assert client.post(BEAT).status_code in (401, 403)
    client.cookies.set(SESSION_COOKIE_NAME, "a-session-that-ended")
    client.headers[CSRF_HEADER_NAME] = derive_csrf_token("a-session-that-ended")
    assert client.post(BEAT).status_code == 401
    assert attention.USED.seconds_since() is None


def test_a_guests_beat_is_answered_empty_marks_the_moment_and_logs_nothing(
    client: TestClient, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sign_in(client, "guest")
    for module in (attention, sys.modules["sift.slices.media_jobs.router"]):
        uncached_log(monkeypatch, module)
    monkeypatch.setattr(log_module, "SLOW_LEVEL", "debug")
    with capture_logs() as logs:
        answer = client.post(BEAT)
    assert (answer.status_code, answer.content) == (204, b"")
    assert attention.USED.seconds_since() == 0.0
    said = [line for line in logs if line.get("event") != "http.request"]
    assert [line for line in said if line.get("log_level") != "debug"] == []


def test_a_beat_from_any_user_puts_activity_in_eco_mode_for_a_person_using_sift(
    client: TestClient, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = attention.Attention(lambda: None, since_used=attention.seconds_since_used)
    monkeypatch.setattr(attention, "ATTENTION", reader)
    _sign_in(client, "admin")
    assert reader.workers(8, step_back=True) == 8
    assert client.post(BEAT).status_code == 204
    assert reader.workers(8, step_back=True) == 2
    page = client.get("/api/jobs").json()
    assert (page["stepping_back"], page["step_back_for"]) == (True, "using")
