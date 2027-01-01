# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib
import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.log import LOG_FILENAME
from sift.main import create_app
from sift.slices.logs import LINE_CAP
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration

PASSWORD = "A-Log-Test-Passw0rd!"


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def app(data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(data_dir))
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


def sign_in(client: TestClient, role: str) -> None:
    _user, token, csrf = establish_session(
        db_path(client), role=role, username=f"logs-{role}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def write_log(data_dir: Path, lines: list[str]) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / LOG_FILENAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_an_admin_reads_the_end_of_the_log_oldest_first(client: TestClient, data_dir: Path) -> None:
    sign_in(client, "admin")
    write_log(
        data_dir,
        [
            json.dumps({"timestamp": "2026-09-04T10:00:00Z", "level": "info", "event": "first"}),
            json.dumps({"timestamp": "2026-09-04T10:00:01Z", "level": "warning", "event": "then"}),
        ],
    )

    answer = client.get("/api/logs", params={"lines": 10})

    assert answer.status_code == 200
    found = answer.json()
    assert found["present"] is True
    planted = [one for one in found["lines"] if one["event"] in ("first", "then")]
    assert [one["event"] for one in planted] == ["first", "then"]
    assert [one["level"] for one in planted] == ["info", "warning"]
    assert found["size_bytes"] > 0


def test_a_fault_is_found_by_the_reference_its_answer_carried(
    client: TestClient, data_dir: Path
) -> None:
    sign_in(client, "admin")
    reference = "01MAVCFH6DKY83WD2J2A4WV2YS"
    fault = {
        "method": "GET",
        "route": "/api/library/folders",
        "correlation_id": reference,
        "event": "http.error",
        "level": "error",
        "exception": "Traceback (most recent call last):\n" + "  a frame\n" * 1000,
    }
    write_log(data_dir, [json.dumps(fault), json.dumps({"event": "after", "level": "info"})])

    found = client.get("/api/logs", params={"search": reference}).json()["lines"]

    assert len(found) == 1
    assert "http.error" in found[0]["raw"]


def test_a_guest_is_refused(client: TestClient, data_dir: Path) -> None:
    sign_in(client, "guest")
    write_log(data_dir, [json.dumps({"event": "something"})])

    assert client.get("/api/logs").status_code == 403


def test_signed_out_is_refused(client: TestClient, data_dir: Path) -> None:
    write_log(data_dir, [json.dumps({"event": "something"})])

    assert client.get("/api/logs").status_code == 401


def test_it_names_the_file_it_read_and_says_it_is_there(client: TestClient) -> None:
    sign_in(client, "admin")

    found = client.get("/api/logs").json()

    assert found["path"].endswith(LOG_FILENAME)
    assert found["present"] is True
    assert found["lines"], "a running application has written something about itself"


def test_a_line_that_is_not_one_of_sifts_keeps_its_text(client: TestClient, data_dir: Path) -> None:
    sign_in(client, "admin")
    planted = ["not json at all", json.dumps(["a list, not a record"])]
    write_log(data_dir, planted)

    lines = client.get("/api/logs").json()["lines"]

    kept = [one for one in lines if one["raw"] in planted]
    assert [one["raw"] for one in kept] == planted
    assert all(one["event"] is None for one in kept)


def test_an_error_with_a_long_traceback_is_found_at_its_level_and_still_reads(
    client: TestClient, data_dir: Path
) -> None:
    sign_in(client, "admin")
    failure = {
        "timestamp": "2026-09-04T10:00:02Z",
        "level": "error",
        "event": "http.error",
        "exception": "Traceback (most recent call last):\n"
        + "  a frame\n" * (LINE_CAP * 5)
        + "ValueError: what went wrong",
        "path": "/api/somewhere",
    }
    write_log(
        data_dir,
        [
            json.dumps({"timestamp": "2026-09-04T10:00:00Z", "level": "info", "event": "first"}),
            json.dumps(failure),
        ],
    )

    for asked in ({"level": "error"}, {"search": "somewhere"}, {}):
        found = [
            one
            for one in client.get("/api/logs", params=asked).json()["lines"]
            if one["event"] == "http.error"
        ]

        assert [one["level"] for one in found] == ["error"], asked
        (line,) = found
        assert len(line["raw"]) <= LINE_CAP
        shown = json.loads(line["raw"])
        assert shown["path"] == "/api/somewhere"
        assert shown["exception"].startswith("Traceback (most recent call last):")
        assert shown["exception"].endswith("ValueError: what went wrong")


def test_asking_for_more_lines_than_allowed_is_refused_rather_than_capped(
    client: TestClient, data_dir: Path
) -> None:
    sign_in(client, "admin")
    write_log(data_dir, [json.dumps({"event": "one"})])

    assert client.get("/api/logs", params={"lines": 10_000}).status_code == 422
    assert client.get("/api/logs", params={"lines": 0}).status_code == 422


def test_a_downloaded_archive_is_the_whole_log_redacted_whatever_the_setting(
    client: TestClient, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import log as log_module

    sign_in(client, "admin")
    monkeypatch.setattr(log_module, "_redact_personal", False)
    record = json.dumps(
        {
            "path": "C:\\Users\\someone\\Videos\\clip.mp4",
            "detail": "token=hunter22",
            "event": "file.opened",
            "level": "debug",
        }
    )
    write_log(data_dir, ["Traceback: /home/someone/a.mp4 cookie=hunter22"])
    rolled = "\n".join([record] * 600) + "\n"
    (data_dir / f"{LOG_FILENAME}.1").write_text(rolled, encoding="utf-8")

    answer = client.get("/api/logs/archive")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        names = archive.namelist()
        older = archive.read(f"library/{LOG_FILENAME}.1").decode()
        text = "".join(archive.read(name).decode() for name in names)
    assert f"library/{LOG_FILENAME}" in names
    assert older.count('"file.opened"') == 600
    assert "someone" not in text
    assert "hunter22" not in text
    assert "clip.mp4" in text


def test_the_archive_carries_the_desktop_apps_logs_where_that_app_runs(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    routes = importlib.import_module("sift.slices.logs.router")
    sign_in(client, "admin")
    app = tmp_path / "app"
    app.mkdir()
    (app / "shell.log").write_text("shell.started\n", encoding="utf-8")
    (app / "backend.log").write_text("exit code 0\n", encoding="utf-8")
    monkeypatch.setattr(routes, "app_logs", lambda _settings: app)

    answer = client.get("/api/logs/archive")

    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        names = archive.namelist()
    assert {"app/shell.log", "app/backend.log"} <= set(names)


def test_the_apps_logs_are_found_only_where_the_desktop_app_said_they_are(tmp_path: Path) -> None:
    from sift.kernel.config import Settings
    from sift.slices.logs.router import app_logs

    by_hand = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    said = by_hand.model_copy(update={"app_log_dir": tmp_path / "Roaming" / "any-name"})

    assert app_logs(by_hand) is None, "a backend run by hand has no app beside it"
    assert app_logs(said) is None, "a folder that is not there is not archived"
    (tmp_path / "Roaming" / "any-name").mkdir(parents=True)
    assert app_logs(said) == tmp_path / "Roaming" / "any-name"


def test_a_guest_cannot_download_the_log(client: TestClient) -> None:
    sign_in(client, "guest")

    assert client.get("/api/logs/archive").status_code == 403
