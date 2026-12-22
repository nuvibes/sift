# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete carried out while the request waits leaves its run on Activity, as a task's does."""

from __future__ import annotations

import errno
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.slices.delete import service
from sift.slices.delete.tests import test_api as api
from sift.slices.delete.tests.test_api import AN_ASSET, _share_with_current_guest, sign_in

# The route tests' own app, client and library folder.
app, client, library = api.app, api.client, api.library

pytestmark = [pytest.mark.integration]


def _rows(client: TestClient) -> list[dict[str, Any]]:
    """Every delete run the queue holds, read from the database file as a reader would."""
    path = client.app.state.database.path  # type: ignore[attr-defined]
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        found = connection.execute(
            "SELECT id, state, note, error, units, requested_by, max_attempts, started_at,"
            " updated_at, json_extract(payload, '$.title') AS title, payload"
            " FROM jobs WHERE type = 'delete_files'"
        ).fetchall()
    return [dict(one) for one in found]


def test_a_small_delete_from_disk_leaves_one_done_row_on_activity(
    client: TestClient, library: Path
) -> None:
    admin = sign_in(client, "admin")

    assert (
        client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "disk"}).json()[
            "changed"
        ]
        == 1
    )

    [row] = _rows(client)
    assert (row["state"], row["title"], row["note"]) == (
        "done",
        "Delete 1 file from disk",
        "Deleted 1 file from disk.",
    )
    assert (row["units"], row["requested_by"], row["error"]) == (1, admin, None)
    assert row["started_at"] <= row["updated_at"]
    assert "clip" not in row["payload"]
    listed = client.get("/api/jobs", params={"type": "delete_files"}).json()["jobs"]
    assert [(one["name"], one["state"], one["note"]) for one in listed] == [
        ("Delete 1 file from disk", "done", "Deleted 1 file from disk.")
    ]


def test_a_file_that_could_not_go_ends_the_run_failed_with_its_count(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    (library / "clip.mp4").rename(library / "elsewhere.mp4")

    client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "disk"})

    [row] = _rows(client)
    assert row["state"] == "failed"
    assert row["error"] == (
        "1 file failed. 1 has moved or is gone. If a file was moved, the next scan finds it."
    )
    assert row["note"].startswith("Nothing was deleted.")
    [listed] = client.get("/api/jobs", params={"type": "delete_files"}).json()["jobs"]
    assert listed["reason"] == row["error"]
    assert client.post(f"/api/jobs/{row['id']}/retry").status_code == 404


def test_removing_from_sift_only_is_a_row_in_its_own_words(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "sift"})

    [row] = _rows(client)
    assert (row["title"], row["note"]) == (
        "Remove 1 file from Sift",
        "Removed 1 file from Sift. It stays on disk.",
    )


def test_the_one_file_delete_leaves_its_row_too(client: TestClient, library: Path) -> None:
    sign_in(client, "admin")

    assert client.delete(f"/api/assets/{AN_ASSET}?mode=disk").status_code == 204

    [row] = _rows(client)
    assert (row["state"], row["title"]) == ("done", "Delete 1 file from disk")


def test_one_file_another_program_holds_is_refused_in_words_and_its_run_failed(
    client: TestClient, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")

    def held(target: Path) -> None:
        error = PermissionError(errno.EACCES, "The process cannot access the file")
        error.winerror = 32  # type: ignore[attr-defined,unused-ignore]
        raise error

    monkeypatch.setattr(service, "_unlink", held)

    refused = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert (refused.status_code, refused.json()["detail"]) == (409, service.IN_USE)
    [row] = _rows(client)
    assert (row["state"], row["error"]) == (
        "failed",
        "1 file failed. 1 is open in another program and stayed.",
    )
    assert (library / "clip.mp4").exists()


def test_a_guest_leaves_no_row_and_cannot_read_activity(client: TestClient, library: Path) -> None:
    """Refused before anything is touched, so nothing ran; and Activity is an admin's."""
    sign_in(client, "guest")
    _share_with_current_guest(client)

    assert client.delete(f"/api/assets/{AN_ASSET}?mode=disk").status_code == 403
    assert client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET]}).status_code == 403
    assert client.delete("/api/assets/01HX0000000000000000000404").status_code == 404

    assert _rows(client) == []
    assert client.get("/api/jobs").status_code == 403
