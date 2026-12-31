# SPDX-License-Identifier: AGPL-3.0-or-later
"""Bringing files back from Skipped: one, a page, or every file removed from Sift, each written
into the record in words that say which it was."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.ids import new_id
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.slices.library_roots.tests.test_api import QUARANTINE, _decided, add_root, sign_in
from sift.testing.auth import hide_for_caller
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
    assert (
        "from Sift and added the file back. The next scan imports the file again, along with any copies."
        in written["detail"]
    )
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
    assert written["detail"].startswith(
        "You removed a.mp4 in media from Sift and added the file back."
    )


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


HELD, BESIDE = "Sandbar Runways", "Harbor Lane"


def _two_folders(client: TestClient, root: str) -> str:
    """Two folders of a library folder; the one a test puts in Hidden is answered."""
    held = new_id()
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?,"
                " (SELECT id FROM folders WHERE root_id = ? AND rel_path = ''), ?, ?)",
                (one, root, root, name, name),
            )
            for one, name in ((held, HELD), (new_id(), BESIDE))
        ],
    )
    return held


def _stored(client: TestClient, detail: str, payload: dict[str, object]) -> None:
    """A receipt as it was written before the folder was one of the things it names."""
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind) VALUES (?, 'skipped', 'Brought skipped files back into Sift',"
                " ?, ?, 0, 'decided', 'user')",
                (new_id(), detail, json.dumps(payload)),
            )
        ],
    )


@pytest.mark.parametrize("written", ["new", "stored"])
@pytest.mark.parametrize("several", [False, True], ids=["one file", "several"])
def test_app_history_says_no_skipped_file_of_a_folder_in_hidden(
    idle_client: TestClient, library: Path, written: str, several: bool
) -> None:
    client = idle_client
    sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    held = _two_folders(client, root)
    for folder in (HELD, BESIDE):
        paths = [f"{folder}/{one}.mp4" for one in (("a", "b") if several else ("a",))]
        if written == "new":
            for at, path in enumerate(paths):
                _skipped(client, root, path, "removed_from_sift", at)
            files = [{"root_id": root, "rel_path": path} for path in paths]
            assert client.post(BRING_BACK, json={"files": files}).status_code == 200
        elif several:
            _stored(client, "2 skipped files.", {"brought_back": 2, "files": paths, "unlisted": 0})
        else:
            _stored(
                client,
                f"Sift skipped {paths[0]} in media.",
                {"root_id": root, "rel_path": paths[0]},
            )

        # The second is asked with the first in Hidden, so the two are no one line to begin with.
        if folder == HELD:
            assert HELD in client.get("/api/ledger").text
            hide_for_caller(client, "folder", held)

    said = client.get("/api/ledger").text
    assert HELD not in said and BESIDE in said


def test_one_skipped_file_is_said_with_its_folder_linked(
    idle_client: TestClient, library: Path
) -> None:
    client = idle_client
    sign_in(client, "admin")
    root = str(add_root(client, library)["id"])
    held = _two_folders(client, root)
    path = f"{HELD}/a.mp4"
    _skipped(client, root, path, "removed_from_sift", 1)

    client.post(f"/api/library/roots/{root}/rejections/allow", json={"rel_path": path})

    (line,) = client.get("/api/ledger", params={"decisions": "true"}).json()["items"]
    assert "".join(one["text"] for one in line["pieces"]) == (
        f"You asked Sift to include a.mp4 from the folder {HELD} in the next scan"
    )
    assert [one["id"] for one in line["pieces"] if one["kind"] == "folder"] == [held]
    assert HELD not in line["receipt"]["detail"] + line["receipt"]["title"]
