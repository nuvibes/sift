# SPDX-License-Identifier: AGPL-3.0-or-later
"""A wall's facet columns narrow by exactly what its page narrows by: on a Username's wall every
count is the number of that wall's own files with the value, for an admin with the vault shut and
open and for a guest."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.ids import new_id
from sift.slices.auth import current_viewer
from sift.slices.browse.tests.conftest import (
    _INSERT_ASSET,
    _INSERT_LOCATION,
    Library,
    db_path,
    share,
    sign_in,
    write,
)
from sift.testing.auth import hide_for_caller

pytestmark = pytest.mark.integration

_ASKED = ("media", "tags", "orientation", "resolution", "duration", "size", "fav")


def _dress(client: TestClient, library: Library) -> tuple[str, str]:
    """A third file; a tag on every file; a Username on the shared file and the third. Returns the
    Username and the third file."""
    third, tag, site, username = new_id(), new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (_INSERT_ASSET, (third, "digest-third", "third.mp4", 0)),
            (
                _INSERT_LOCATION,
                (new_id(), third, library.root, library.folder, "clips/third.mp4", "t.mp4", 0, 0),
            ),
            ("UPDATE assets SET width = 640, height = 900 WHERE id = ?", (third,)),
            ("INSERT INTO tags (id, name, created_at) VALUES (?, 'quay', 0)", (tag,)),
            ("INSERT INTO sites (id, name, created_at) VALUES (?, 'Harbourcast', 0)", (site,)),
            (
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, 'tidewater', 0)",
                (username, site),
            ),
            *(
                ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (one, tag))
                for one in (library.shared, library.private, third)
            ),
            *(
                (
                    "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                    (one, username),
                )
                for one in (library.shared, third)
            ),
        ],
    )
    return username, third


def _columns(client: TestClient, query: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    params = [("facet", one) for one in _ASKED] + list(query.items())
    answer = client.get("/api/assets/facets/columns", params=params)
    assert answer.status_code == 200, answer.text
    return {column["facet"]: column["values"] for column in answer.json()["columns"]}


def _wall_total(client: TestClient, query: dict[str, str]) -> int:
    answer = client.get("/api/assets", params={**query, "limit": "200"})
    assert answer.status_code == 200, answer.text
    return int(answer.json()["total"])


def _agrees_with_the_wall(client: TestClient, username: str) -> None:
    """Each column's every count is the wall's own total under that value, and the one-column
    form and the random draw narrow the same way."""
    wall = {"username": username}
    columns = _columns(client, wall)
    for facet, values in columns.items():
        for value in values:
            picked = {**wall, "q": f'{facet}:"{value["value"]}"'}
            assert value["count"] == _wall_total(client, picked), (facet, value)
        one = client.get("/api/assets/facets", params={"facet": facet, **wall})
        assert one.json()["values"] == values, facet
    media = sum(value["count"] for value in columns["media"])
    assert media == _wall_total(client, wall)
    if media:
        drawn = client.get("/api/assets/random", params=wall)
        assert drawn.status_code == 200, drawn.text
        tagged = client.get("/api/assets", params={**wall, "limit": "200"}).json()["items"]
        assert drawn.json()["id"] in {item["id"] for item in tagged}


def test_a_username_walls_columns_count_that_walls_files(
    client: TestClient, library: Library
) -> None:
    username, third = _dress(client, library)
    admin = sign_in(client, "admin")
    hide_for_caller(client, "asset", third)
    whole = _columns(client, {})
    _agrees_with_the_wall(client, username)
    narrowed = _columns(client, {"username": username})
    assert narrowed["tags"][0]["count"] == 1 < whole["tags"][0]["count"]

    def unlocked() -> Viewer:
        return Viewer(id=admin, role=Role.ADMIN, show_hidden=True)

    client.app.dependency_overrides[current_viewer] = unlocked  # type: ignore[attr-defined]
    try:
        _agrees_with_the_wall(client, username)
        assert _columns(client, {"username": username})["tags"][0]["count"] == 2
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    for one in (library.shared, library.private):
        share(client, one, guest)
    sign_in(client, "guest")
    _agrees_with_the_wall(client, username)
    assert _columns(client, {"username": username})["tags"][0]["count"] == 1
