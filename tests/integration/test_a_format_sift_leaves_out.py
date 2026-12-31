# SPDX-License-Identifier: AGPL-3.0-or-later
"""The running application meets a format it keeps its tools from: a scan leaves the file where it
is and says why, an upload goes to quarantine, and neither becomes a file in Sift."""

from __future__ import annotations

import os
import shutil
import subprocess as std
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import ingress
from sift.kernel.config import get_settings, vendored_tool
from sift.kernel.http import CSRF_HEADER_NAME
from sift.main import create_app
from sift.slices.auth.sessions import CSRF_ANSWER_HEADER
from sift.slices.library_roots import taking_in
from sift.testing.denied_formats import SAMPLES, make_sample

pytestmark = pytest.mark.integration

ORDINARY = "ordinary.mp4"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    try:
        with TestClient(create_app(), base_url="https://testserver") as client:
            made = client.post(
                "/api/auth/setup", json={"username": "kate", "password": "A-made-up-Passphrase-9"}
            )
            assert made.is_success, made.text
            client.headers[CSRF_HEADER_NAME] = made.headers[CSRF_ANSWER_HEADER]
            yield client
    finally:
        get_settings.cache_clear()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """The three samples and one ordinary video, the only one Sift takes."""
    folder = tmp_path / "library"
    folder.mkdir()
    for one in SAMPLES:
        make_sample(one, folder)
    source = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2"]
    argv = [vendored_tool("ffmpeg"), "-v", "error", *source, "-pix_fmt", "yuv420p"]
    std.run([*argv, str(folder / ORDINARY)], check=True, timeout=60)
    return folder


def _until(what: Callable[[], Any], *, within: float = 60) -> Any:
    ends = time.monotonic() + within
    while time.monotonic() < ends:
        if found := what():
            return found
        time.sleep(0.1)
    raise AssertionError(f"not within {within} seconds")


def _jobs(client: TestClient, **asked: str) -> list[dict[str, Any]]:
    answer = client.get("/api/jobs", params={"limit": "100", **asked})
    assert answer.is_success, answer.text
    return list(answer.json()["jobs"])


def _ended(client: TestClient, job_id: str) -> dict[str, Any]:
    """The job once it has ended, with everything it queued."""

    def over() -> dict[str, Any] | None:
        busy = _jobs(client, state="queued") + _jobs(client, state="running")
        waited = [one for one in busy if one["type"] in ("scan", "import", "probe", "thumbnail")]
        named = [one for one in _jobs(client) if one["id"] == job_id]
        return named[0] if named and not waited else None

    found = _until(over)
    assert isinstance(found, dict)
    return found


def _scan(client: TestClient, root_id: str) -> dict[str, Any]:
    asked = client.post(f"/api/library/roots/{root_id}/rescan")
    assert asked.is_success, asked.text
    return _ended(client, asked.json()["job_id"])


def _files(client: TestClient) -> list[dict[str, Any]]:
    answer = client.get("/api/assets")
    assert answer.is_success, answer.text
    ids = [str(one["id"]) for one in answer.json()["items"]]
    return [client.get(f"/api/assets/{one}").json() for one in ids]


def _names(client: TestClient) -> list[str]:
    return sorted(str(one["filename"]) for one in _files(client))


def _skipped(client: TestClient) -> dict[str, dict[str, Any]]:
    piles = client.get("/api/library/quarantine").json()["left_alone"]
    return {str(one["rel_path"]): one for pile in piles for one in pile["rejections"]}


def _added(client: TestClient, folder: Path) -> str:
    asked = client.post("/api/library/roots", json={"abs_path": str(folder), "scan": False})
    assert asked.is_success, asked.text
    return str(asked.json()["id"])


