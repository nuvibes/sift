# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.photo_sets.tests.conftest import grant_on_set, make_set, sign_in


def test_the_sets_wall_counts_what_has_been_shared(client: TestClient) -> None:
    sign_in(client)
    shared = make_set(client, "A shoot")
    make_set(client, "Another shoot")
    guest = sign_in(client, role="guest", who="two")
    sign_in(client)
    grant_on_set(client, shared, guest)

    response = client.get("/api/photo-sets/facets", params={"facet": "sharing"})

    assert response.status_code == 200, response.text
    assert response.json()["values"] == [{"value": "shared", "count": 1, "label": None}]


def test_the_sharing_facet_does_not_exist_for_anybody_but_an_admin(client: TestClient) -> None:
    sign_in(client, role="guest")

    response = client.get("/api/photo-sets/facets", params={"facet": "sharing"})

    assert response.status_code == 422, response.text
