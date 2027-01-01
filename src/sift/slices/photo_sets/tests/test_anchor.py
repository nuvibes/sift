# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.photo_sets.tests.conftest import Shoot, edit_items, make_set, sign_in


def test_the_anchor_inside_a_photo_set_is_in_the_sets_order(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client)
    set_id = make_set(client, "Beach shoot")
    edit_items(client, set_id, [shoot.second, shoot.first])

    first = client.get("/api/assets", params={"photo_set": set_id, "from": shoot.second}).json()
    second = client.get("/api/assets", params={"photo_set": set_id, "from": shoot.first}).json()

    assert first["offset"] == 0
    assert second["offset"] == 1
