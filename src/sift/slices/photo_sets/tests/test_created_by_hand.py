# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photo Sets a person creates from chosen folders: one per folder, said per folder, and undone
as one press that takes back only what it created."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.photo_sets import by_hand, schema
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    db_path,
    grant_on_set,
    make_set,
    read,
    sign_in,
    write,
)

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"


def _folder(client: TestClient, shoot: Shoot, name: str, kinds: tuple[str, ...]) -> str:
    """Another folder in the same library holding one file of each kind given."""
    folder = new_id()
    statements: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (folder, shoot.root, None, name, name),
        )
    ]
    for at, kind in enumerate(kinds):
        asset = new_id()
        statements.append(
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, ?, 1, ?, 0)",
                (asset, f"digest-{name}-{at}", kind, f"{at}.bin"),
            )
        )
        statements.append(
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset, shoot.root, folder, f"{name}/{at}.bin", f"{at}.bin"),
            )
        )
    write(db_path(client), statements)
    return folder


def _sets(client: TestClient) -> list[dict[str, object]]:
    return read(
        db_path(client),
        "SELECT id, name, origin, folder_id, created_by_kind, created_by_user_id, cover_asset_id"
        " FROM photo_sets ORDER BY name",
    )


def test_one_folder_becomes_a_set_of_its_photos_as_the_persons_own(
    client: TestClient, shoot: Shoot
) -> None:
    me = sign_in(client, "admin")

    answer = client.post(ROUTE, json={"folder_ids": [shoot.folder]})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [(one["name"], one["folder_id"]) for one in body["created"]] == [("shoot", shoot.folder)]
    assert body["left"] == []
    assert body["receipt"]
    [made] = _sets(client)
    assert (made["origin"], made["created_by_kind"], made["created_by_user_id"]) == (
        "folder",
        "user",
        me,
    )
    # Pictures only, in name order, and the first one is the cover.
    items = read(
        db_path(client),
        "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? ORDER BY position",
        (made["id"],),
    )
    assert [row["asset_id"] for row in items] == shoot.pictures
    assert made["cover_asset_id"] == shoot.first


def test_a_folder_already_a_set_is_left_and_said(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    client.post(ROUTE, json={"folder_ids": [shoot.folder]})

    again = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    assert again["created"] == []
    assert again["left"] == [
        {"folder_id": shoot.folder, "name": "shoot", "why": "already", "zip": None}
    ]
    assert again["receipt"] is None
    assert len(_sets(client)) == 1


def test_several_folders_create_one_set_each_and_say_each_left_one(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    client.post(ROUTE, json={"folder_ids": [shoot.folder]})
    garden = _folder(client, shoot, "garden", ("image", "gif"))
    clips = _folder(client, shoot, "clips", ("video",))

    body = client.post(
        ROUTE, json={"folder_ids": [shoot.folder, garden, clips, "01HX0000000000000000000099"]}
    ).json()

    assert [one["name"] for one in body["created"]] == ["garden"]
    assert [(one["name"], one["why"]) for one in body["left"]] == [
        ("shoot", "already"),
        ("clips", "no_photos"),
        ("", "not_found"),
    ]
    assert sorted(str(one["name"]) for one in _sets(client)) == ["garden", "shoot"]


def test_undo_deletes_exactly_the_sets_the_press_created(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    kept = make_set(client, "kept by hand")
    garden = _folder(client, shoot, "garden", ("image",))
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder, garden]}).json()

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")

    assert undone.status_code == 200, undone.text
    assert (undone.json()["put_back"], undone.json()["of"]) == (2, 2)
    assert [one["id"] for one in _sets(client)] == [kept]
    # The pictures are files, and stay.
    assert len(read(db_path(client), "SELECT id FROM assets")) == 4


def test_undo_leaves_a_set_changed_since_and_says_so(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    garden = _folder(client, shoot, "garden", ("image",))
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder, garden]}).json()
    renamed = next(one["id"] for one in pressed["created"] if one["name"] == "garden")
    assert client.put(f"/api/photo-sets/{renamed}", json={"name": "the garden"}).status_code == 200

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert (undone["put_back"], undone["of"]) == (1, 2)
    # By the name it has now, and a link to it.
    assert (
        undone["said"] == "The Photo Set the garden was changed since, so Sift kept the Photo Set."
    )
    assert [one["id"] for one in undone["pieces"] if one["kind"] == "photo_set"] == [renamed]
    assert [one["id"] for one in _sets(client)] == [renamed]


