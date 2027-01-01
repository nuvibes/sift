# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.tags_ratings.tests.conftest import make_tag, sign_in


def _record(client: TestClient, tag: str) -> dict[str, object]:
    held = client.get(f"/api/tags/{tag}").json()["record"]
    assert isinstance(held, dict)
    return held


def test_a_tags_record_is_written_and_read_back(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")

    answer = client.put(
        f"/api/tags/{tag}",
        json={
            "name": "beach",
            "description": "Sand, and the sea behind it.",
            "category": "Location",
            "aliases": ["seaside", "shore"],
        },
    )

    assert answer.status_code == 200
    assert answer.json()["record"]["category"] == "Location"
    held = _record(client, tag)
    assert held["description"] == "Sand, and the sea behind it."
    assert held["aliases"] == ["seaside", "shore"]


def test_a_rename_that_says_nothing_about_the_record_keeps_it(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")
    client.put(
        f"/api/tags/{tag}",
        json={"name": "beach", "description": "Sand.", "aliases": ["shore"]},
    )

    client.put(f"/api/tags/{tag}", json={"name": "seaside", "color": None})

    held = _record(client, tag)
    assert held["description"] == "Sand."
    assert held["aliases"] == ["shore"]


def test_one_field_can_be_changed_without_clearing_the_others(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")
    client.put(
        f"/api/tags/{tag}",
        json={"name": "beach", "description": "Sand.", "aliases": ["shore"]},
    )

    client.put(f"/api/tags/{tag}", json={"name": "beach", "category": "Location"})

    held = _record(client, tag)
    assert held == {"description": "Sand.", "category": "Location", "aliases": ["shore"]}


def test_an_emptied_box_is_nothing_rather_than_an_empty_string(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")
    client.put(f"/api/tags/{tag}", json={"name": "beach", "description": "Sand."})

    client.put(f"/api/tags/{tag}", json={"name": "beach", "description": "  "})

    assert _record(client, tag) == {}


def test_other_names_are_replaced_whole(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")
    client.put(f"/api/tags/{tag}", json={"name": "beach", "aliases": ["shore"]})

    client.put(f"/api/tags/{tag}", json={"name": "beach", "aliases": ["seaside"]})

    assert _record(client, tag)["aliases"] == ["seaside"]


def test_two_spellings_of_one_other_name_are_one(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")

    client.put(f"/api/tags/{tag}", json={"name": "beach", "aliases": ["Shore", "shore"]})

    assert _record(client, tag)["aliases"] == ["Shore"]


def test_an_alias_that_is_only_spaces_is_not_stored_as_one(client: TestClient) -> None:
    sign_in(client)
    tag = make_tag(client, "beach")

    client.put(
        f"/api/tags/{tag}",
        json={
            "name": "beach",
            "description": None,
            "category": None,
            "aliases": ["seaside", "   ", ""],
        },
    )

    assert _record(client, tag)["aliases"] == ["seaside"]
