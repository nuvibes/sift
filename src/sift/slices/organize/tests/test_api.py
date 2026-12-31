# SPDX-License-Identifier: AGPL-3.0-or-later
"""The organize endpoints, driven against the real application.

The rules themselves are proven where the service is tested. What is proven here is the part only a
real request can show: that the refusals arrive as the right status with their own sentence intact,
that a guest is turned away by the server rather than by a hidden button, and that the answers a
guest gets do not tell them whether the file exists.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.main import create_app
from sift.slices.organize import batch
from sift.slices.organize import service as organize_service
from sift.slices.organize.moving import LEFT_AFTER_UNDO
from sift.testing.auth import establish_session
from sift.testing.library import (
    hide_for,
    seed_asset,
    seed_folder,
    seed_root,
    share_folder,
    write_rows,
)

pytestmark = [pytest.mark.integration]

ROOT_ID = "01HX0000000000000000000101"
TOP_FOLDER = "01HX0000000000000000000102"
ASSET_ID = "01HX0000000000000000000103"
LEFT_FOLDER = "01HX0000000000000000000104"
RIGHT_FOLDER = "01HX0000000000000000000105"
OTHER_ROOT = "01HX0000000000000000000181"
OTHER_TOP = "01HX0000000000000000000182"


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


@pytest.fixture
def disk(
    client: TestClient, library: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SilentDisk]:
    """The library folder's own storage, which can be made to stop answering a question."""
    silent = SilentDisk(monkeypatch, media=library)
    yield silent
    silent.release()


def sign_in(client: TestClient, role: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"organize-{role}", password="Organize-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def seed(
    client: TestClient,
    library: Path,
    tmp_path: Path,
    *,
    rel_path: str = "clip.mp4",
    folder_id: str = TOP_FOLDER,
) -> None:
    """A library, a folder and a real file, written straight into the running database.

    Synchronous, and that is not incidental. The test client runs the application on a loop of its
    own; seeding through the application's own stores from a test would touch the same database
    handle from a second loop, and the lock guarding the single writer belongs to the first one.
    """
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(db_path, ROOT_ID, folder_id=TOP_FOLDER, path=library)
    if folder_id != TOP_FOLDER:
        seed_folder(
            db_path,
            folder_id,
            root_id=ROOT_ID,
            parent_id=TOP_FOLDER,
            rel_path=rel_path.rsplit("/", 1)[0],
        )
    seed_asset(
        db_path,
        ASSET_ID,
        root_id=ROOT_ID,
        folder_id=folder_id,
        root_path=library,
        cache_dir=tmp_path / "cache",
        rel_path=rel_path,
    )


def test_an_archive_members_copy_is_named_with_its_archive(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path, rel_path="day.zip/clip.mp4")
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "UPDATE asset_locations SET archive_rel_path = ?, member_path = ? "
                "WHERE asset_id = ?",
                ("day.zip", "clip.mp4", ASSET_ID),
            )
        ],
    )
    sign_in(client, "admin")

    (copy,) = client.get(f"/api/assets/{ASSET_ID}/organize").json()["copies"]

    assert copy["path"].replace("\\", "/").endswith("/day.zip/clip.mp4")
    assert "..." not in copy["path"]


# --- renaming -------------------------------------------------------------------------------


def test_an_admin_can_rename_a_file(client: TestClient, library: Path, tmp_path: Path) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")

    response = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"})

    assert response.status_code == 200, response.text
    assert response.json()["filename"] == "holiday.mp4"
    assert (library / "holiday.mp4").exists()
    assert not (library / "clip.mp4").exists()


def test_renaming_in_a_read_only_library_is_a_409_with_a_sentence(
    client: TestClient, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """409, not 500 and not a stack trace: the request was fine, the state of the disk says no."""
    seed(client, library, tmp_path)
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)
    sign_in(client, "admin")

    response = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"})

    assert response.status_code == 409
    assert (
        "Sift doesn't have permission to change files in this folder, so"
        in response.json()["detail"]
    )
    assert (library / "clip.mp4").exists()


