# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    NEVER_EXISTED,
    Library,
    grant_on,
    make_person,
    sign_in,
)


def _site(client: TestClient, name: str) -> str:
    response = client.post("/api/sites", json={"name": name, "kind": None})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _tag(client: TestClient, name: str) -> str:
    response = client.post("/api/tags", json={"name": name})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _person_row(client: TestClient, person_id: str) -> dict[str, object]:
    listed = client.get("/api/people").json()["items"]
    return next(row for row in listed if row["id"] == person_id)


def _give_a_face_cover(client: TestClient, person_id: str, asset_id: str) -> None:
    from sift.slices.people.tests.conftest import db_path, write

    write(
        db_path(client),
        [
            (
                "UPDATE people SET cover_asset_id = ?, cover_track_id = 'a-face' WHERE id = ?",
                (asset_id, person_id),
            )
        ],
    )


def test_a_person_can_be_hearted_and_the_list_says_so(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")

    answer = client.put(f"/api/people/{person}/favorite", json={"favorite": True})

    assert answer.status_code == 200, answer.text
    assert answer.json()["favorite"] is True
    assert _person_row(client, person)["favorite"] is True


def test_a_person_can_be_rated_and_unrated(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")

    client.put(f"/api/people/{person}/rating", json={"rating": 4})
    assert _person_row(client, person)["rating"] == 4

    client.put(f"/api/people/{person}/rating", json={"rating": None})
    assert _person_row(client, person)["rating"] is None


def test_zero_stars_is_not_how_a_rating_is_cleared(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")

    answer = client.put(f"/api/people/{person}/rating", json={"rating": 0})

    assert answer.status_code == 422, answer.text


def test_two_users_rate_the_same_person_independently(client: TestClient) -> None:
    sign_in(client, who="one")
    person = make_person(client, "Jane")
    client.put(f"/api/people/{person}/rating", json={"rating": 5})

    sign_in(client, who="two")
    client.put(f"/api/people/{person}/rating", json={"rating": 2})
    assert _person_row(client, person)["rating"] == 2

    sign_in(client, who="one")
    assert _person_row(client, person)["rating"] == 5, "the first opinion was overwritten"


def test_a_site_can_be_hearted_and_rated_too(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")

    assert client.put(f"/api/sites/{site}/favorite", json={"favorite": True}).is_success
    assert client.put(f"/api/sites/{site}/rating", json={"rating": 3}).is_success

    listed = client.get("/api/sites").json()["items"]
    row = next(p for p in listed if p["id"] == site)
    assert (row["favorite"], row["rating"]) == (True, 3)


def test_hearting_something_that_does_not_exist_is_a_404_rather_than_a_403(
    client: TestClient,
) -> None:
    sign_in(client)

    answer = client.put(f"/api/people/{NEVER_EXISTED}/favorite", json={"favorite": True})

    assert answer.status_code == 404


def test_a_person_can_be_pinned_and_unpinned(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")

    answer = client.put(f"/api/people/{person}/pin", json={"pinned": True})

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"pinned": True}
    assert _person_row(client, person)["pinned"] is True

    assert client.put(f"/api/people/{person}/pin", json={"pinned": False}).json() == {
        "pinned": False
    }
    assert _person_row(client, person)["pinned"] is False


def test_a_site_can_be_pinned_too(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")

    assert client.put(f"/api/sites/{site}/pin", json={"pinned": True}).json() == {"pinned": True}

    listed = client.get("/api/sites").json()["items"]
    assert next(one for one in listed if one["id"] == site)["pinned"] is True


def test_a_pin_is_one_users_opinion_and_moves_nobody_elses_wall(client: TestClient) -> None:
    sign_in(client, who="one")
    person = make_person(client, "Jane")
    client.put(f"/api/people/{person}/pin", json={"pinned": True})

    sign_in(client, who="two")
    assert _person_row(client, person)["pinned"] is False

    sign_in(client, who="one")
    assert _person_row(client, person)["pinned"] is True


def test_pinning_something_that_does_not_exist_is_a_404_rather_than_a_403(
    client: TestClient,
) -> None:
    sign_in(client)

    assert client.put(f"/api/people/{NEVER_EXISTED}/pin", json={"pinned": True}).status_code == 404
    assert client.put(f"/api/sites/{NEVER_EXISTED}/pin", json={"pinned": True}).status_code == 404


def test_a_tag_can_be_put_on_a_person_and_taken_off(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")
    tag = _tag(client, "beach")

    on = client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": True})
    assert on.status_code == 200, on.text
    assert [row["name"] for row in on.json()] == ["beach"]

    off = client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": False})
    assert off.json() == []


def test_tagging_the_same_person_twice_is_not_an_error(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")
    tag = _tag(client, "beach")

    client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": True})
    again = client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": True})

    assert again.status_code == 200
    assert len(again.json()) == 1


def test_a_guest_may_heart_a_person_but_not_tag_one(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Jane")
    tag = _tag(client, "beach")
    attributed = client.post(
        "/api/assets/people", json={"asset_ids": [library.shared], "person_ids": [person]}
    )
    assert attributed.status_code == 200, attributed.text

    guest = sign_in(client, "guest", who="two")
    grant_on(client, "person", person, guest, "share")

    hearted = client.put(f"/api/people/{person}/favorite", json={"favorite": True})
    assert hearted.status_code == 200, hearted.text

    refused = client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": True})
    assert refused.status_code == 403, refused.text


def test_a_cover_cannot_be_set_to_a_file_the_setter_may_not_see(client: TestClient) -> None:
    sign_in(client, "admin")
    person = make_person(client, "Jane")

    sign_in(client, "guest", who="two")
    refused = client.put(f"/api/people/{person}/cover", json={"asset_id": NEVER_EXISTED})

    assert refused.status_code in (403, 404)


def test_a_site_url_has_to_be_one_a_browser_can_safely_follow(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")

    refused = client.put(
        f"/api/sites/{site}/details",
        json={"notes": None, "links": ["javascript:alert(1)"]},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json() == {"detail": "A link needs to start with http:// or https://."}
    assert refused.headers["Sift-Field"] == "links"


def test_a_site_carries_its_link_and_notes(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")

    saved = client.put(
        f"/api/sites/{site}/details",
        json={"notes": "the big one", "links": ["https://instagram.com", "https://ig.example"]},
    )
    assert saved.status_code == 200, saved.text

    row = next(p for p in client.get("/api/sites").json()["items"] if p["id"] == site)
    assert row["site_url"] == "https://instagram.com"
    assert row["notes"] == "the big one"
    assert client.get(f"/api/sites/{site}").json()["site_url"] == "https://instagram.com"


def test_a_caller_still_sending_the_old_address_field_changes_nothing(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")
    client.put(f"/api/sites/{site}/details", json={"notes": None, "links": ["https://ig.example"]})

    stale = client.put(
        f"/api/sites/{site}/details", json={"site_url": "https://elsewhere.example", "notes": None}
    )

    assert stale.status_code == 200, stale.text
    row = next(p for p in client.get("/api/sites").json()["items"] if p["id"] == site)
    assert row["site_url"] == "https://ig.example"


def test_the_tags_on_a_person_read_back(client: TestClient) -> None:
    sign_in(client)
    person = make_person(client, "Jane")
    tag = _tag(client, "outfit")
    client.post(f"/api/people/{person}/tags", json={"tag_id": tag, "add": True})

    listed = client.get(f"/api/people/{person}/tags")

    assert listed.status_code == 200, listed.text
    assert [row["name"] for row in listed.json()] == ["outfit"]


def test_a_site_can_be_tagged_and_the_tags_read_back(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")
    tag = _tag(client, "photos")

    tagged = client.post(f"/api/sites/{site}/tags", json={"tag_id": tag, "add": True})

    assert tagged.status_code == 200, tagged.text
    assert [row["name"] for row in tagged.json()] == ["photos"]
    assert [row["name"] for row in client.get(f"/api/sites/{site}/tags").json()] == ["photos"]


def test_a_site_tag_can_be_taken_off_again(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")
    tag = _tag(client, "photos")
    client.post(f"/api/sites/{site}/tags", json={"tag_id": tag, "add": True})

    removed = client.post(f"/api/sites/{site}/tags", json={"tag_id": tag, "add": False})

    assert removed.status_code == 200, removed.text
    assert removed.json() == []


def test_the_tag_routes_answer_404_for_a_site_that_is_not_there(client: TestClient) -> None:
    sign_in(client)

    assert client.get(f"/api/sites/{NEVER_EXISTED}/tags").status_code == 404
    assert (
        client.post(
            f"/api/sites/{NEVER_EXISTED}/tags", json={"tag_id": NEVER_EXISTED, "add": True}
        ).status_code
        == 404
    )


def test_a_person_wears_the_cover_they_are_given(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane")

    set_to = client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared})

    assert set_to.status_code == 200, set_to.text
    assert set_to.json()["cover_asset_id"] == library.shared


def test_a_cover_can_be_taken_off_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    person = make_person(client, "Jane")
    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared})

    cleared = client.put(f"/api/people/{person}/cover", json={"asset_id": None})

    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cover_asset_id"] is None


def test_choosing_a_cover_takes_off_the_face_that_was_being_used_as_one(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    person = make_person(client, "Jane")
    _give_a_face_cover(client, person, library.shared)
    assert _person_row(client, person)["cover_track_id"] is not None

    client.put(f"/api/people/{person}/cover", json={"asset_id": library.shared})

    row = _person_row(client, person)
    assert row["cover_asset_id"] == library.shared
    assert row["cover_track_id"] is None, "the old face must not survive a new cover"


def test_covering_somebody_who_is_not_there_is_a_404(client: TestClient, library: Library) -> None:
    sign_in(client)

    missing = client.put(f"/api/people/{NEVER_EXISTED}/cover", json={"asset_id": library.shared})

    assert missing.status_code == 404


def test_a_site_wears_the_cover_it_is_given(client: TestClient, library: Library) -> None:
    sign_in(client)
    site = _site(client, "Instagram")

    set_to = client.put(f"/api/sites/{site}/cover", json={"asset_id": library.shared})

    assert set_to.status_code == 200, set_to.text
    row = next(p for p in client.get("/api/sites").json()["items"] if p["id"] == site)
    assert row["cover_asset_id"] == library.shared


def test_a_site_cover_cannot_be_a_file_the_setter_may_not_see(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    site = _site(client, "Instagram")

    sign_in(client, "guest", who="two")
    refused = client.put(f"/api/sites/{site}/cover", json={"asset_id": library.private})

    assert refused.status_code in (403, 404)


def test_covering_a_site_that_is_not_there_is_a_404(client: TestClient, library: Library) -> None:
    sign_in(client)

    missing = client.put(f"/api/sites/{NEVER_EXISTED}/cover", json={"asset_id": library.shared})

    assert missing.status_code == 404


def test_details_on_a_site_that_is_not_there_are_a_404(client: TestClient) -> None:
    sign_in(client)

    missing = client.put(f"/api/sites/{NEVER_EXISTED}/details", json={"notes": None})

    assert missing.status_code == 404


def test_a_blank_link_is_no_link_rather_than_an_empty_one(client: TestClient) -> None:
    sign_in(client)
    site = _site(client, "Instagram")
    client.put(
        f"/api/sites/{site}/details",
        json={"notes": None, "links": ["https://instagram.com"]},
    )

    cleared = client.put(f"/api/sites/{site}/details", json={"notes": None, "links": ["   "]})

    assert cleared.status_code == 200, cleared.text
    row = next(p for p in client.get("/api/sites").json()["items"] if p["id"] == site)
    assert row["site_url"] is None
