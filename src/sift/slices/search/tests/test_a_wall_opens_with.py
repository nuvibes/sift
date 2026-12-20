# SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved filter a wall opens with: one per wall and user, kept through an update and a rename,
gone with the filter, and never set on another user's."""

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.search.tests.conftest import World, sign_in


def _kept(client: TestClient) -> dict[str, dict[str, object]]:
    return {one["name"]: one for one in client.get("/api/search/saved").json()["items"]}


def test_one_saved_filter_per_wall_opens_it_and_keeps_through_an_update(
    client: TestClient,
    world: World,
) -> None:
    sign_in(client, "admin")
    for name, kind in (("Beach", "asset"), ("Sunset", "asset"), ("Women", "person")):
        client.post("/api/search/saved", json={"name": name, "query": "tags:beach", "kind": kind})
    ids = {name: str(one["id"]) for name, one in _kept(client).items()}

    for name in ("Beach", "Women", "Sunset"):
        put = client.put(f"/api/search/saved/{ids[name]}/opens-with", json={"opens_with": True})
        assert put.status_code == 204, put.text
    opening = {name for name, one in _kept(client).items() if one["opens_with"]}
    assert opening == {"Sunset", "Women"}, "a wall opens with one; another wall keeps its own"

    # Update from current filters saves under the same name: it still opens the wall.
    client.post("/api/search/saved", json={"name": "Sunset", "query": "tags:sunset"})
    assert _kept(client)["Sunset"]["opens_with"] is True

    off = client.put(f"/api/search/saved/{ids['Women']}/opens-with", json={"opens_with": False})
    assert off.status_code == 204
    assert _kept(client)["Women"]["opens_with"] is False


def test_another_users_saved_filter_is_never_marked(
    client: TestClient,
    world: World,
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Private", "query": "tags:beach"})
    admin_id = _kept(client)["Private"]["id"]

    sign_in(client, "guest")
    put = client.put(f"/api/search/saved/{admin_id}/opens-with", json={"opens_with": True})
    assert put.status_code == 404
    sign_in(client, "admin")
    assert _kept(client)["Private"]["opens_with"] is False