def test_a_name_that_is_taken_is_a_409(client: TestClient, library: Path, tmp_path: Path) -> None:
    seed(client, library, tmp_path)
    (library / "taken.mp4").write_bytes(b"already here")
    sign_in(client, "admin")

    response = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "taken.mp4"})

    assert response.status_code == 409
    assert (library / "taken.mp4").read_bytes() == b"already here"
    # And the file that was being renamed is still where it was. A rename that destroyed its source
    # while failing to take the new name would satisfy the assertion above on its own.
    assert (library / "clip.mp4").exists()


def test_a_guest_renaming_what_they_can_see_is_a_403(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """Hiding the button is not the control. The server refuses the request itself."""
    seed(client, library, tmp_path)
    user_id = sign_in(client, "guest")
    share_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        TOP_FOLDER,
        user_id,
        grant_id="01HX0000000000000000000107",
    )

    response = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"})

    assert response.status_code == 403
    assert (library / "clip.mp4").exists()


def test_a_guest_moving_a_selection_is_refused_at_the_door(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """The bulk route counts a per-file refusal instead of raising it, so without a door a
    guest would be answered 200 with everything skipped: a success that did nothing."""
    seed(client, library, tmp_path)
    user_id = sign_in(client, "guest")
    share_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        TOP_FOLDER,
        user_id,
        grant_id="01HX0000000000000000000108",
    )

    response = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": TOP_FOLDER}
    )

    assert response.status_code == 403
    assert (library / "clip.mp4").exists()


def test_a_guest_renaming_what_they_cannot_see_is_a_404(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """Not 403, which would confirm the file is there."""
    seed(client, library, tmp_path)
    sign_in(client, "guest")

    response = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"})

    assert response.status_code == 404
    assert (library / "clip.mp4").exists()


def test_a_guest_learns_nothing_from_a_malformed_request(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """The same answer whether or not the body was valid.

    A route that validated the body first would answer "your JSON is wrong" for a well-formed
    request and "you may not" for a broken one: two different answers from a route this caller is
    not allowed to use at all.
    """
    seed(client, library, tmp_path)
    sign_in(client, "guest")

    with_body = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"})
    without = client.post(f"/api/assets/{ASSET_ID}/rename")

    # The same answer, and the answer is the one that says nothing: this guest cannot see the file,
    # so both are "there is no such file". Asserting only that the two agree would be satisfied by
    # both being a 500.
    assert with_body.status_code == 404
    assert without.status_code == 404


# --- moving ---------------------------------------------------------------------------------


def test_an_admin_can_move_a_file_to_another_folder(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    (library / "sorted").mkdir()
    seed_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        RIGHT_FOLDER,
        root_id=ROOT_ID,
        parent_id=TOP_FOLDER,
        rel_path="sorted",
    )
    sign_in(client, "admin")

    response = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER}
    )

    assert response.status_code == 200, response.text
    assert response.json()["changed"] == 1
    assert (library / "sorted" / "clip.mp4").exists()
    assert not (library / "clip.mp4").exists()


def test_a_move_into_another_library_folder_is_undone_back_into_the_first(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    other = tmp_path / "photos"
    other.mkdir()
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_root(db_path, OTHER_ROOT, folder_id=OTHER_TOP, path=other, name="Photos")
    sign_in(client, "admin")
    moved = client.post("/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": OTHER_TOP})
    assert moved.json()["changed"] == 1
    assert (other / "clip.mp4").exists()

    offered = client.get(f"/api/assets/{ASSET_ID}/organize").json()
    assert offered["undo_kind"] == "move"
    response = client.post(f"/api/moves/{offered['undo_move_id']}/undo")

    assert response.status_code == 200, response.text
    assert response.json()["folder_id"] == TOP_FOLDER
    assert (library / "clip.mp4").exists()
    assert not (other / "clip.mp4").exists()
    assert client.get(f"/api/assets/{ASSET_ID}/organize").json()["undo_move_id"] is None


