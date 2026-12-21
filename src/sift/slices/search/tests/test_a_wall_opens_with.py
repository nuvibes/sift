# SPDX-License-Identifier: AGPL-3.0-or-later
"""A saved filter a wall opens with: one per wall and user, kept through an update and a rename,
gone with the filter, and never set on another user's."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.slices.search import schema
from sift.slices.search.tests.conftest import World, sign_in


def _kept(client: TestClient) -> dict[str, dict[str, object]]:
    return {one["name"]: one for one in client.get("/api/search/saved").json()["items"]}


def _opens(client: TestClient) -> dict[str, object]:
    return {name: one["opens_wall"] for name, one in _kept(client).items() if one["opens_wall"]}


def _put(client: TestClient, saved_id: object, wall: str | None) -> int:
    put = client.put(f"/api/search/saved/{saved_id}/opens-with", json={"wall": wall})
    return int(put.status_code)


def test_one_saved_filter_per_wall_opens_it_and_keeps_through_an_update(
    client: TestClient,
    world: World,
) -> None:
    sign_in(client, "admin")
    for name, kind in (("Beach", "asset"), ("Sunset", "asset"), ("Women", "person")):
        client.post("/api/search/saved", json={"name": name, "query": "tags:beach", "kind": kind})
    ids = {name: one["id"] for name, one in _kept(client).items()}

    assert _put(client, ids["Beach"], "favorites") == 204
    assert _put(client, ids["Women"], "person") == 204
    assert _put(client, ids["Sunset"], "favorites") == 204
    assert _opens(client) == {"Sunset": "favorites", "Women": "person"}, "a wall opens with one"

    # Each file wall has its own: Loops takes Beach and Favorites keeps Sunset.
    assert _put(client, ids["Beach"], "loops") == 204
    assert _opens(client) == {"Sunset": "favorites", "Beach": "loops", "Women": "person"}

    # Update from current filters saves under the same name: it still opens the wall.
    client.post("/api/search/saved", json={"name": "Sunset", "query": "tags:sunset"})
    assert _kept(client)["Sunset"]["opens_wall"] == "favorites"

    assert _put(client, ids["Women"], None) == 204
    assert _opens(client) == {"Sunset": "favorites", "Beach": "loops"}


def test_a_saved_filter_opens_only_a_wall_of_its_kind(client: TestClient, world: World) -> None:
    sign_in(client, "admin")
    for name, kind in (("Beach", "asset"), ("Women", "person")):
        client.post("/api/search/saved", json={"name": name, "query": "tags:beach", "kind": kind})
    ids = {name: one["id"] for name, one in _kept(client).items()}

    assert _put(client, ids["Beach"], "person") == 422
    assert _put(client, ids["Women"], "favorites") == 422
    assert _put(client, ids["Beach"], "asset") == 422, "the kind is not a wall of files"
    assert _put(client, ids["Beach"], "anything") == 422
    assert _opens(client) == {}


def test_another_users_saved_filter_is_never_marked(
    client: TestClient,
    world: World,
) -> None:
    sign_in(client, "admin")
    client.post("/api/search/saved", json={"name": "Private", "query": "tags:beach"})
    admin_id = _kept(client)["Private"]["id"]

    sign_in(client, "guest")
    assert _put(client, admin_id, "favorites") == 404
    # A guest's own search on the same wall leaves the admin's where it was.
    client.post("/api/search/saved", json={"name": "Mine", "query": "tags:beach"})
    sign_in(client, "admin")
    assert _put(client, admin_id, "favorites") == 204
    sign_in(client, "guest")
    assert _put(client, _kept(client)["Mine"]["id"], "favorites") == 204
    sign_in(client, "admin")
    assert _kept(client)["Private"]["opens_wall"] == "favorites"


_SAVED_V12 = """
CREATE TABLE saved_searches (
  id         TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL,
  kind       TEXT NOT NULL DEFAULT 'asset',
  name       TEXT NOT NULL,
  query      TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  opens_with INTEGER NOT NULL DEFAULT 0,
  UNIQUE(user_id, kind, name)
)
"""


@pytest.mark.unit
async def test_a_library_at_version_12_keeps_a_wall_of_things_opening_and_drops_the_mark(
    tmp_path: Path,
) -> None:
    """Version 12 marked one search per kind. People still opens with its search; the mark on a
    search of files, which no wall of files ever read, opens nothing."""
    database = Database(tmp_path / "library.sqlite3", readers=1)
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute(_SAVED_V12)
            await connection.execute(
                "CREATE UNIQUE INDEX ux_saved_searches_opens_with"
                " ON saved_searches(user_id, kind) WHERE opens_with = 1"
            )
            await connection.execute(
                "INSERT INTO saved_searches (id, user_id, kind, name, query, created_at, opens_with)"
                " VALUES ('a', 'u', 'person', 'Women', 'q', 0, 1), ('b', 'u', 'asset', 'Beach',"
                " 'q', 0, 1), ('c', 'u', 'asset', 'Plain', 'q', 0, 0)"
            )
            await schema._opens_wall(connection)
            # A second run finds the step done.
            await schema._opens_wall(connection)
        rows = await database.fetch_all("SELECT id, opens_wall FROM saved_searches ORDER BY id")
        assert [tuple(row) for row in rows] == [("a", "person"), ("b", None), ("c", None)]
        columns = await database.fetch_all("SELECT name FROM pragma_table_info('saved_searches')")
        assert "opens_with" not in {row["name"] for row in columns}
        async with database.write() as connection:
            await connection.execute(
                "UPDATE saved_searches SET opens_wall = 'favorites' WHERE id = 'b'"
            )
        with pytest.raises(Exception, match="UNIQUE"):
            async with database.write() as connection:
                await connection.execute(
                    "UPDATE saved_searches SET opens_wall = 'favorites' WHERE id = 'c'"
                )
    finally:
        await database.close()
