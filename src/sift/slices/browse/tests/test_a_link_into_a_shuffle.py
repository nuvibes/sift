# SPDX-License-Identifier: AGPL-3.0-or-later
"""A link to a file in a shuffled Browse opens at that file's place in the shuffle it was read in."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.browse.tests.conftest import (
    _INSERT_ASSET,
    _INSERT_LOCATION,
    Library,
    db_path,
    sign_in,
    write,
)

pytestmark = pytest.mark.integration


def test_a_link_into_a_shuffle_opens_at_that_files_place_in_it(
    client: TestClient, library: Library
) -> None:
    more: list[tuple[str, tuple[object, ...]]] = []
    for name in ("one", "two", "three", "four", "five", "six"):
        asset_id = new_id()
        place = (new_id(), asset_id, library.root, library.folder, f"clips/{name}.mp4", name, 0, 0)
        more.append((_INSERT_ASSET, (asset_id, f"digest-{name}", f"{name}.mp4", 0)))
        more.append((_INSERT_LOCATION, place))
    write(db_path(client), more)
    sign_in(client, "admin")
    shuffle = {"sort": "random", "seed": 7}
    whole = client.get("/api/assets", params={**shuffle, "limit": 50}).json()
    shuffled = [item["id"] for item in whole["items"]]
    assert len(shuffled) == 8
    walk = {**shuffle, "shuffle_width": whole["shuffle_width"], "limit": 1}

    for place, asset_id in enumerate(shuffled):
        page = client.get("/api/assets", params={**walk, "from": asset_id}).json()

        assert page["offset"] == place
        assert [item["id"] for item in page["items"]] == [asset_id]
