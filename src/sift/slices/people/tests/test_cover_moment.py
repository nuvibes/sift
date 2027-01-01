# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from sift.kernel import wiring
from sift.slices.people.tests.conftest import Library, db_path, make_person, read, sign_in


class _Asked:
    def __init__(self) -> None:
        self.wanted: list[tuple[str, int]] = []

    async def wants_still(self, asset_id: str, at_ms: int) -> None:
        self.wanted.append((asset_id, at_ms))


@pytest.fixture
def asked(app: FastAPI) -> _Asked:
    seam = _Asked()
    wiring.provide(app, wiring.STILLS, seam)
    return seam


def _cover_row(client: TestClient, person: str) -> dict[str, Any]:
    rows = read(
        db_path(client),
        "SELECT cover_asset_id, cover_at_ms FROM people WHERE id = ?",
        (person,),
    )
    return dict(rows[0])


def test_the_moment_is_stored_beside_the_file(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")

    answer = client.put(
        f"/api/people/{person}/cover",
        json={"asset_id": library.shared, "at_ms": 61_500},
    )

    assert answer.status_code == 200
    assert _cover_row(client, person) == {
        "cover_asset_id": library.shared,
        "cover_at_ms": 61_500,
    }


def test_choosing_a_different_file_does_not_leave_the_old_moment_behind(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")
    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared, "at_ms": 61_500})

    client.put(f"/api/people/{person}/cover", json={"asset_id": library.private})

    assert _cover_row(client, person) == {"cover_asset_id": library.private, "cover_at_ms": None}


def test_clearing_the_cover_clears_the_moment(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")
    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared, "at_ms": 1_000})

    client.put(f"/api/people/{person}/cover", json={"asset_id": None})

    assert _cover_row(client, person) == {"cover_asset_id": None, "cover_at_ms": None}


def test_a_moment_asks_for_its_picture(client: TestClient, library: Library, asked: _Asked) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")

    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared, "at_ms": 61_500})

    assert asked.wanted == [(library.shared, 61_500)]


def test_a_cover_with_no_moment_asks_for_nothing(
    client: TestClient, library: Library, asked: _Asked
) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")

    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared})

    assert asked.wanted == []


def test_a_negative_moment_is_refused(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")

    answer = client.put(
        f"/api/people/{person}/cover", json={"asset_id": library.shared, "at_ms": -1}
    )

    assert answer.status_code == 422


def test_the_cover_is_read_at_its_own_address(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")
    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared, "at_ms": 61_500})

    answer = client.get(f"/api/people/{person}/cover")

    assert answer.status_code == 404


def test_a_moment_cannot_be_asked_for_in_an_address(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Somebody")
    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared})

    with_moment = client.get(f"/api/people/{person}/cover", params={"at_ms": 61_500})
    without = client.get(f"/api/people/{person}/cover")

    assert with_moment.status_code == without.status_code