def test_undo_names_each_set_it_kept_and_counts_one_in_a_shut_hidden(
    client: TestClient, shoot: Shoot
) -> None:
    admin = sign_in(client, "admin")
    folders = [_folder(client, shoot, name, ("image",)) for name in ("garden", "harbor", "orchard")]
    pressed = client.post(ROUTE, json={"folder_ids": folders}).json()
    ids = {one["name"]: one["id"] for one in pressed["created"]}
    for name, one in ids.items():
        changed = client.put(f"/api/photo-sets/{one}", json={"name": f"{name} two"})
        assert changed.status_code == 200, changed.text
    write(
        db_path(client),
        [
            (
                "INSERT INTO photo_set_user_state (photo_set_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 0)",
                (ids["harbor"], admin),
            )
        ],
    )

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert undone["put_back"] == 0
    assert undone["said"] == (
        "The Photo Sets garden two, orchard two and 1 more were changed since, so Sift kept the Photo Sets."
    )
    linked = [one["id"] for one in undone["pieces"] if one["kind"] == "photo_set"]
    assert linked == [ids["garden"], ids["orchard"]]
    assert "harbor" not in str(undone)


def test_undo_leaves_a_set_shared_since(client: TestClient, shoot: Shoot) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    shared = pressed["created"][0]["id"]
    grant_on_set(client, shared, guest)

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert (undone["put_back"], undone["of"]) == (0, 1)
    assert [one["id"] for one in _sets(client)] == [shared]


def test_the_sets_history_says_who_created_it_and_from_which_folder(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    made = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()["created"][0]["id"]

    events = client.get(f"/api/photo-sets/{made}/history").json()["items"]

    assert events[0]["what"] == "You created the Photo Set shoot from the folder shoot"
    assert events[0]["actor"] == "you"
    # The cover is the default one: nobody chose it, so no line says somebody did.
    assert [one["what"] for one in events[1:]] == ["You added 2 files to shoot"]


def test_the_press_reads_in_history_with_its_undo(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    made = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()

    page = client.get("/api/ledger", params={"limit": 20}).json()

    line = next(one for one in page["items"] if one["id"] == made["receipt"])
    assert "".join(piece["text"] for piece in line["pieces"]) == (
        "You created the Photo Set shoot from a folder"
    )
    assert line["receipt"] is not None


def test_a_guest_cannot_create_sets(client: TestClient, shoot: Shoot, tmp_path: Path) -> None:
    del tmp_path
    sign_in(client, "guest")

    assert client.post(ROUTE, json={"folder_ids": [shoot.folder]}).status_code == 403
    assert _sets(client) == []


def test_two_sets_created_apart_are_two_lines_in_history() -> None:
    # History folds receipts of one queue by their title, so the title names the set.
    one = by_hand._title([by_hand.Created("a", "harbour", "f1")])
    other = by_hand._title([by_hand.Created("b", "quay", "f2")])
    assert one == "Created the Photo Set harbour from a folder"
    assert one != other
    both = [by_hand.Created("a", "harbour", "f1"), by_hand.Created("b", "quay", "f2")]
    assert by_hand._title(both) == "Created 2 Photo Sets from folders"


def test_a_press_with_nothing_to_create_leaves_no_receipt_and_no_line(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    clips = _folder(client, shoot, "clips", ("video",))

    body = client.post(ROUTE, json={"folder_ids": [clips]}).json()

    assert (body["created"], body["receipt"]) == ([], None)
    assert [(one["name"], one["why"]) for one in body["left"]] == [("clips", "no_photos")]
    assert _sets(client) == []
    assert client.get("/api/ledger", params={"limit": 20}).json()["items"] == []


def test_undo_passes_over_a_set_already_deleted_by_hand(client: TestClient, shoot: Shoot) -> None:
    sign_in(client, "admin")
    garden = _folder(client, shoot, "garden", ("image",))
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder, garden]}).json()
    gone = next(one["id"] for one in pressed["created"] if one["name"] == "garden")
    assert client.delete(f"/api/photo-sets/{gone}").status_code == 204

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    # Not said as kept: there is nothing of it to keep.
    assert (undone["put_back"], undone["of"], undone["said"]) == (1, 2, None)
    assert _sets(client) == []


