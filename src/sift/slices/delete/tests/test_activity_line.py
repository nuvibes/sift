# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete carried out while the request waits leaves its run on Activity, as a task's does."""

from __future__ import annotations

import errno
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.slices.delete import refusals, service
from sift.slices.delete.tests import test_api as api
from sift.slices.delete.tests.test_api import (
    AN_ASSET,
    AN_ASSET_INSIDE,
    _seed_a_subtree,
    _share_with_current_guest,
    sign_in,
)
from sift.testing.auth import TEST_PIN, give_pin
from sift.testing.library import hide_for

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


def _listed(client: TestClient) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = client.get("/api/jobs", params={"type": "delete_files"}).json()[
        "jobs"
    ]
    return rows


def _linked(row: dict[str, Any]) -> list[tuple[str, str]]:
    """Which files a row's lines link to, and in which line."""
    return [
        (part, piece["id"])
        for part in ("title", "note", "reason")
        for piece in row["names"][part]
        if piece["kind"] == "asset"
    ]


def test_several_files_that_stayed_are_listed_under_the_row(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)
    (library / "clip.mp4").rename(library / "elsewhere.mp4")
    (library / "sets" / "inside.mp4").unlink()
    both = [AN_ASSET, AN_ASSET_INSIDE]

    client.post("/api/assets/delete", json={"asset_ids": both, "mode": "disk"})

    [listed] = _listed(client)
    assert listed["name"] == "Delete 2 files from disk"
    assert listed["reason"].startswith("Nothing was deleted. 2 have moved or are gone.")
    [which] = listed["names"]["which"]
    assert (which["kind"], which["words"]) == ("failed", "2 files")
    assert [(one["id"], one["name"]) for one in which["entries"]] == [
        (AN_ASSET, "clip.mp4"),
        (AN_ASSET_INSIDE, "inside.mp4"),
    ]


def test_a_file_put_in_hidden_leaves_the_name_and_the_counts(
    client: TestClient, library: Path
) -> None:
    """One that stayed and went into Hidden since is no number of the row while Hidden is locked."""
    user_id = sign_in(client, "admin")
    _seed_a_subtree(client, library)
    (library / "sets" / "inside.mp4").unlink()
    both = [AN_ASSET, AN_ASSET_INSIDE]
    client.post("/api/assets/delete", json={"asset_ids": both, "mode": "disk"})
    assert _listed(client)[0]["reason"].startswith(
        "Deleted clip.mp4 from disk. inside.mp4 has moved or is gone."
    )

    hide_for(client.app.state.database.path, "asset", AN_ASSET_INSIDE, user_id)  # type: ignore[attr-defined]

    [listed] = _listed(client)
    assert (listed["name"], listed["note"]) == (
        "Delete 1 file from disk",
        "Deleted clip.mp4 from disk.",
    )
    assert listed["reason"] == "Deleted clip.mp4 from disk."
    [folded] = client.get("/api/jobs", params={"fold": True, "type": "delete_files"}).json()["jobs"]
    assert folded["steps"]["failure"]["reason"] == "Deleted clip.mp4 from disk."
    assert "inside" not in str(listed) and "2" not in listed["name"]


@pytest.mark.parametrize("bulk", [True, False], ids=["a selection", "one file"])
def test_a_file_deleted_out_of_hidden_leaves_a_row_that_only_counts_it(
    client: TestClient, library: Path, bulk: bool
) -> None:
    user_id = sign_in(client, "admin")
    hide_for(client.app.state.database.path, "asset", AN_ASSET, user_id)  # type: ignore[attr-defined]
    give_pin(client.app.state.database.path, user_id)  # type: ignore[attr-defined]
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300

    if bulk:
        client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "disk"})
    else:
        client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    [listed] = _listed(client)
    assert (listed["name"], listed["note"]) == (
        "Delete 1 file from disk",
        "Deleted 1 file from disk.",
    )
    assert AN_ASSET not in _rows(client)[0]["payload"]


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
    [listed] = _listed(client)
    assert (listed["name"], listed["state"], listed["note"]) == (
        "Delete clip.mp4 from disk",
        "done",
        "Deleted clip.mp4 from disk.",
    )
    assert _linked(listed) == []


def test_a_file_that_could_not_go_ends_the_run_failed_with_its_count(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    (library / "clip.mp4").rename(library / "elsewhere.mp4")

    client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "disk"})

    [row] = _rows(client)
    assert row["state"] == "failed"
    assert row["error"] == (
        "Nothing was deleted. 1 file has moved or is gone. If a file was moved, the next scan finds it."
    )
    assert row["note"] == row["error"]
    [listed] = _listed(client)
    assert listed["reason"] == (
        "Nothing was deleted. clip.mp4 has moved or is gone. If a file was moved, the next scan finds it."
    )
    # Still in Sift, so its name is a way to it, on the title and on the reason.
    assert _linked(listed) == [(part, AN_ASSET) for part in ("title", "note", "reason")]
    assert listed["names"]["which"] == []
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


def _stored_again(client: TestClient, library: Path) -> None:
    """The one file a second time, beside itself."""
    (library / "again.mp4").write_bytes((library / "clip.mp4").read_bytes())
    path = client.app.state.database.path  # type: ignore[attr-defined]
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " size_bytes, first_seen_at, last_seen_at)"
            " SELECT '01HX0000000000000000000AGN', asset_id, root_id, folder_id, 'again.mp4',"
            " 'again.mp4', size_bytes, first_seen_at + 1, last_seen_at"
            " FROM asset_locations WHERE asset_id = ?",
            (AN_ASSET,),
        )
    connection.close()


@pytest.mark.parametrize("bulk", [True, False], ids=["a selection", "one file"])
def test_a_file_stored_twice_is_asked_about_and_said_with_both_copies(
    client: TestClient, library: Path, bulk: bool
) -> None:
    sign_in(client, "admin")
    _stored_again(client, library)
    ids = {"asset_ids": [AN_ASSET]}
    assert client.post("/api/assets/delete/check", json=ids).json()["extra_copies"] == 1

    if bulk:
        done = client.post("/api/assets/delete", json={**ids, "mode": "disk"}).json()
        assert (done["changed"], done["extra_copies"]) == (1, 1)
    else:
        client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert not (library / "clip.mp4").exists() and not (library / "again.mp4").exists()
    [listed] = _listed(client)
    assert listed["note"] == "Deleted both copies of clip.mp4 from disk."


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

    assert (refused.status_code, refused.json()["detail"]) == (409, refusals.IN_USE)
    [row] = _rows(client)
    assert (row["state"], row["error"]) == (
        "failed",
        "Nothing was deleted. 1 file is open in another program and stayed.",
    )
    [listed] = _listed(client)
    assert listed["reason"] == (
        "Nothing was deleted. clip.mp4 is open in another program and stayed."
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
