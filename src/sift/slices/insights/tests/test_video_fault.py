# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recap's video that can't be made, over the whole application, whose log is what is asked."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.config import Settings, get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.main import create_app
from sift.slices.insights import store
from sift.slices.insights.tests.test_recaps_extras import film, jpeg
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as running:
        yield running
    get_settings.cache_clear()


def test_a_video_that_cannot_be_made_leaves_an_error_line(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """The route answers 500 itself: its reference finds one line at Error, which says why."""
    app = client.app
    assert isinstance(app, FastAPI)
    database = app.state.database
    user_id, token, csrf = establish_session(
        Path(database.path), role="admin", username="films", password="A-Film-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    assert client.portal is not None
    month = client.portal.call(store.write_recap, database, user_id, "month:2026-09", "[]")
    app.dependency_overrides[wiring.settings] = lambda: Settings(ffmpeg_path="no-such-ffmpeg")

    with caplog.at_level(logging.INFO, logger="sift"):
        answer = client.post(
            f"/api/insights/recaps/{month.id}/video", files={"frames": ("film", film((jpeg(1), 1)))}
        )

    assert answer.status_code == 500, answer.text
    reference = answer.headers["x-correlation-id"]
    lines = [one.msg for one in caplog.records if isinstance(one.msg, dict)]
    (line,) = (one for one in lines if one.get("correlation_id") == reference)
    assert (line["level"], line["route"]) == ("error", "/insights/recaps/{recap_id}/video")
    assert "no-such-ffmpeg" in line["reason"]
    assert [one for one in lines if "no-such-ffmpeg" in str(one)] == [line], "said once"
