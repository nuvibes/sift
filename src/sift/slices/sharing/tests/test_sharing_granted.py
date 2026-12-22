# SPDX-License-Identifier: AGPL-3.0-or-later
"""What one User has been granted, over HTTP: made through the panel, read back by kind, and
refused to anyone but an admin."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.paging import MAX_PAGE_SIZE
from sift.testing.auth import TEST_PIN, give_pin
from sift.testing.library import hidden_row

from .conftest import Library, db_path, sign_in, visible_ids, write

pytestmark = [pytest.mark.integration]


def _granted_for(client: TestClient, library: Library) -> str:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    for kind, thing, effect in (
        ("person", library.person, "share"),
        ("folder", library.folder, "restrict"),
        ("item", library.second, "share"),
    ):
        body = {"object_type": kind, "object_id": thing, "subject_user_id": guest, "effect": effect}
        assert client.put("/api/sharing", json=body).status_code == 200
    return guest


def test_an_admin_reads_a_guests_grants_by_kind(client: TestClient, library: Library) -> None:
    guest = _granted_for(client, library)

    summary = client.get("/api/sharing/granted", params={"user": guest})

    assert summary.status_code == 200, summary.text
    body = summary.json()
    assert body["role"] == "guest"
    assert {(one["kind"], one["shared"], one["restricted"]) for one in body["kinds"]} == {
        ("person", 1, 0),
        ("folder", 0, 1),
        ("item", 1, 0),
    }
    # The folder's restrict takes both clips, whatever else was shared.
    assert body["files"] == 0

    page = client.get(
        "/api/sharing/granted/things",
        params={"user": guest, "kind": "folder", "effect": "restrict"},
    )
    assert page.status_code == 200
    (folder,) = page.json()["items"]
    assert (folder["id"], folder["name"], folder["place"]) == (
        library.folder,
        "clips",
        library.folder,
    )

    sign_in(client, "guest")
    assert visible_ids(client) == []


def test_a_guest_is_refused_even_about_themselves(client: TestClient, library: Library) -> None:
    guest = _granted_for(client, library)
    sign_in(client, "guest")

    assert client.get("/api/sharing/granted", params={"user": guest}).status_code == 403
    things = client.get(
        "/api/sharing/granted/things",
        params={"user": guest, "kind": "person", "effect": "share"},
    )
    assert things.status_code == 403


def test_nobody_is_not_found_and_a_page_is_bounded(client: TestClient, library: Library) -> None:
    guest = _granted_for(client, library)

    assert client.get("/api/sharing/granted", params={"user": "nobody"}).status_code == 404
    too_many = client.get(
        "/api/sharing/granted/things",
        params={"user": guest, "kind": "person", "effect": "share", "limit": MAX_PAGE_SIZE + 1},
    )
    assert too_many.status_code == 422


def _shared_things(client: TestClient, guest: str, kind: str) -> list[dict[str, Any]]:
    page = client.get(
        "/api/sharing/granted/things", params={"user": guest, "kind": kind, "effect": "share"}
    )
    assert page.status_code == 200, page.text
    return list(page.json()["items"])


def _share_and_hide(client: TestClient, library: Library, kind: str) -> tuple[str, str]:
    """A guest shared one thing of this kind, which the admin asking then hid; the guest, the thing."""
    guest = sign_in(client, "guest")
    admin = sign_in(client, "admin")
    thing = library.first if kind == "item" else library.folder
    body = {"object_type": kind, "object_id": thing, "subject_user_id": guest, "effect": "share"}
    assert client.put("/api/sharing", json=body).status_code == 200
    (before,) = _shared_things(client, guest, kind)
    assert before["id"] == thing
    assert before["name"]
    write(db_path(client), [hidden_row("asset" if kind == "item" else kind, thing, admin)])
    return guest, thing


@pytest.mark.parametrize("kind", ["folder", "item"])
def test_a_thing_in_the_admins_locked_hidden_is_listed_with_no_name_and_no_way_to_it(
    client: TestClient, library: Library, kind: str
) -> None:
    guest, _thing = _share_and_hide(client, library, kind)

    (one,) = _shared_things(client, guest, kind)

    assert (one["id"], one["name"], one["within"], one["place"]) == (None, None, None, None)
    # What the guest can see of it is the guest's own figure, and stays said.
    assert one["files"] == (2 if kind == "folder" else 1)
    kinds = client.get("/api/sharing/granted", params={"user": guest}).json()["kinds"]
    assert [(each["kind"], each["shared"]) for each in kinds] == [(kind, 1)]


@pytest.mark.parametrize("kind", ["folder", "item"])
def test_the_same_thing_is_named_once_the_admins_hidden_is_open(
    client: TestClient, library: Library, kind: str
) -> None:
    guest, thing = _share_and_hide(client, library, kind)
    give_pin(db_path(client), sign_in(client, "admin"))
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    (one,) = _shared_things(client, guest, kind)

    assert one["id"] == thing
    assert one["name"]
