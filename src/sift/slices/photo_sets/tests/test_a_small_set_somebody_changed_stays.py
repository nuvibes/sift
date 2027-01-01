# SPDX-License-Identifier: AGPL-3.0-or-later
from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.kernel.photo_sets import MIN_PICTURES
from sift.slices.photo_sets.tests.conftest import Shoot, db_path, edit_items, sign_in, write
from sift.slices.photo_sets.tests.test_derive import put
from sift.slices.photo_sets.tests.test_jobs import _a_set, _ids, _run

Touch = Callable[[TestClient, str, str], None]


def _renamed(client: TestClient, set_id: str, _picture: str) -> None:
    assert client.put(f"/api/photo-sets/{set_id}", json={"name": "The coast"}).is_success


def _noted(client: TestClient, set_id: str, _picture: str) -> None:
    sent = {"notes": "Taken in May"}
    assert client.put(f"/api/photo-sets/{set_id}/notes", json=sent).is_success


def _covered(client: TestClient, set_id: str, picture: str) -> None:
    sent = {"asset_id": picture}
    assert client.put(f"/api/photo-sets/{set_id}/cover", json=sent).is_success


def _tagged(client: TestClient, set_id: str, _picture: str) -> None:
    tag_id = new_id()
    write(
        db_path(client),
        [("INSERT INTO tags (id, name, created_at) VALUES (?, 'coast', 0)", (tag_id,))],
    )
    sent = {"tag_id": tag_id, "add": True}
    assert client.post(f"/api/photo-sets/{set_id}/tags", json=sent).is_success


def _favorited(client: TestClient, set_id: str, _picture: str) -> None:
    assert client.put(f"/api/photo-sets/{set_id}/favorite", json={"favorite": True}).is_success


def _rated(client: TestClient, set_id: str, _picture: str) -> None:
    assert client.put(f"/api/photo-sets/{set_id}/rating", json={"rating": 8}).is_success


def _pinned(client: TestClient, set_id: str, _picture: str) -> None:
    assert client.put(f"/api/photo-sets/{set_id}/pin", json={"pinned": True}).is_success


def _hidden(client: TestClient, set_id: str, _picture: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO photo_set_user_state (photo_set_id, user_id, hidden, updated_at)"
                " SELECT ?, id, 1, 0 FROM users",
                (set_id,),
            )
        ],
    )


def _shared(client: TestClient, set_id: str, _picture: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO acl_grants"
                " (id, object_type, object_id, subject_user_id, effect, created_at)"
                " SELECT ?, 'photo_set', ?, id, 'share', 0 FROM users LIMIT 1",
                (new_id(), set_id),
            )
        ],
    )


def _shared_with_a_group(client: TestClient, set_id: str, _picture: str) -> None:
    group_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO acl_groups (id, name, name_folded, created_at)"
                " VALUES (?, 'Family', 'family', 0)",
                (group_id,),
            ),
            (
                "INSERT INTO acl_group_grants"
                " (group_id, object_type, object_id, effect, created_at, made)"
                " VALUES (?, 'photo_set', ?, 'share', 0, ?)",
                (group_id, set_id, new_id()),
            ),
        ],
    )


def _cut_down(client: TestClient, set_id: str, picture: str) -> None:
    assert edit_items(client, set_id, [picture], remove=True).is_success


@pytest.mark.parametrize(
    "touch",
    [
        _renamed,
        _noted,
        _covered,
        _tagged,
        _favorited,
        _rated,
        _pinned,
        _hidden,
        _shared,
        _shared_with_a_group,
        _cut_down,
    ],
)
def test_a_small_set_somebody_changed_stays(client: TestClient, shoot: Shoot, touch: Touch) -> None:
    sign_in(client)
    pictures = [put(client, shoot, f"{index:03}.jpg", "image") for index in range(3)]
    changed = _a_set(client, origin="filename", pictures=pictures)
    untouched = _a_set(client, origin="filename", pictures=pictures)
    assert len(pictures) < MIN_PICTURES

    touch(client, changed, pictures[0])
    _run(client)

    assert changed in _ids(client)
    assert untouched not in _ids(client)


def test_a_heart_taken_away_again_is_no_change(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    small = _a_set(client, origin="filename", pictures=[put(client, shoot, "000.jpg", "image")])
    _favorited(client, small, "")
    assert client.put(f"/api/photo-sets/{small}/favorite", json={"favorite": False}).is_success

    _run(client)

    assert small not in _ids(client)


def test_a_cover_sift_chose_keeps_no_small_set(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    picture = put(client, shoot, "000.jpg", "image")
    small = _a_set(client, origin="folder", pictures=[picture])
    write(
        db_path(client),
        [
            (
                "UPDATE photo_sets SET cover_asset_id = ?, cover_by_default = NULL WHERE id = ?",
                (picture, small),
            )
        ],
    )

    _run(client)

    assert small not in _ids(client)
