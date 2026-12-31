# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo Sets a person creates from ZIP files, alone or beside folders: one set per ZIP file, its
pictures in the order they were found in it, one receipt for the press, and one Undo."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.photo_sets.tests.conftest import (
    NEVER_EXISTED,
    Shoot,
    db_path,
    edit_items,
    read,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"
ZIPS = "/api/photo-sets/zips"


def _zip(client: TestClient, shoot: Shoot, name: str, pictures: int, *, status: str = "present"):  # type: ignore[no-untyped-def]
    """A ZIP file in the shoot's folder holding `pictures` stills; their ids in recorded order."""
    made: list[str] = []
    statements: list[tuple[str, tuple[object, ...]]] = []
    for at in range(pictures):
        asset = new_id()
        made.append(asset)
        statements.append(
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                (asset, f"digest-{name}-{at}", f"{at}.jpg"),
            )
        )
        # Recorded out of name order: a set from a ZIP file keeps the order it was found in.
        member = f"{pictures - at:02d}.jpg"
        statements.append(
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " archive_rel_path, member_path, status, first_seen_at, last_seen_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (
                    new_id(),
                    asset,
                    shoot.root,
                    shoot.folder,
                    f"shoot/{name}/{member}",
                    member,
                    f"shoot/{name}",
                    member,
                    status,
                    at,
                ),
            )
        )
    write(db_path(client), statements)
    return made


def _hidden(client: TestClient, user: str, kind: str, ids: list[str]) -> None:
    """Things this user put in their Hidden, which is shut."""
    sql = {
        "asset": "INSERT INTO asset_user_state (asset_id, user_id, hidden, updated_at)"
        " VALUES (?, ?, 1, 0)",
        "photo_set": "INSERT INTO photo_set_user_state (photo_set_id, user_id, hidden, updated_at)"
        " VALUES (?, ?, 1, 0)",
    }[kind]
    write(db_path(client), [(sql, (one, user)) for one in ids])


def _items(client: TestClient, set_id: str) -> list[str]:
    rows = read(
        db_path(client),
        "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? ORDER BY position",
        (set_id,),
    )
    return [str(row["asset_id"]) for row in rows]


def _said(client: TestClient, receipt: str) -> str:
    page = client.get("/api/ledger", params={"limit": 20}).json()
    line = next(one for one in page["items"] if one["id"] == receipt)
    return "".join(piece["text"] for piece in line["pieces"])