@pytest.mark.parametrize("by_a_rule", [True, False])
def test_the_undo_of_a_rules_move_says_the_file_stays_put_back(
    client: TestClient, library: Path, tmp_path: Path, by_a_rule: bool
) -> None:
    seed(client, library, tmp_path)
    (library / "sorted").mkdir()
    seed_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        RIGHT_FOLDER,
        root_id=ROOT_ID,
        parent_id=TOP_FOLDER,
        rel_path="sorted",
    )
    sign_in(client, "admin")
    moved = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER}
    )
    assert moved.json()["changed"] == 1
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [("UPDATE file_moves SET moved_by_sift = ?", (int(by_a_rule),))],
    )
    offered = client.get(f"/api/assets/{ASSET_ID}/organize").json()

    response = client.post(f"/api/moves/{offered['undo_move_id']}/undo")

    assert response.status_code == 200, response.text
    assert response.json()["said"] == (LEFT_AFTER_UNDO if by_a_rule else None)


def test_moving_to_a_folder_that_is_not_there_is_skipped_and_says_so(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """A bulk write reports rather than refuses: the file stays, the count says so, and the
    reason is the service's own sentence."""
    seed(client, library, tmp_path)
    sign_in(client, "admin")

    response = client.post(
        "/api/assets/move",
        json={"asset_ids": [ASSET_ID], "folder_id": "01HX0000000000000000000009"},
    )

    assert response.status_code == 200, response.text
    done = response.json()
    assert (done["changed"], done["skipped"]) == (0, 1)
    assert done["reason"]
    assert done["left"] == [{"asset_id": ASSET_ID, "name": "clip.mp4"}]
    assert (library / "clip.mp4").exists()


# --- what the menu is allowed to show ---------------------------------------------------------


def test_a_writable_library_says_the_actions_belong_on_screen(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")

    body = client.get(f"/api/assets/{ASSET_ID}/organize").json()

    assert body["can_organize"] is True
    assert body["reason"] is None
    assert body["undo_move_id"] is None
    # Every place the file is stored, by the whole path, for the editor's question of which copy.
    [copy] = body["copies"]
    assert copy["path"] == str(library / "clip.mp4")
    assert copy["location_id"]


def test_a_read_only_library_says_they_do_not_and_why(
    client: TestClient, library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reason is a sentence, because the one place it is shown is where somebody asked why."""
    seed(client, library, tmp_path)
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)
    sign_in(client, "admin")

    body = client.get(f"/api/assets/{ASSET_ID}/organize").json()

    assert body["can_organize"] is False
    assert "Sift doesn't have permission to change files in this folder, so" in body["reason"]


def test_a_picture_whose_archive_is_gone_is_answered_not_failed(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """An archive no longer on disk leaves the actions off with a reason, never a server error:
    the file is inside an archive, which is refused before the disk is looked at."""
    seed(client, library, tmp_path)
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "UPDATE asset_locations SET archive_rel_path = 'gone.zip', member_path = 'a.jpg'"
                " WHERE asset_id = ?",
                (ASSET_ID,),
            )
        ],
    )
    sign_in(client, "admin")

    response = client.get(f"/api/assets/{ASSET_ID}/organize")

    assert response.status_code == 200
    body = response.json()
    assert body["can_organize"] is False
    assert body["reason"] == "The picture is inside a .zip file, so Sift can't rename the picture."


def test_a_guest_is_told_the_actions_are_not_theirs(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """A guest who can see the file is told no, with a reason. They are not offered the actions."""
    seed(client, library, tmp_path)
    user_id = sign_in(client, "guest")
    share_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        TOP_FOLDER,
        user_id,
        grant_id="01HX0000000000000000000106",
    )

    body = client.get(f"/api/assets/{ASSET_ID}/organize").json()

    assert body["can_organize"] is False
    assert "Only an admin" in body["reason"]
    assert body["copies"] == [], "a guest was told where the file is stored"


def test_a_guest_asking_about_a_file_they_cannot_see_is_told_it_is_not_there(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """Not "you may not", which would confirm the file exists."""
    seed(client, library, tmp_path)
    sign_in(client, "guest")

    assert client.get(f"/api/assets/{ASSET_ID}/organize").status_code == 404


def test_asking_about_a_file_that_is_not_there_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")

    response = client.get("/api/assets/01HX0000000000000000000009/organize")

    assert response.status_code == 404


def test_after_a_rename_the_undo_is_offered(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")
    move_id = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"}).json()[
        "move_id"
    ]

    offered = client.get(f"/api/assets/{ASSET_ID}/organize").json()
    assert offered["undo_move_id"] == move_id
    # The one undo takes back the last act, and says it is a rename.
    assert offered["undo_kind"] == "rename"

    assert client.post(f"/api/moves/{move_id}/undo").status_code == 200
    assert (library / "clip.mp4").exists()
    # Moved back, not copied back.
    assert not (library / "holiday.mp4").exists()


def test_an_undo_that_cannot_be_carried_out_is_a_409(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """Something has taken the old name back. The refusal arrives as the state-of-the-disk answer."""
    seed(client, library, tmp_path)
    sign_in(client, "admin")
    move_id = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"}).json()[
        "move_id"
    ]
    (library / "clip.mp4").write_bytes(b"something else")

    response = client.post(f"/api/moves/{move_id}/undo")

    assert response.status_code == 409
    assert (library / "clip.mp4").read_bytes() == b"something else"


def test_a_guest_cannot_undo_over_the_wire(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")
    move_id = client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "holiday.mp4"}).json()[
        "move_id"
    ]

    sign_in(client, "guest")
    assert client.post(f"/api/moves/{move_id}/undo").status_code == 403
    assert (library / "holiday.mp4").exists()


# --- moving a folder ---------------------------------------------------------------------------


def _with_two_folders(client: TestClient, library: Path, tmp_path: Path) -> None:
    """A library holding `left/a.mp4` and an empty `right`, both known to Sift."""
    seed(
        client,
        library,
        tmp_path,
        rel_path="left/a.mp4",
        folder_id=LEFT_FOLDER,
    )
    (library / "right").mkdir()
    seed_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        RIGHT_FOLDER,
        root_id=ROOT_ID,
        parent_id=TOP_FOLDER,
        rel_path="right",
    )


def test_the_vault_wins_over_an_ordinary_refusal_in_one_selection(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """The only one of the two the person can act on. Told a folder or a file refused, they have
    learned nothing to do; told the vault is shut, they have a PIN. The ordinary refusal comes
    FIRST here, so that replacing it is what has to happen rather than merely arriving first."""
    _with_two_folders(client, library, tmp_path)
    user_id = sign_in(client, "admin")
    hide_for(client.app.state.database.path, "asset", ASSET_ID, user_id)  # type: ignore[attr-defined]

    response = client.post(
        "/api/assets/move",
        json={"asset_ids": ["01HX0000000000000000000404", ASSET_ID], "folder_id": RIGHT_FOLDER},
    )

    assert response.status_code == 200, response.text
    done = response.json()
    assert (done["changed"], done["skipped"]) == (0, 2)
    assert done["left"] == [], "neither may be named: one is not there, one is in a locked Hidden"
    assert done["vault_locked"] is True
    assert done["reason"], "a locked selection with no sentence leaves the screen nothing to say"
    assert (library / "left" / "a.mp4").exists()


def test_a_second_ordinary_refusal_does_not_overwrite_the_first_sentence(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    """The reason is said once. Two refused files with the same cause are one thing to tell
    somebody, and a sentence that kept being replaced would report whichever file happened to be
    last in the selection."""
    _with_two_folders(client, library, tmp_path)
    sign_in(client, "admin")

    response = client.post(
        "/api/assets/move",
        json={
            "asset_ids": ["01HX0000000000000000000404", "01HX0000000000000000000405", ASSET_ID],
            "folder_id": RIGHT_FOLDER,
        },
    )

    assert response.status_code == 200, response.text
    done = response.json()
    assert (done["changed"], done["skipped"]) == (1, 2)
    assert done["vault_locked"] is False
    assert done["reason"] == "Sift couldn't find the file."
    assert not (library / "left" / "a.mp4").exists()
    assert len(list((library / "right").iterdir())) == 1, "the one real file moved"


@pytest.mark.parametrize(
    ("before_it", "reason"),
    [([], NOT_ANSWERING), (["01HX0000000000000000000404"], "Sift couldn't find the file.")],
    ids=["alone", "after a file that is not there"],
)
def test_a_selection_on_a_disk_that_stops_answering_stays_and_says_so_once(
    client: TestClient,
    library: Path,
    tmp_path: Path,
    disk: SilentDisk,
    before_it: list[str],
    reason: str,
) -> None:
    _with_two_folders(client, library, tmp_path)
    sign_in(client, "admin")
    disk.hangs(organize_service, "same_filesystem", about=library / "left")

    response = client.post(
        "/api/assets/move",
        json={"asset_ids": [*before_it, ASSET_ID], "folder_id": RIGHT_FOLDER},
    )

    assert response.status_code == 200, response.text
    done = response.json()
    assert (done["changed"], done["queued"], done["skipped"]) == (0, 0, len(before_it) + 1)
    assert done["reason"] == reason
    assert (library / "left" / "a.mp4").exists()


# --- renaming a batch -----------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/organize/rename/preview", "/api/organize/rename"])
def test_a_batch_rename_on_a_disk_that_stops_answering_is_a_409_with_a_sentence(
    client: TestClient, library: Path, tmp_path: Path, disk: SilentDisk, path: str
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")
    disk.hangs(batch, "_listing", about=library)

    response = client.post(path, json={"asset_ids": [ASSET_ID], "template": "Trip {n}"})

    assert (response.status_code, response.json()["detail"]) == (409, NOT_ANSWERING)
    assert (library / "clip.mp4").exists()


def test_a_batch_rename_is_previewed_without_a_write_then_applied_with_one_receipt(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")
    body = {"asset_ids": [ASSET_ID], "template": "Trip {n}"}

    preview = client.post("/api/organize/rename/preview", json=body)

    assert preview.status_code == 200, preview.text
    said = preview.json()
    assert [(row["before"], row["after"], row["state"]) for row in said["rows"]] == [
        ("clip.mp4", "Trip 1.mp4", "renamed")
    ]
    assert said["renaming"] == 1 and said["as_task"] is False
    assert (library / "clip.mp4").exists()

    applied = client.post("/api/organize/rename", json=body)

    assert applied.status_code == 200, applied.text
    assert applied.json()["renamed"] == 1
    assert applied.json()["receipt_id"]
    assert (library / "Trip 1.mp4").exists()


def test_a_guest_is_refused_a_batch_rename_at_the_door(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "guest")
    body = {"asset_ids": [ASSET_ID], "template": "Trip {n}"}

    assert client.post("/api/organize/rename/preview", json=body).status_code == 403
    assert client.post("/api/organize/rename", json=body).status_code == 403
    assert (library / "clip.mp4").exists()


# --- a file stored in two places --------------------------------------------------------------

SECOND_COPY = "01HX0000000000000000000107"


def seed_a_second_copy(client: TestClient, library: Path, tmp_path: Path) -> None:
    """The seeded file, and the same asset again in a folder of its own."""
    seed(client, library, tmp_path)
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    (library / "kept").mkdir()
    (library / "kept" / "clip.mp4").write_bytes((library / "clip.mp4").read_bytes())
    seed_folder(db_path, LEFT_FOLDER, root_id=ROOT_ID, parent_id=TOP_FOLDER, rel_path="kept")
    write_rows(
        db_path,
        [
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, 'kept/clip.mp4', 'clip.mp4', 0, 0)",
                (SECOND_COPY, ASSET_ID, ROOT_ID, LEFT_FOLDER),
            )
        ],
    )


def test_a_file_in_two_places_offers_rename_and_move_one_copy_at_a_time(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed_a_second_copy(client, library, tmp_path)
    sign_in(client, "admin")

    body = client.get(f"/api/assets/{ASSET_ID}/organize").json()

    assert body["can_organize"] is True, "the actions were withheld from a file in two places"
    assert body["reason"] is None
    assert sorted(copy["path"] for copy in body["copies"]) == sorted(
        [str(library / "clip.mp4"), str(library / "kept" / "clip.mp4")]
    )
    assert all(copy["reason"] is None for copy in body["copies"])


def test_moving_one_copy_of_a_file_in_two_places_moves_that_one(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed_a_second_copy(client, library, tmp_path)
    (library / "sorted").mkdir()
    seed_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        RIGHT_FOLDER,
        root_id=ROOT_ID,
        parent_id=TOP_FOLDER,
        rel_path="sorted",
    )
    sign_in(client, "admin")

    unnamed = client.post(
        "/api/assets/move", json={"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER}
    ).json()
    assert unnamed["changed"] == 0
    assert "more than one folder" in unnamed["reason"]

    response = client.post(
        "/api/assets/move",
        json={"asset_ids": [ASSET_ID], "folder_id": RIGHT_FOLDER, "location_id": SECOND_COPY},
    )

    assert response.json()["changed"] == 1, response.text
    assert (library / "sorted" / "clip.mp4").exists()
    assert (library / "clip.mp4").exists()
    assert not (library / "kept" / "clip.mp4").exists()


def test_renaming_one_file_in_two_places_from_the_sheet_renames_the_copy_named(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed_a_second_copy(client, library, tmp_path)
    sign_in(client, "admin")
    body = {"asset_ids": [ASSET_ID], "template": "Beach"}

    (unnamed,) = client.post("/api/organize/rename/preview", json=body).json()["rows"]
    assert (unnamed["state"], unnamed["before"]) == ("refused", "clip.mp4")
    kept = client.post("/api/organize/rename", json=body).json()
    assert kept["renamed"] == 0 and kept["first"] is None
    assert kept["kept"] == [{"asset_id": ASSET_ID, "name": "clip.mp4", "reason": unnamed["reason"]}]

    body["location_id"] = SECOND_COPY
    (named,) = client.post("/api/organize/rename/preview", json=body).json()["rows"]
    assert (named["state"], named["after"]) == ("renamed", "Beach.mp4")
    done = client.post("/api/organize/rename", json=body).json()

    assert done["first"] == {"asset_id": ASSET_ID, "name": "Beach.mp4"}
    assert done["kept"] == [] and done["receipt_id"]
    assert (library / "kept" / "Beach.mp4").exists()
    assert (library / "clip.mp4").exists()

    two = client.post("/api/organize/rename", json={**body, "asset_ids": [ASSET_ID, "another"]})
    assert two.status_code == 422, "a copy belongs to one file, so it cannot name two"


def test_a_copy_is_named_for_one_file_at_a_time(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")

    response = client.post(
        "/api/assets/move",
        json={
            "asset_ids": [ASSET_ID, "01HX0000000000000000000009"],
            "folder_id": TOP_FOLDER,
            "location_id": SECOND_COPY,
        },
    )

    assert response.status_code == 422


# --- App History ----------------------------------------------------------------------------

OTHER_FILE = "01HX0000000000000000000113"


def app_history(client: TestClient) -> list[dict[str, Any]]:
    """App History's lines about a rename or a move, newest first."""
    items: list[dict[str, Any]] = client.get("/api/ledger").json()["items"]
    return [one for one in items if one["verb"] in ("renamed", "moved")]


def words(line: dict[str, Any]) -> str:
    return "".join(piece["text"] for piece in line["pieces"])


def links(line: dict[str, Any]) -> list[tuple[str, str, str]]:
    return [(one["kind"], one["id"], one["text"]) for one in line["pieces"] if one["kind"]]


def file_history(client: TestClient, about: str) -> list[dict[str, Any]]:
    """The lines of the file's own History that say `about`."""
    events = client.get(f"/api/assets/{ASSET_ID}/history").json()["items"]
    return [one for one in events if about in words(one).lower()]


def seed_a_second_file(client: TestClient, library: Path, tmp_path: Path) -> None:
    seed_asset(
        client.app.state.database.path,  # type: ignore[attr-defined]
        OTHER_FILE,
        root_id=ROOT_ID,
        folder_id=LEFT_FOLDER,
        root_path=library,
        cache_dir=tmp_path / "cache",
        rel_path="left/b.mp4",
        filename="b.mp4",
    )


def move(client: TestClient, *asset_ids: str) -> None:
    done = client.post(
        "/api/assets/move", json={"asset_ids": list(asset_ids), "folder_id": RIGHT_FOLDER}
    )
    assert done.json()["changed"] == len(asset_ids), done.text


def test_a_rename_from_a_files_own_page_is_one_line_on_each_history(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    seed(client, library, tmp_path)
    sign_in(client, "admin")

    client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "beach.mp4"})

    (line,) = app_history(client)
    assert words(line) == "You renamed clip.mp4 to beach.mp4"
    assert links(line) == [("asset", ASSET_ID, "beach.mp4")]
    (own,) = file_history(client, "renamed")
    assert words(own) == "You renamed clip.mp4 to beach.mp4"


def test_files_renamed_together_are_one_line_and_not_one_more_for_each(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")

    done = client.post(
        "/api/organize/rename", json={"asset_ids": [ASSET_ID, OTHER_FILE], "template": "Beach"}
    )

    assert done.json()["renamed"] == 2, done.text
    (line,) = app_history(client)
    assert words(line).startswith("You renamed 2 files")


def test_a_move_of_one_file_names_it_and_its_folder_once_on_each_history(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _with_two_folders(client, library, tmp_path)
    sign_in(client, "admin")

    move(client, ASSET_ID)

    (line,) = app_history(client)
    name = client.get(f"/api/assets/{ASSET_ID}").json()["filename"]
    assert words(line) == f"You moved {name} to the folder right"
    assert links(line) == [("asset", ASSET_ID, name), ("folder", RIGHT_FOLDER, "right")]
    assert len(file_history(client, "moved")) == 1


def test_a_selection_moved_together_is_counted_and_its_undo_all_moves_each_back(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")

    move(client, ASSET_ID, OTHER_FILE)

    (line,) = app_history(client)
    assert words(line) == "You moved 2 files to the folder right"
    (group,) = line["detail"]
    assert group["words"] == "2 files"
    assert {one["id"] for one in group["entries"]} == {ASSET_ID, OTHER_FILE}

    undone = client.post(f"/api/ledger/{line['id']}/undo-all").json()

    assert (undone["undone"], undone["of"]) == (2, 2)
    assert sorted(one.name for one in (library / "left").iterdir()) == ["a.mp4", "b.mp4"]
    assert app_history(client)[0]["standing"] == 0


@pytest.mark.parametrize("act", ["rename", "move"])
def test_an_undo_from_either_history_reads_as_undone_on_both(
    client: TestClient, library: Path, tmp_path: Path, act: str
) -> None:
    _with_two_folders(client, library, tmp_path)
    sign_in(client, "admin")

    def acted() -> None:
        if act == "move":
            move(client, ASSET_ID)
        else:
            client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "beach.mp4"})

    acted()
    (line,) = app_history(client)
    undone = client.post(f"/api/workbench/decisions/{line['id']}/undo").json()
    assert (undone["undone"], undone["said"]) == (True, None)
    assert (library / "left" / "a.mp4").exists()
    assert len(file_history(client, "undone: you ")) == 1

    acted()
    move_id = client.get(f"/api/assets/{ASSET_ID}/organize").json()["undo_move_id"]
    assert client.post(f"/api/moves/{move_id}/undo").status_code == 200
    # A move made again within the minute joins the first one's line, so the lines are not counted.
    assert {one["standing"] for one in app_history(client)} == {0}


def test_an_undo_that_is_no_longer_possible_says_why_as_the_files_page_does(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _with_two_folders(client, library, tmp_path)
    sign_in(client, "admin")
    client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "beach.mp4"})
    move(client, ASSET_ID)
    client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "dune.mp4"})

    _newest, moved, renamed = app_history(client)

    for line in (moved, renamed):
        said = client.post(f"/api/workbench/decisions/{line['id']}/undo").json()
        assert said["undone"] is False
        assert said["said"].startswith("That file has moved again since.")
    assert not any(one["receipt"]["reversed_at"] for one in app_history(client))


def test_a_hidden_file_is_on_no_line_and_the_rest_of_its_selection_is(
    client: TestClient, library: Path, tmp_path: Path
) -> None:
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    user_id = sign_in(client, "admin")
    client.post(f"/api/assets/{ASSET_ID}/rename", json={"name": "sealed.mp4"})
    move(client, ASSET_ID, OTHER_FILE)

    hide_for(client.app.state.database.path, "asset", ASSET_ID, user_id)  # type: ignore[attr-defined]

    (line,) = app_history(client)
    assert links(line)[0][:2] == ("asset", OTHER_FILE)
    said = client.get("/api/ledger").text
    assert ASSET_ID not in said and "sealed" not in said
