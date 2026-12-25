# SPDX-License-Identifier: AGPL-3.0-or-later
"""Turning a guest's sign-in off reaches the sharing mark of every kind of thing that wears one."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import changes
from sift.kernel.changes import About, ChangeBus

from .conftest import Library, Reach, sign_in

pytestmark = [pytest.mark.integration]


def _found(answer: Any, thing: str) -> dict[str, Any]:
    """The row of one thing, wherever the answer lists it."""
    rows = [answer] if "id" in answer else next(v for v in answer.values() if isinstance(v, list))
    return next(row for row in rows if row["id"] == thing)


def _turn(client: TestClient, guest: str, *, off: bool) -> None:
    answer = client.put(f"/api/auth/users/{guest}/disabled", json={"disabled": off})
    assert answer.status_code == 200, answer.text


def test_every_wall_says_it_while_the_guest_is_off_and_to_an_admin_only(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    collection = client.post("/api/collections", json={"name": "Shelf"}).json()["id"]
    loop = client.post(
        "/api/loops",
        json={"asset_id": library.first, "start_ms": 0, "end_ms": 900, "name": "Wave"},
    ).json()["id"]
    walls = {
        "/api/assets": library.first,
        f"/api/assets/{library.first}": library.first,
        "/api/loops": loop,
        "/api/library/folders": library.folder,
        "/api/library/roots": library.root,
        "/api/people": library.person,
        f"/api/people/{library.person}": library.person,
        "/api/tags": library.tag,
        f"/api/tags/{library.tag}": library.tag,
        "/api/sites": reach.network,
        f"/api/sites/{reach.network}": reach.network,
        "/api/collections": collection,
        "/api/photo-sets": reach.photo_set,
        f"/api/photo-sets/{reach.photo_set}": reach.photo_set,
    }
    for kind, thing in (
        ("folder", library.folder),
        ("person", library.person),
        ("tag", library.tag),
        ("site", reach.network),
        ("collection", collection),
        ("photo_set", reach.photo_set),
    ):
        body = {"object_type": kind, "object_id": thing, "subject_user_id": guest}
        assert client.put("/api/sharing", json={**body, "effect": "share"}).status_code == 200

    def said() -> dict[str, tuple[bool, bool]]:
        rows = {wall: _found(client.get(wall).json(), thing) for wall, thing in walls.items()}
        return {wall: (row["shared"], row["guests_off"]) for wall, row in rows.items()}

    assert said() == dict.fromkeys(walls, (True, False))
    _turn(client, guest, off=True)
    assert said() == dict.fromkeys(walls, (True, True))
    # A rename answers with the row the screen swaps in, so its mark says the same.
    for wall, thing in (
        ("people", library.person),
        ("sites", reach.network),
        ("tags", library.tag),
    ):
        renamed = client.put(f"/api/{wall}/{thing}", json={"name": "Lantern"})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["guests_off"] is True, wall
    _turn(client, guest, off=False)
    assert said() == dict.fromkeys(walls, (True, False))

    sign_in(client, "guest")
    assert _found(client.get("/api/assets").json(), library.first)["guests_off"] is False


def test_turning_sign_in_off_tells_every_admin_window_to_read_its_marks_again(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    bus = ChangeBus()
    changes.listens(bus)
    try:
        window = bus.subscribe("01HX00000000000000000WIN4")
        for off in (True, False):
            _turn(client, guest, off=off)
            assert About.LIBRARY in window.take(as_admin=True).about
    finally:
        changes.listens(None)
