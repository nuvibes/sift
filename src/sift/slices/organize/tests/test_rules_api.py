# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rules for where a folder's finished files go, and a Move to another disk, driven against the
real application: an admin sets them and sees both folders' paths; a guest is turned away at the
door and learns no path."""

from __future__ import annotations

from collections.abc import Iterator
from functools import partial
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.main import create_app
from sift.slices.organize import moving
from sift.slices.organize import service as organize_service
from sift.testing.library import seed_folder, seed_root
from sift.wiring.downloads import _make_room as make_room

from .test_api import (
    ASSET_ID,
    OTHER_ROOT,
    OTHER_TOP,
    ROOT_ID,
    TOP_FOLDER,
    seed,
    sign_in,
)

pytestmark = [pytest.mark.integration]

#: A folder inside the library folder, for Change location.
TRIPS = "01HX0000000000000000000190"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def library(tmp_path: Path) -> Path:
    directory = tmp_path / "media"
    directory.mkdir()
    return directory


def _two_libraries(client: TestClient, library: Path, tmp_path: Path) -> Path:
    seed(client, library, tmp_path)
    other = tmp_path / "long-term"
    other.mkdir()
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(db_path, OTHER_ROOT, folder_id=OTHER_TOP, path=other, name="Long term")
    return other


def test_a_guest_is_refused_every_rule_route_and_learns_no_path(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    other = _two_libraries(client, library, tmp_path)
    sign_in(client, "admin")
    made = client.put(
        "/api/organize/rules", json={"folder_path": str(library), "target_path": str(other)}
    )
    assert made.status_code == 200, made.text
    rule_id = made.json()["id"]

    sign_in(client, "guest")
    answers = [
        client.get("/api/organize/rules"),
        client.put(
            "/api/organize/rules", json={"folder_path": str(library), "target_path": str(other)}
        ),
        client.post("/api/organize/rules/move"),
        client.post("/api/organize/rules/move", params={"rule_id": rule_id}),
        client.delete(f"/api/organize/rules/{rule_id}"),
    ]

    assert [one.status_code for one in answers] == [403] * 5
    for one in answers:
        assert str(other.name) not in one.text and str(library.name) not in one.text


def test_a_rule_whose_folders_left_the_library_names_neither(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """An empty path is the one way a rule says its folder is gone: a folder kept is never ''."""
    other = _two_libraries(client, library, tmp_path)
    sign_in(client, "admin")
    paths = {"folder_path": str(library), "target_path": str(other)}
    assert client.put("/api/organize/rules", json=paths).status_code == 200

    def held() -> tuple[bool, bool]:
        (rule,) = client.get("/api/organize/rules").json()["rules"]
        return bool(rule["path"]), bool(rule["target_path"])

    assert held() == (True, True)
    assert client.delete(f"/api/library/roots/{OTHER_ROOT}").status_code < 300
    assert held() == (True, False)
    assert client.delete(f"/api/library/roots/{ROOT_ID}").status_code < 300
    assert held() == (False, False)


def test_an_admin_sets_a_rule_sees_both_paths_presses_it_and_takes_it_away(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    other = _two_libraries(client, library, tmp_path)
    sign_in(client, "admin")

    made = client.put(
        "/api/organize/rules",
        json={"folder_path": str(library), "target_path": str(other), "timing": "pressed"},
    )
    listed = client.get("/api/organize/rules").json()["rules"]

    assert made.status_code == 200, made.text
    (rule,) = listed
    assert rule["timing"] == "pressed" and rule["waiting"] is False and rule["said"] is None
    assert rule["path"].replace("\\", "/").rstrip("/").endswith(library.name)
    assert rule["target_path"].replace("\\", "/").rstrip("/").endswith(other.name)

    assert client.post("/api/organize/rules/move", params={"rule_id": rule["id"]}).json() == {
        "queued": 1
    }
    assert client.post("/api/organize/rules/move").json() == {"queued": 1}
    assert client.post("/api/organize/rules/move", params={"rule_id": "none"}).status_code == 404

    assert client.delete(f"/api/organize/rules/{rule['id']}").status_code == 204
    assert client.delete(f"/api/organize/rules/{rule['id']}").status_code == 404
    assert client.get("/api/organize/rules").json()["rules"] == []


def test_a_rule_that_would_move_files_twice_is_refused_in_a_sentence(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _two_libraries(client, library, tmp_path)
    (library / "inside").mkdir()
    sign_in(client, "admin")

    inside_itself = client.put(
        "/api/organize/rules",
        json={"folder_path": str(library), "target_path": str(library / "inside")},
    )
    outside = client.put(
        "/api/organize/rules", json={"folder_path": str(library), "target_path": str(tmp_path)}
    )
    assert inside_itself.status_code == 409
    assert "move twice" in inside_itself.json()["detail"]
    assert "sift-field" not in inside_itself.headers
    assert outside.status_code == 409
    assert "isn't in your library" in outside.json()["detail"]
    # Named, so the sheet can offer to add it as a library folder.
    assert outside.headers["sift-field"] == "target_path"
    unknown_source = client.put(
        "/api/organize/rules", json={"folder_path": str(tmp_path), "target_path": str(library)}
    )
    assert unknown_source.status_code == 409 and "sift-field" not in unknown_source.headers


def test_a_move_to_another_disk_is_handed_to_a_task_and_the_answer_says_so(
    client: TestClient, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = _two_libraries(client, library, tmp_path)
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, two: False)
    sign_in(client, "admin")

    answer = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": OTHER_TOP}
    ).json()

    assert (answer["changed"], answer["queued"]) == (0, 1)
    assert answer["job_id"]
    assert (library / "clip.mp4").exists() and not (other / "clip.mp4").exists()


def test_a_download_on_a_full_disk_asks_the_rules_for_room(
    app: FastAPI,
    client: TestClient,
    library: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = _two_libraries(client, library, tmp_path)
    sign_in(client, "admin")
    put = client.put(
        "/api/organize/rules",
        json={"folder_path": str(library), "target_path": str(other), "timing": "pressed"},
    )
    assert put.status_code == 200
    monkeypatch.setattr(moving, "same_filesystem", lambda one, other_path: other_path == library)

    portal = client.portal
    assert portal is not None
    room = portal.call(partial(make_room, app, library, 1))

    assert room is not None and room.said == moving.ONLY_WHEN_ASKED


def test_an_admin_changes_the_location_of_a_folder_or_hears_why_it_cannot_go(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    (library / "trips").mkdir()
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_folder(db_path, TRIPS, root_id=ROOT_ID, parent_id=TOP_FOLDER, rel_path="trips")
    sign_in(client, "admin")

    whole = client.post(
        f"/api/organize/folders/{TOP_FOLDER}/change-location", json={"target": str(tmp_path / "a")}
    )
    started = client.post(
        f"/api/organize/folders/{TRIPS}/change-location", json={"target": str(tmp_path / "trips")}
    )

    assert whole.status_code == 409 and "whole library folder" in whole.json()["detail"]
    assert started.status_code == 200, started.text
    assert started.json()["job_id"]
    sign_in(client, "guest")
    refused = client.post(
        f"/api/organize/folders/{TRIPS}/change-location", json={"target": str(tmp_path / "b")}
    )
    assert refused.status_code == 403 and str(library.name) not in refused.text
