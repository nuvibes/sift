# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bringing files back from Skipped: one, a page, or every file removed from Sift, each written
into the record in words that say which it was."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.slices.library_roots.tests.test_api import QUARANTINE, _decided, add_root, sign_in
from sift.testing.library import write_rows

BRING_BACK = "/api/library/rejections/bring-back"
_HIDE_ROOT = (
    "INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)"
    " VALUES (?, ?, 1, 0, 0)"
)


@pytest.fixture
def idle_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The application with no workers, so no scan forgets what a test wrote."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    with TestClient(create_app()) as client:
        yield client
    get_settings.cache_clear()


@pytest.fixture
def library(tmp_path: Path) -> Path:
    directory = tmp_path / "media"
    directory.mkdir()
    return directory


def _skipped(client: TestClient, root_id: str, rel_path: str, reason: str, at: int) -> None:
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "INSERT INTO scan_rejections "
                "(id, root_id, rel_path, size_bytes, mtime_ns, reason, detected, identity,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, 34, 0, ?, NULL, ?, 0, 0)",
                (
                    f"01HX00000000000000000000{at:02d}",
                    root_id,
                    rel_path,
                    reason,
                    f"id{at}" if reason == "removed_from_sift" else None,
                ),
            )
        ],
    )


def _listed(client: TestClient) -> list[dict[str, Any]]:
    return [one for one in client.get(QUARANTINE).json()["left_alone"] if one["rejections"]]


def test_a_removed_file_brought_back_is_recorded_as_brought_back(
    idle_client: TestClient, library: Path
) -> None:
    client = idle_client
    sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    _skipped(client, root, "clips/gone.mp4", "removed_from_sift", 1)
    (listed,) = _listed(client)
    assert (listed["rejections_total"], listed["removed_total"]) == (1, 1)

    client.post(f"/api/library/roots/{root}/rejections/allow", json={"rel_path": "clips/gone.mp4"})

    (written,) = _decided(client)
    assert written["title"] == "Brought gone.mp4 back into Sift"
    assert "was removed from Sift and has been brought back" in written["detail"]
    assert "refused by the check" not in written["detail"]
    assert _listed(client) == []


def test_a_page_of_skipped_files_is_brought_back_in_one_request(
    idle_client: TestClient, library: Path
) -> None:
    client = idle_client
    sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    for at, path in enumerate(("a.mp4", "b.mp4", "c.mp4")):
        _skipped(client, root, path, "removed_from_sift", at)

    answer = client.post(
        BRING_BACK,
        json={
            "files": [
                {"root_id": root, "rel_path": "a.mp4"},
                {"root_id": root, "rel_path": "b.mp4"},
                {"root_id": root, "rel_path": "never.mp4"},
            ]
        },
    )

    assert answer.json() == {"brought_back": 2}
    (listed,) = _listed(client)
    assert [one["rel_path"] for one in listed["rejections"]] == ["c.mp4"]
    (written,) = _decided(client)
    assert written["title"] == "Brought skipped files back into Sift"
    assert written["detail"].startswith("2 skipped files were brought back.")
    line = client.get("/api/ledger", params={"decisions": "true"}).json()["items"][0]
    assert "".join(one["text"] for one in line["pieces"]) == (
        "You asked Sift to include 2 skipped files in the next scan"
    )
    [group] = line["detail"]
    assert (group["words"], [one["name"] for one in group["entries"]]) == (
        "2 files",
        ["a.mp4", "b.mp4"],
    )


def test_every_removed_file_is_brought_back_and_a_refusal_stays(
    idle_client: TestClient, library: Path
) -> None:
    client = idle_client
    sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    _skipped(client, root, "a.mp4", "removed_from_sift", 1)
    _skipped(client, root, "broken.mp4", "not_decodable", 2)

    answer = client.post(BRING_BACK, json={"every_removed": True})

    assert answer.json() == {"brought_back": 1}
    (listed,) = _listed(client)
    assert [one["rel_path"] for one in listed["rejections"]] == ["broken.mp4"]
    assert listed["removed_total"] == 0
    (written,) = _decided(client)
    assert written["title"] == "Brought a.mp4 back into Sift"
    assert written["detail"].startswith("a.mp4 in media was removed from Sift")


@pytest.mark.parametrize("every", [True, False], ids=["every removed file", "a page"])
def test_a_receipt_lists_no_file_of_a_library_folder_in_hidden(
    idle_client: TestClient, library: Path, every: bool
) -> None:
    client = idle_client
    user_id = sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    _skipped(client, root, "a.mp4", "removed_from_sift", 1)
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [(_HIDE_ROOT, (root, user_id))],
    )

    one = {"files": [{"root_id": root, "rel_path": "a.mp4"}]}
    client.post(BRING_BACK, json={"every_removed": True} if every else one)

    (written,) = _decided(client)
    assert written["title"] == "Brought skipped files back into Sift"
    assert "a.mp4" not in client.get("/api/ledger", params={"decisions": "true"}).text


def test_nothing_to_bring_back_writes_nothing(idle_client: TestClient, library: Path) -> None:
    client = idle_client
    sign_in(client, "admin")
    add_root(client, library)

    assert client.post(BRING_BACK, json={"every_removed": True}).json() == {"brought_back": 0}
    assert _decided(client) == []