def test_a_scan_leaves_the_file_where_it_is_and_says_the_format(
    client: TestClient, folder: Path
) -> None:
    root_id = _added(client, folder)
    before = {one.name: one.stat().st_mtime_ns for one in folder.iterdir()}
    assert _scan(client, root_id)["state"] == "done"

    assert _names(client) == [ORDINARY]
    skipped = _skipped(client)
    assert {name: (one["reason"], one["detected"]) for name, one in skipped.items()} == {
        name: ("format_not_processed", said) for name, said in SAMPLES.values()
    }
    assert _jobs(client, state="failed") == []
    assert len(_jobs(client, type="probe")) == 1
    assert {one.name: one.stat().st_mtime_ns for one in folder.iterdir()} == before
    (taken,) = _files(client)
    assert (taken["width"], taken["height"]) == (160, 120)
    for picture in ("thumb", "preview"):
        assert _until(lambda at=picture: client.get(f"/api/assets/{taken['id']}/{at}").is_success)


def test_a_file_left_out_is_read_again_only_when_it_changes_or_is_asked_for(
    client: TestClient, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[str] = []

    async def counted(result: Any, **how: Any) -> None:
        looked.append(result.path.name)
        await ingress.verify_format(result, **how)

    monkeypatch.setattr(taking_in, "verify_format", counted)
    root_id = _added(client, folder)
    _scan(client, root_id)
    assert sorted(looked) == sorted(one.name for one in folder.iterdir())
    looked.clear()
    _scan(client, root_id)
    assert looked == []

    one = SAMPLES["cfhd"][0]
    allow = f"/api/library/roots/{root_id}/rejections/allow"
    assert client.post(allow, json={"rel_path": one}).is_success
    assert one not in _skipped(client)
    _scan(client, root_id)
    assert looked == [one] and one in _skipped(client)

    shutil.copyfile(folder / ORDINARY, folder / one)
    _scan(client, root_id)
    assert one not in _skipped(client) and _names(client) == [ORDINARY]


def test_an_upload_goes_to_quarantine_and_adds_nothing(
    client: TestClient, folder: Path, tmp_path: Path
) -> None:
    root_id = _added(client, folder)
    _scan(client, root_id)
    held, names = sorted(folder.iterdir()), _names(client)
    (top,) = client.get("/api/library/folders", params={"root": root_id}).json()["folders"]
    sent = make_sample("cfhd", tmp_path)
    with sent.open("rb") as body:
        asked = client.post(
            "/api/capture/import/file",
            files={"file": (sent.name, body)},
            data={"dest_folder_id": top["id"]},
        )
    assert asked.status_code == 202, asked.text
    ended = _ended(client, asked.json()["job_id"])
    # Sift would not take the file; nothing broke, so the run is done and says why.
    assert (ended["state"], ended["error"]) == ("done", None)
    assert ended["note"] == (
        "Sift didn't import the file. This version of Sift doesn't support the CineForm format."
    )
    (moved,) = client.get("/api/library/quarantine").json()["moved"]
    assert (moved["original_name"], moved["reason"], moved["detected"], moved["origin"]) == (
        sent.name, "format_not_processed", "CineForm", "upload",
    )  # fmt: skip
    assert (sorted(folder.iterdir()), _names(client)) == (held, names)


def test_a_file_already_in_the_library_gives_up_once_and_stays(
    client: TestClient, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A library from before the format was left out holds such files."""

    async def as_before(*_args: Any, **_how: Any) -> None:
        return None

    root_id = _added(client, folder)
    with monkeypatch.context() as patched:
        patched.setattr(taking_in, "verify_format", as_before, raising=False)
        _scan(client, root_id)
    held = sorted(one.name for one in folder.iterdir())
    assert _names(client) == held
    # A pass over nothing new, then one for each file changed only in its date.
    for one in (None, *SAMPLES.values()):
        if one is not None:
            os.utime(folder / one[0], (1_700_000_000, 1_700_000_000))
        _scan(client, root_id)
    assert (_names(client), sorted(one.name for one in folder.iterdir())) == (held, held)
    assert _skipped(client) == {}
    failed = _jobs(client, type="probe", state="failed")
    assert sorted(str(one["error"]) for one in failed) == sorted(
        f"This version of Sift doesn't support the {said} format." for _, said in SAMPLES.values()
    )
