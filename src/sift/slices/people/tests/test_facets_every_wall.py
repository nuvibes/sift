# SPDX-License-Identifier: AGPL-3.0-or-later
"""The columns every wall of things shares with the file wall: Rating and Favorites, each the
viewer's own; a person's Usernames; and the Nationality column searched by the codes it holds."""

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    make_username,
    share,
    sign_in,
    write,
)

_COUNTRY = "UPDATE people SET country = ? WHERE id = ?"
_OPINION = (
    "INSERT INTO person_user_state (person_id, user_id, favorite, rating, updated_at)"
    " VALUES (?, ?, ?, ?, 0)"
)
_FILED = "INSERT INTO asset_usernames (asset_id, username_id, source) VALUES (?, ?, 'manual')"
_OWNED = "UPDATE usernames SET person_id = ? WHERE id = ?"

#: Every wall of things, by the path of its counts.
WALLS = ("people", "sites", "tags", "collections", "photo-sets", "songs")
_OWN = ("rating", "fav")


def _facets(client: TestClient, noun: str, facet: str, **params: object) -> list[tuple[str, int]]:
    response = client.get(f"/api/{noun}/facets", params={"facet": facet, **params})
    assert response.status_code == 200, response.text
    return [(one["value"], one["count"]) for one in response.json()["values"]]


def test_every_wall_of_things_counts_the_viewers_own_rating_and_favorites(
    client: TestClient,
) -> None:
    """Each wall answers both columns; an empty library has nothing in either."""
    sign_in(client)
    answers = {(noun, facet): _facets(client, noun, facet) for noun in WALLS for facet in _OWN}
    assert {asked: got for asked, got in answers.items() if got} == {}


def test_rating_and_favorites_are_the_viewers_own(client: TestClient, library: Library) -> None:
    """A heart or stars another User gave are not this viewer's, and a person they may not see is
    counted under neither."""
    admin = sign_in(client)
    seen = make_person(client, "Neve Arbor")
    other = make_person(client, "Wren Halloway")
    unseen = make_person(client, "Cass Ivory")
    assign(client, [library.shared], [seen, other])
    assign(client, [library.private], [unseen])
    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    write(
        db_path(client),
        [
            (_OPINION, (seen, guest, 1, 8)),
            (_OPINION, (other, admin, 1, 4)),
            (_OPINION, (unseen, guest, 1, 8)),
        ],
    )

    assert _facets(client, "people", "fav") == [("no", 2), ("yes", 1)]
    assert _facets(client, "people", "rating") == [("none", 2), ("4", 1)]
    wall = client.get("/api/people", params={"rating": "none", "limit": "50"})
    assert sorted(one["id"] for one in wall.json()["items"]) == sorted([seen, unseen])
    sign_in(client, "guest")
    assert _facets(client, "people", "fav") == [("no", 1), ("yes", 1)]
    assert _facets(client, "people", "rating") == [("8", 1), ("none", 1)]
    wall = client.get("/api/people", params={"fav": "yes", "rating": "8", "limit": "50"})
    assert wall.status_code == 200, wall.text
    assert [one["id"] for one in wall.json()["items"]] == [seen]


def test_a_persons_usernames_count_only_where_the_guest_sees_the_username(
    client: TestClient, library: Library
) -> None:
    """Has usernames is a yes only for a username on a file this guest may see."""
    sign_in(client)
    seen = make_person(client, "Neve Arbor")
    held = make_person(client, "Wren Halloway")
    assign(client, [library.shared], [seen, held])
    shown = make_username(client, "Lumen", "neve-shown")
    hidden = make_username(client, "Lumen", "wren-hidden")
    write(
        db_path(client),
        [
            (_OWNED, (seen, shown)),
            (_OWNED, (held, hidden)),
            (_FILED, (library.shared, shown)),
            (_FILED, (library.private, hidden)),
        ],
    )
    assert _facets(client, "people", "usernames") == [("yes", 2)]
    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")

    assert _facets(client, "people", "usernames") == [("no", 1), ("yes", 1)]


def test_a_networks_usernames_count_only_where_the_guest_sees_one(
    client: TestClient, library: Library
) -> None:
    """A network the guest reaches through a Site within it is not said to have usernames when
    every username of its own is on a file the guest may not see."""
    sign_in(client)
    within = make_username(client, "Lumen Clips", "neve-shown")
    own = make_username(client, "Lumen", "lumen-hidden")
    write(
        db_path(client),
        [
            (
                "UPDATE sites SET parent_id = (SELECT id FROM sites WHERE name = 'Lumen')"
                " WHERE name = 'Lumen Clips'",
                (),
            ),
            (_FILED, (library.shared, within)),
            (_FILED, (library.private, own)),
        ],
    )
    assert _facets(client, "sites", "usernames") == [("yes", 2)]
    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")

    assert _facets(client, "sites", "usernames") == [("no", 1), ("yes", 1)]


def test_the_nationality_box_finds_a_country_by_its_codes(
    client: TestClient, library: Library
) -> None:
    """The column is asked for the codes whose names were typed; it answers only those, counted as
    the column counts them, and a guest only from the people they may see."""
    sign_in(client)
    people = [make_person(client, name) for name in ("Neve Arbor", "Wren Halloway", "Cass Ivory")]
    assign(client, [library.shared], people[:2])
    assign(client, [library.private], people[2:])
    write(
        db_path(client),
        [
            (_COUNTRY, ("ZW", people[0])),
            (_COUNTRY, ("fr", people[1])),
            (_COUNTRY, ("ZM", people[2])),
        ],
    )

    assert _facets(client, "people", "country", among=["ZW", "ZM"], limit=1) == [("ZM", 1)]
    assert _facets(client, "people", "country", among=["ZW", "ZM"]) == [("ZM", 1), ("ZW", 1)]
    assert _facets(client, "people", "country", among=["FR"]) == [("FR", 1)]
    assert _facets(client, "people", "country", among=["DE"]) == []
    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")
    assert _facets(client, "people", "country", among=["ZW", "ZM"]) == [("ZW", 1)]


def test_codes_are_taken_only_by_a_column_of_codes(client: TestClient) -> None:
    """A column whose values are not codes refuses them, and so does a list past every country."""
    sign_in(client)
    refused = client.get("/api/people/facets", params={"facet": "hair_color", "among": ["X"]})
    assert refused.status_code == 422
    too_many = [f"C{at}" for at in range(400)]
    flood = client.get("/api/people/facets", params={"facet": "country", "among": too_many})
    assert flood.status_code == 422
    both = client.get(
        "/api/people/facets", params={"facet": "country", "among": ["FR"], "match": "f"}
    )
    assert both.status_code == 422
