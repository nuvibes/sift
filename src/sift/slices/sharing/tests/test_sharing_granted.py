# SPDX-License-Identifier: AGPL-3.0-or-later
"""What one User has been granted, over HTTP: made through the panel, read back by kind, and
refused to anyone but an admin."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.paging import MAX_PAGE_SIZE

from .conftest import Library, sign_in, visible_ids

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
