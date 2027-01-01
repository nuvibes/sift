# SPDX-License-Identifier: AGPL-3.0-or-later
"""`collections:none` and the other presence filters tell a guest nothing they are not shown.

A file is counted as in a Collection only where the guest is shown that Collection. Another guest's
own Collection is shown to that guest alone, so filing a file both guests see into one moves
nothing the first guest can ask; and a Collection closed to a guest closes its files with it."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.testing.authz import booted
from sift.testing.library import write_rows
from tests.gates.test_a_guest_is_told_no_name_off_what_was_not_shared import (
    COLLECTION,
    LONELY,
    SHARED,
    Library,
    _seed,
)

pytestmark = pytest.mark.integration

_WALLS = {
    "collections": "/api/collections",
    "tags": "/api/tags",
    "people": "/api/people",
    "photo_sets": "/api/photo-sets",
    "songs": "/api/songs",
    "sites": "/api/sites",
}


@pytest.fixture
def library(tmp_path: Path) -> Iterator[Library]:
    with booted(tmp_path, _seed) as client:
        yield Library(client)


def _files(client: TestClient, asked: str) -> list[str]:
    answer = client.get("/api/assets", params={"q": asked})
    assert answer.status_code == 200, answer.text
    return sorted(item["id"] for item in answer.json()["items"])


def _column(client: TestClient, facet: str) -> list[tuple[str, int]]:
    answer = client.get("/api/assets/facets", params={"facet": facet})
    assert answer.status_code == 200, answer.text
    return [(row["value"], row["count"]) for row in answer.json()["values"]]


def _everything_asked(client: TestClient) -> dict[str, Any]:
    """Every answer a presence word can give this viewer, and each wall's names beside it."""
    told: dict[str, Any] = {}
    for dimension, wall in _WALLS.items():
        told[f"{dimension}:none"] = _files(client, f"{dimension}:none")
        told[f"{dimension}:any"] = _files(client, f"{dimension}:any")
        told[f"{dimension} column"] = _column(client, dimension)
        told[wall] = [row["name"] for row in client.get(wall).json()["items"]]
    return told


def test_another_guests_own_collection_moves_nothing_a_guest_can_ask(
    library: Library,
) -> None:
    """The attack: a guest asks `collections:none` to learn whether a file they see is in a
    Collection they are not shown. The other guest files that file in one of their own."""
    before = _everything_asked(library.guest)
    assert before["collections:none"] == [LONELY]
    assert before["collections:any"] == [SHARED]
    assert before["/api/collections"] == ["opencollection"]

    made = library.other.post("/api/collections", json={"name": "the other guest's own"})
    assert made.status_code == 201, made.text
    filed = library.other.post(
        f"/api/collections/{made.json()['id']}/items", json={"asset_ids": [LONELY]}
    )
    assert filed.json()["changed"] == 1
    # The other guest's own wall and filter do count it: the write happened.
    assert "the other guest's own" in _everything_asked(library.other)["/api/collections"]

    assert _everything_asked(library.guest) == before


def test_a_collection_closed_to_a_guest_closes_its_files_so_none_is_left_to_count(
    library: Library,
) -> None:
    with sqlite3.connect(
        library.db_path
    ) as connection:  # nosemgrep: sift-no-database-driver-outside-kernel
        (guest_id,) = connection.execute(
            "SELECT id FROM users WHERE username = 'zz-first'"
        ).fetchone()
    write_rows(
        library.db_path,
        [
            (
                "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
                " created_at) VALUES (?, 'collection', ?, ?, 'restrict', 0)",
                ("01HXQRC" + guest_id[7:], COLLECTION, guest_id),
            )
        ],
    )

    told = _everything_asked(library.guest)

    assert told["/api/collections"] == []
    assert SHARED not in _files(library.guest, "")
    assert told["collections:any"] == []
    assert SHARED not in told["collections:none"]
