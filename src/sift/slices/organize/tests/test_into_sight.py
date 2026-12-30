# SPDX-License-Identifier: AGPL-3.0-or-later
"""A rule, or a Move, that would bring files into sight answers for whom before it is confirmed, and
the move then does what the answer said."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.organize.tests.test_api import (  # noqa: F401 (fixtures)
    ASSET_ID,
    LEFT_FOLDER,
    OTHER_ROOT,
    RIGHT_FOLDER,
    ROOT_ID,
    TOP_FOLDER,
    _with_two_folders,
    app,
    client,
    disk,
    library,
    sign_in,
)
from sift.testing.library import hide_for, seed_folder, seed_root, share_folder, write_rows
from sift.testing.whole_selection import select_everything

pytestmark = [pytest.mark.integration]

SHARE = "01HX0000000000000000000301"
RESTRICT = "01HX0000000000000000000302"
SHELF_TOP = "01HX0000000000000000000303"
KEPT = "01HX0000000000000000000304"
NOBODY = {"yours": False, "someones": False, "guests": []}
MAYA = NOBODY | {"guests": ["organize-guest"]}
SOMEONES = NOBODY | {"someones": True}


def _path(client: TestClient) -> Path:  # noqa: F811
    return client.app.state.database.path  # type: ignore[attr-defined, no-any-return]


def _restrict(client: TestClient, folder_id: str, guest: str) -> None:  # noqa: F811
    share_folder(_path(client), folder_id, guest, grant_id=RESTRICT)
    write_rows(
        _path(client), [("UPDATE acl_grants SET effect = 'restrict' WHERE id = ?", (RESTRICT,))]
    )


@pytest.fixture
def guest(client: TestClient, library: Path, tmp_path: Path) -> str:  # noqa: F811
    """`left` holds a file and `right` nothing; the guest is shared the whole library folder."""
    _with_two_folders(client, library, tmp_path)
    guest = sign_in(client, "guest")
    share_folder(_path(client), TOP_FOLDER, guest, grant_id=SHARE)
    sign_in(client, "admin")
    return guest


@pytest.fixture
def shelf(client: TestClient, tmp_path: Path, guest: str) -> Path:  # noqa: F811
    """A second library folder, shared with the guest."""
    folder = tmp_path / "shelf"
    folder.mkdir()
    seed_root(_path(client), OTHER_ROOT, folder_id=SHELF_TOP, path=folder, name="Shelf")
    share_folder(_path(client), SHELF_TOP, guest, grant_id="01HX0000000000000000000305")
    return folder


def _move(client: TestClient, folder: str = RIGHT_FOLDER, **body: Any) -> Any:  # noqa: F811
    asked = {"asset_ids": [ASSET_ID], "folder_id": folder} | body
    return client.post("/api/assets/move/into-sight", json=asked).json()


def _rule(client: TestClient, source: Path, target: Path) -> Any:  # noqa: F811
    answer = client.post(
        "/api/organize/rules/into-sight",
        json={"folder_path": str(source), "target_path": str(target)},
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_a_move_names_the_guest_it_shows_a_file_to_and_then_shows_it(
    client: TestClient,  # noqa: F811
    guest: str,
) -> None:
    assert _move(client) == NOBODY
    _restrict(client, LEFT_FOLDER, guest)
    assert _move(client) == MAYA
    assert _move(client, LEFT_FOLDER) == NOBODY

    sign_in(client, "guest")
    assert client.get(f"/api/assets/{ASSET_ID}").status_code == 404
    sign_in(client, "admin")
    moved = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER}
    )
    assert moved.json()["changed"] == 1
    sign_in(client, "guest")
    assert client.get(f"/api/assets/{ASSET_ID}").status_code == 200


def test_a_move_out_of_another_users_hidden_never_says_whose(
    client: TestClient,  # noqa: F811
    guest: str,
) -> None:
    hide_for(_path(client), "folder", LEFT_FOLDER, guest)

    assert _move(client) == SOMEONES


def test_a_whole_selection_is_asked_about_file_by_file(
    client: TestClient,  # noqa: F811
    guest: str,
) -> None:
    _restrict(client, LEFT_FOLDER, guest)
    selected = select_everything(client)

    assert _move(client, asset_ids=[], selection={"id": selected}) == MAYA
    unticked = {"id": selected, "except_ids": [ASSET_ID]}
    assert _move(client, asset_ids=[], selection=unticked) == NOBODY


def test_a_move_to_a_folder_no_longer_there_brings_nothing_into_sight(
    client: TestClient,  # noqa: F811
    guest: str,
) -> None:
    _restrict(client, LEFT_FOLDER, guest)

    assert _move(client, "01HX0000000000000000000399") == NOBODY


def test_a_guest_may_ask_neither(client: TestClient, guest: str, library: Path) -> None:  # noqa: F811
    sign_in(client, "guest")
    asked = {"folder_path": str(library), "target_path": str(library)}

    for path, body in (
        ("/api/organize/rules/into-sight", asked),
        ("/api/assets/move/into-sight", {"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER}),
    ):
        assert client.post(path, json=body).status_code == 403


def test_a_rule_answers_before_it_is_saved_and_on_its_row_for_as_long_as_it_is_true(
    client: TestClient,  # noqa: F811
    guest: str,
    library: Path,  # noqa: F811
    shelf: Path,
) -> None:
    hide_for(_path(client), "folder", LEFT_FOLDER, guest)
    assert _rule(client, library / "left", shelf) == SOMEONES
    folders = {"folder_path": str(library / "left"), "target_path": str(shelf)}
    assert client.put("/api/organize/rules", json=folders).json()["into_sight"] == SOMEONES

    hide_for(_path(client), "root", OTHER_ROOT, guest)

    (row,) = client.get("/api/organize/rules").json()["rules"]
    assert row["into_sight"] == NOBODY


def test_a_rule_answers_for_a_hidden_folder_inside_the_one_it_empties(
    client: TestClient,  # noqa: F811
    guest: str,
    library: Path,  # noqa: F811
    shelf: Path,
) -> None:
    """`left` lands in `shelf/left`, which stands as the shelf does until it is there itself."""
    hide_for(_path(client), "folder", LEFT_FOLDER, guest)
    assert _rule(client, library, shelf) == SOMEONES

    seed_folder(_path(client), KEPT, root_id=OTHER_ROOT, parent_id=SHELF_TOP, rel_path="left")
    hide_for(_path(client), "folder", KEPT, guest)
    assert _rule(client, library, shelf) == NOBODY


def test_a_folder_inside_with_a_rule_of_its_own_is_that_rules_to_answer_for(
    client: TestClient,  # noqa: F811
    guest: str,
    library: Path,  # noqa: F811
    shelf: Path,
) -> None:
    hide_for(_path(client), "folder", LEFT_FOLDER, guest)
    folders = {"folder_path": str(library / "left"), "target_path": str(shelf)}
    assert client.put("/api/organize/rules", json=folders).status_code == 200

    assert _rule(client, library, shelf) == NOBODY


def test_a_folder_outside_the_library_holds_nothing_and_writes_nothing(
    client: TestClient,  # noqa: F811
    guest: str,
    library: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The folder to move to can be added as a library folder from the same sheet."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (library / "new").mkdir()
    hide_for(_path(client), "root", ROOT_ID, sign_in(client, "admin"))

    assert _rule(client, library / "new", outside) == SOMEONES
    assert _rule(client, outside, library) == NOBODY
    names = {one["name"] for one in client.get("/api/library/folders").json()["folders"]}
    assert "new" not in names


def test_a_disk_that_does_not_answer_is_said(
    client: TestClient,  # noqa: F811
    guest: str,
    library: Path,  # noqa: F811
    disk: SilentDisk,  # noqa: F811
) -> None:
    disk.hangs(os.path, "isdir", about=library / "left")
    answer = client.post(
        "/api/organize/rules/into-sight",
        json={"folder_path": str(library / "left"), "target_path": str(library / "right")},
    )

    assert answer.status_code == 409
    assert os.path.basename(library) not in answer.text
