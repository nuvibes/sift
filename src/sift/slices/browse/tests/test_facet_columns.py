# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several columns in one request: each is the answer the one-column form gives, for every user
and filter, and the columns that group the files a filter keeps are read in one walk."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import AssetFilter, Repository, Where
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write
from sift.slices.search.filter_fields import MAX_TERMS
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.integration

_ASKED = ("tags", "people", "in", "rating", "media", "orientation", "fav", "folder")


def _dress(client: TestClient, library: Library) -> None:
    """Tags, a person, a rating and a heart on the two files, so every kind of column has rows."""
    tag, person = new_id(), new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO tags (id, name, created_at) VALUES (?, 'beach', 0)", (tag,)),
            (
                "INSERT INTO people (id, name, created_at) VALUES (?, 'Juno Marsh', 0)",
                (person,),
            ),
            ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (library.shared, tag)),
            ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (library.private, tag)),
            (
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (library.shared, person),
            ),
            ("UPDATE assets SET width = 1920, height = 1080 WHERE id = ?", (library.shared,)),
        ],
    )


def _one(client: TestClient, facet: str, query: dict[str, str]) -> dict[str, Any]:
    answer = client.get("/api/assets/facets", params={"facet": facet, **query})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _many(client: TestClient, facets: list[str], query: dict[str, str]) -> list[dict[str, Any]]:
    params: list[tuple[str, str]] = [("facet", one) for one in facets] + list(query.items())
    answer = client.get("/api/assets/facets/columns", params=params)
    assert answer.status_code == 200, answer.text
    return list(answer.json()["columns"])


_QUERIES: tuple[dict[str, str], ...] = (
    {},
    {"q": "tags:beach"},
    {"q": "orientation:landscape"},
    {"q": "media:video"},
    {"q": "people:any"},
    {"q": "tags:beach orientation:landscape", "limit": "1"},
    {"hidden": "true"},
)


def test_each_column_is_the_one_column_answer(client: TestClient, library: Library) -> None:
    _dress(client, library)
    admin = sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, rating, favorite, updated_at)"
                " VALUES (?, ?, ?, ?, 0)",
                (asset_id, admin, rating, rating % 2),
            )
            for asset_id, rating in ((library.shared, 7), (library.private, 4))
        ],
    )
    for role in ("admin", "guest"):
        guest = sign_in(client, "guest")
        sign_in(client, "admin")
        share(client, library.shared, guest)
        sign_in(client, role)
        for query in _QUERIES:
            many = _many(client, list(_ASKED), query)
            ones = {}
            for facet in _ASKED:
                one = _one(client, facet, query)
                ones[one["facet"]] = one
            assert [column["facet"] for column in many] == list(dict.fromkeys(ones))
            for column in many:
                assert column == ones[column["facet"]], (role, query, column["facet"])


#: The five the panel shows whose names a file is filed under, and as many as one request names.
_FIVE = ("tags", "people", "sites", "collections", "photo_sets")
_SIXTEEN = (
    *_FIVE,
    *("usernames", "songs", "in", "media", "filetype", "resolution"),
    *("duration", "size", "orientation", "fav", "viewed"),
)


@pytest.mark.parametrize(("columns", "tags"), [(_FIVE, 7), (_FIVE, MAX_TERMS), (_SIXTEEN, 3)])
def test_the_panel_answers_under_many_tags(
    client: TestClient, library: Library, columns: tuple[str, ...], tags: int
) -> None:
    """A file carrying every tag filtered by is counted in each column, for an admin and a guest,
    up to the most filters one query may carry."""
    names = [f"tag{n}" for n in range(tags)]
    _dress(client, library)
    rows: list[tuple[str, tuple[Any, ...]]] = []
    for name in names:
        tag = new_id()
        rows.append(("INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag, name)))
        filed = "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)"
        rows.append((filed, (library.shared, tag)))
    write(db_path(client), rows)
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    query = {"q": " ".join(f"tags:{name}" for name in names), "limit": "200"}
    for role in ("admin", "guest"):
        sign_in(client, role)
        many = {one["facet"]: one["values"] for one in _many(client, list(columns), query)}
        counted = {one["value"]: one["count"] for one in many["tags"]}
        assert {name: counted.get(name) for name in names} == dict.fromkeys(names, 1), role
        assert [one["label"] for one in many["people"] if one["label"]] == ["Juno Marsh"], role


def test_a_repeated_column_is_answered_once_and_a_refused_one_refuses_all(
    client: TestClient, library: Library
) -> None:
    _dress(client, library)
    sign_in(client, "admin")
    assert [one["facet"] for one in _many(client, ["tags", "tags", "folder"], {})] == ["tags", "in"]
    refused = client.get("/api/assets/facets/columns", params=[("facet", "tags"), ("facet", "x")])
    assert refused.status_code == 422
    assert "'x'" in refused.text
    assert client.get("/api/assets/facets/columns").status_code == 422
    sign_in(client, "guest")
    shared = client.get("/api/assets/facets/columns", params=[("facet", "sharing")])
    assert shared.status_code == 422


async def test_the_walking_columns_of_one_filter_read_one_walk(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under a filter no stored count answers, every column groups the files it keeps: one
    statement reads them all, and no column walks on its own."""
    await temp_db.execute("UPDATE assets SET width = 20, height = 10")
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, favorite, updated_at) VALUES (?, ?, 1, 0)",
        (world.solo, actors.admin.id),
    )
    statements: list[str] = []
    fetch_all, fetch_held = temp_db.fetch_all, temp_db.fetch_held

    async def counted(sql: Any, *args: Any, **kwargs: Any) -> Any:
        statements.append(str(getattr(sql, "sql", sql)))
        return await fetch_all(sql, *args, **kwargs)

    async def held_once(held: Any, params: Any) -> Any:
        statements.append(held.sql)
        return await fetch_held(held, params)

    landscape = AssetFilter(where=Where("orientation", ("landscape",)))
    # Not `rating`: it reads the files this user rated, a filter of its own (`_ONLY_MARKED`).
    wanted = ["tags", "people", "in", "orientation", "fav"]
    alone = {
        facet: await access.facet_counts(actors.admin, facet, asset_filter=landscape)
        for facet in wanted
    }
    monkeypatch.setattr(temp_db, "fetch_all", counted)
    monkeypatch.setattr(temp_db, "fetch_held", held_once)
    together = await access.facet_columns(actors.admin, wanted, asset_filter=landscape)
    assert together == alone
    assert all(alone[facet] for facet in wanted), alone
    # Every column, its Has row and the total, from the one statement; none walks on its own.
    grouped = [sql for sql in statements if "facet_value" in sql or "total_count" in sql]
    assert len(grouped) == 1 and "kept(id," in grouped[0], grouped