def test_a_zip_in_a_folder_is_listed_with_whether_it_is_a_set(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", 2)
    _zip(client, shoot, "gone.zip", 2, status="missing")

    listed = client.get(ZIPS, params={"folder": shoot.folder}).json()["zips"]

    # A ZIP file gone from the disk is not drawn as though it were there.
    assert listed == [{"folder_id": shoot.folder, "name": "beach.zip", "photo_set_id": None}]
    # Its pictures are the ZIP file's set, never the folder's own.
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    assert [one["pictures"] for one in pressed["created"]] == [2]


def test_a_zip_becomes_a_set_of_its_pictures_as_the_persons_own(
    client: TestClient, shoot: Shoot
) -> None:
    user = sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", 3)

    pressed = client.post(ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": "beach.zip"}]})

    assert pressed.status_code == 200, pressed.text
    [made] = pressed.json()["created"]
    assert (made["name"], made["zip"], made["folder_id"]) == ("beach", "beach.zip", shoot.folder)
    [row] = read(
        db_path(client),
        "SELECT origin, folder_id, archive_root_id, archive_rel_path, created_by_kind,"
        " created_by_user_id FROM photo_sets",
    )
    assert row == {
        "origin": "archive",
        "folder_id": None,
        "archive_root_id": shoot.root,
        "archive_rel_path": "shoot/beach.zip",
        "created_by_kind": "user",
        "created_by_user_id": user,
    }
    assert _items(client, made["id"]) == pictures
    assert _said(client, pressed.json()["receipt"]) == (
        "You created the Photo Set beach from a .zip file"
    )
    listed = client.get(ZIPS, params={"folder": shoot.folder}).json()["zips"]
    assert [one["photo_set_id"] for one in listed] == [made["id"]]


def test_a_zip_already_a_set_a_gone_one_and_one_below_are_left_and_said(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", 2)
    _zip(client, shoot, "gone.zip", 2, status="missing")
    # A ZIP file in a folder below is that folder's, never reached through this one.
    _zip(client, shoot, "below/inner.zip", 2)
    first = {"folder_id": shoot.folder, "name": "beach.zip"}
    client.post(ROUTE, json={"zips": [first]})

    again = client.post(
        ROUTE,
        json={
            "zips": [
                first,
                {"folder_id": shoot.folder, "name": "gone.zip"},
                {"folder_id": shoot.folder, "name": "below/inner.zip"},
            ]
        },
    ).json()

    assert again["created"] == []
    assert again["receipt"] is None
    assert [(one["name"], one["why"], one["zip"]) for one in again["left"]] == [
        ("beach.zip", "already", "beach.zip"),
        ("gone.zip", "not_found", "gone.zip"),
        ("below/inner.zip", "not_found", "below/inner.zip"),
    ]
    assert len(read(db_path(client), "SELECT id FROM photo_sets")) == 1


def test_folders_and_zips_together_are_one_press_and_one_undo(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", 2)

    pressed = client.post(
        ROUTE,
        json={
            "folder_ids": [shoot.folder],
            "zips": [{"folder_id": shoot.folder, "name": "beach.zip"}],
        },
    ).json()

    assert [one["zip"] for one in pressed["created"]] == [None, "beach.zip"]
    assert _said(client, pressed["receipt"]) == (
        "You created 2 Photo Sets from folders and .zip files"
    )
    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()
    assert (undone["put_back"], undone["of"]) == (2, 2)
    assert read(db_path(client), "SELECT id FROM photo_sets") == []


def test_a_guest_is_shown_no_zip_and_cannot_create_one(client: TestClient, shoot: Shoot) -> None:
    _zip(client, shoot, "beach.zip", 2)
    sign_in(client, "guest")

    assert client.get(ZIPS, params={"folder": shoot.folder}).status_code == 403
    chosen = {"zips": [{"folder_id": shoot.folder, "name": "beach.zip"}]}
    assert client.post(ROUTE, json=chosen).status_code == 403


def test_a_press_names_something(client: TestClient) -> None:
    sign_in(client, "admin")
    assert client.post(ROUTE, json={}).status_code == 422


def test_several_zips_in_one_press_are_said_as_zips(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    names = ("beach.zip", "pier.zip")
    for name in names:
        _zip(client, shoot, name, 2)

    pressed = client.post(
        ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": name} for name in names]}
    ).json()

    assert [one["zip"] for one in pressed["created"]] == list(names)
    assert _said(client, pressed["receipt"]) == "You created 2 Photo Sets from .zip files"


def test_a_zip_with_no_photo_in_it_is_left_and_said(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    videos = _zip(client, shoot, "beach.zip", 2)
    video = "UPDATE assets SET media_type = 'video' WHERE id = ?"
    write(db_path(client), [(video, (one,)) for one in videos])

    body = client.post(
        ROUTE, json={"zips": [{"folder_id": shoot.folder, "name": "beach.zip"}]}
    ).json()

    assert (body["created"], body["receipt"]) == ([], None)
    assert [(one["name"], one["why"]) for one in body["left"]] == [("beach.zip", "no_photos")]
    assert read(db_path(client), "SELECT id FROM photo_sets") == []


def test_a_zip_whose_every_picture_is_in_a_shut_hidden_is_answered_as_one_that_is_not_there(
    client: TestClient, shoot: Shoot
) -> None:
    """The list leaves it out, so naming it says no more than naming one that was never there."""
    me = sign_in(client, "admin")
    _hidden(client, me, "asset", _zip(client, shoot, "beach.zip", 2))
    assert client.get(ZIPS, params={"folder": shoot.folder}).json() == {"zips": []}

    left = client.post(
        ROUTE,
        json={"zips": [{"folder_id": shoot.folder, "name": n} for n in ("beach.zip", "never.zip")]},
    ).json()["left"]

    assert [(one["name"], one["why"]) for one in left] == [
        ("beach.zip", "not_found"),
        ("never.zip", "not_found"),
    ]


def test_a_folder_that_is_not_there_lists_no_zip(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    _zip(client, shoot, "beach.zip", 2)

    answer = client.get(ZIPS, params={"folder": NEVER_EXISTED})

    assert (answer.status_code, answer.json()) == (200, {"zips": []})


def test_a_zip_never_names_its_set_in_a_shut_hidden(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    pictures = _zip(client, shoot, "beach.zip", 2)
    chosen = {"zips": [{"folder_id": shoot.folder, "name": "beach.zip"}]}
    [made] = client.post(ROUTE, json=chosen).json()["created"]
    # One picture taken out of the set is still shown, and lists the ZIP file.
    assert edit_items(client, made["id"], pictures[:1], remove=True).status_code == 200
    _hidden(client, me, "photo_set", [made["id"]])

    answer = client.get(ZIPS, params={"folder": shoot.folder})

    assert answer.json()["zips"] == [
        {"folder_id": shoot.folder, "name": "beach.zip", "photo_set_id": None}
    ]