def _undo_offered(client: TestClient, receipt: str) -> bool:
    """Whether the press's line offers Undo, by what its button reads."""
    page = client.get("/api/ledger", params={"limit": 20}).json()
    line = next(one for one in page["items"] if one["id"] == receipt)
    return not line["receipt"]["reversed_at"] and not line["receipt"]["final"]


def test_history_offers_no_undo_once_every_set_of_the_press_is_deleted(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    garden = _folder(client, shoot, "garden", ("image",))
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder, garden]}).json()
    first, second = (one["id"] for one in pressed["created"])
    receipt = pressed["receipt"]

    assert client.delete(f"/api/photo-sets/{first}").status_code == 204
    assert _undo_offered(client, receipt), "the other set can still be taken back"
    assert client.delete(f"/api/photo-sets/{second}").status_code == 204

    assert not _undo_offered(client, receipt)
    # Pressed from a page read before the delete, it undoes nothing and says so.
    undone = client.post(f"/api/workbench/decisions/{receipt}/undo").json()
    assert (undone["undone"], undone["put_back"], undone["of"]) == (False, 0, 2)
    assert not _undo_offered(client, receipt)


def test_a_press_whose_sets_were_deleted_before_is_marked_once_and_no_other(
    client: TestClient, shoot: Shoot
) -> None:
    """A library from before a delete said so on the receipt: the step says it for it."""
    sign_in(client, "admin")
    garden = _folder(client, shoot, "garden", ("image",))
    gone = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    stands = client.post(ROUTE, json={"folder_ids": [garden]}).json()
    assert client.delete(f"/api/photo-sets/{gone['created'][0]['id']}").status_code == 204
    as_before = (
        "UPDATE workbench_decisions SET payload = json_remove(payload, '$.none_left') WHERE id = ?"
    )
    # One receipt that cannot be read stands beside them: the step passes over it.
    pier = _folder(client, shoot, "pier", ("image",))
    unread = client.post(ROUTE, json={"folder_ids": [pier]}).json()["receipt"]
    not_a_record = "UPDATE workbench_decisions SET payload = 'not a record' WHERE id = ?"
    write(db_path(client), [(as_before, (gone["receipt"],)), (not_a_record, (unread,))])
    assert _undo_offered(client, gone["receipt"])

    write(db_path(client), [(schema.NONE_LEFT_BEFORE, (by_hand.QUEUE,))])

    assert not _undo_offered(client, gone["receipt"])
    assert _undo_offered(client, stands["receipt"])


def test_undo_takes_back_the_set_still_there_and_is_then_spent(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    assert _undo_offered(client, pressed["receipt"])

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo").json()

    assert (undone["undone"], undone["put_back"], _sets(client)) == (True, 1, [])
    assert not _undo_offered(client, pressed["receipt"])


def test_a_set_whose_press_cannot_be_read_is_deleted_all_the_same(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    unread = "UPDATE workbench_decisions SET payload = 'not a record' WHERE id = ?"
    write(db_path(client), [(unread, (pressed["receipt"],))])

    assert client.delete(f"/api/photo-sets/{pressed['created'][0]['id']}").status_code == 204
    assert _sets(client) == []


def test_a_press_whose_record_cannot_be_read_keeps_its_stored_line_and_undoes_nothing(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    pressed = client.post(ROUTE, json={"folder_ids": [shoot.folder]}).json()
    write(
        db_path(client),
        [
            (
                "UPDATE workbench_decisions SET payload = 'not a record' WHERE id = ?",
                (pressed["receipt"],),
            )
        ],
    )

    page = client.get("/api/ledger", params={"limit": 20}).json()
    line = next(one for one in page["items"] if one["id"] == pressed["receipt"])
    assert "".join(piece["text"] for piece in line["pieces"]) == (
        "Created the Photo Set shoot from a folder"
    )

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")
    assert undone.status_code == 200, undone.text
    assert (undone.json()["undone"], undone.json()["put_back"]) == (False, 0)
    assert [one["id"] for one in _sets(client)] == [pressed["created"][0]["id"]]
