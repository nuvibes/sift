# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    make_username,
    read,
    share,
    sign_in,
    write,
)

_HAIR = "UPDATE people SET hair_color = ? WHERE id = ?"
_COUNTRY = "UPDATE people SET country = ? WHERE id = ?"


def _facets(client: TestClient, noun: str, facet: str, **params: str) -> list[dict[str, object]]:
    response = client.get(f"/api/{noun}/facets", params={"facet": facet, **params})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["facet"] == facet
    return list(body["values"])


def test_the_people_wall_counts_people_and_not_their_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    first = make_person(client, "Neve Arbor")
    second = make_person(client, "Wren Halloway")
    third = make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (_HAIR, ("BLONDE", first)),
            (_HAIR, ("blonde", second)),
            (_HAIR, ("RED", third)),
        ],
    )
    assign(client, [library.shared, library.private], [first])
    assign(client, [library.shared], [second, third])

    counted = _facets(client, "people", "hair_color")

    assert [(one["value"], one["count"]) for one in counted] == [("BLONDE", 2), ("RED", 1)]
    assert all(one["label"] is None for one in counted)


def test_a_person_the_vault_is_holding_is_not_counted(client: TestClient) -> None:
    sign_in(client)
    seen = make_person(client, "Neve Arbor")
    hidden = make_person(client, "Wren Halloway", vault=True)
    write(db_path(client), [(_HAIR, ("RED", seen)), (_HAIR, ("RED", hidden))])

    assert _facets(client, "people", "hair_color") == [{"value": "RED", "count": 1, "label": None}]


def test_the_wall_narrows_by_two_keys_and_by_a_repeated_one(client: TestClient) -> None:
    sign_in(client)
    both = make_person(client, "Neve Arbor")
    other_hair = make_person(client, "Wren Halloway")
    other_country = make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (_HAIR, ("BLONDE", both)),
            (_COUNTRY, ("US", both)),
            (_HAIR, ("RED", other_hair)),
            (_COUNTRY, ("US", other_hair)),
            (_HAIR, ("BLONDE", other_country)),
            (_COUNTRY, ("DE", other_country)),
        ],
    )

    response = client.get("/api/people?hair_color=BLONDE&hair_color=RED&country=us")

    assert response.status_code == 200, response.text
    body = response.json()
    assert {one["id"] for one in body["items"]} == {both, other_hair}
    assert body["total"] == 2

    assert _facets(client, "people", "hair_color", hair_color="BLONDE", country="us") == [
        {"value": "BLONDE", "count": 1, "label": None}
    ]


def test_a_from_link_into_a_narrowed_wall_lands_on_its_own_row(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    red = make_person(client, "Cass Ivory")
    first = make_person(client, "Neve Arbor")
    wanted = make_person(client, "Wren Halloway")
    write(
        db_path(client),
        [(_HAIR, ("RED", red)), (_HAIR, ("BLONDE", first)), (_HAIR, ("BLONDE", wanted))],
    )

    whole = client.get("/api/people", params={"sort": "name_az", "from": wanted})
    narrowed = client.get(
        "/api/people", params={"sort": "name_az", "hair_color": "BLONDE", "from": wanted}
    )

    assert whole.status_code == 200, whole.text
    assert narrowed.status_code == 200, narrowed.text
    assert whole.json()["offset"] == 2, "the check needs her further down the whole wall"
    assert narrowed.json()["offset"] == 1
    assert narrowed.json()["items"][0]["id"] == wanted

    assign(client, [library.shared], [first, wanted])
    assign(client, [library.private], [red])
    seen_with = client.get(
        "/api/people", params={"sort": "name_az", "with_person": first, "from": wanted}
    )
    assert seen_with.status_code == 200, seen_with.text
    assert seen_with.json()["offset"] == 1
    assert [one["id"] for one in seen_with.json()["items"]] == [wanted]


def test_a_facet_the_wall_does_not_have_is_refused(client: TestClient) -> None:
    sign_in(client)

    response = client.get("/api/people/facets", params={"facet": "favourite_colour"})

    assert response.status_code == 422, response.text


def test_the_sites_wall_counts_sites(client: TestClient) -> None:
    user = sign_in(client)
    assert user
    make_username(client, "A Studio", "somebody")
    make_username(client, "Another Studio", "somebody-else")
    assert _facets(client, "sites", "usernames") == [{"value": "yes", "count": 2, "label": None}]

    narrowed = client.get("/api/sites?usernames=yes")
    assert narrowed.status_code == 200, narrowed.text
    assert sorted(one["name"] for one in narrowed.json()["items"]) == ["A Studio", "Another Studio"]


def test_a_refused_value_leaves_its_rows_out_and_keeps_the_rows_with_none(
    client: TestClient,
) -> None:
    sign_in(client)
    blonde = make_person(client, "Neve Arbor")
    red = make_person(client, "Wren Halloway")
    unknown = make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (_HAIR, ("BLONDE", blonde)),
            (_HAIR, ("RED", red)),
            (_COUNTRY, ("US", blonde)),
            (_COUNTRY, ("US", red)),
            (_COUNTRY, ("US", unknown)),
        ],
    )

    def ids(query: str) -> set[str]:
        answer = client.get(f"/api/people?{query}")
        assert answer.status_code == 200, answer.text
        return {one["id"] for one in answer.json()["items"]}

    assert ids("hair_color=-RED") == {blonde, unknown}
    assert ids("hair_color=-red") == {blonde, unknown}, "a refusal folds case as a pick does"
    assert ids("hair_color=BLONDE&hair_color=-RED") == {blonde}
    assert ids("hair_color=-BLONDE&hair_color=-RED") == {unknown}
    assert _facets(client, "people", "country", hair_color="-RED") == [
        {"value": "US", "count": 2, "label": None}
    ]


def test_the_sites_wall_reads_a_refusal_through_the_same_narrowing(client: TestClient) -> None:
    sign_in(client)
    make_username(client, "A Studio", "somebody")
    client.post("/api/sites", json={"name": "Quiet Studio"})

    refused = client.get("/api/sites?usernames=-yes")

    assert refused.status_code == 200, refused.text
    assert [one["name"] for one in refused.json()["items"]] == ["Quiet Studio"]


def test_a_facet_the_sites_wall_does_not_have_is_refused(client: TestClient) -> None:
    sign_in(client)

    response = client.get("/api/sites/facets", params={"facet": "hair_color"})

    assert response.status_code == 422, response.text


def test_the_disagreements_column_is_declared_on_both_of_this_wall_s_routes(
    client: TestClient, library: Library
) -> None:
    _ = library
    sign_in(client)
    make_person(client, "Neve Arbor")
    make_person(client, "Wren Halloway")

    counted = _facets(client, "people", "disagrees")
    assert [(one["value"], one["count"]) for one in counted] == [("no", 2)]

    narrowed = client.get("/api/people", params={"disagrees": "yes"})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["total"] == 0

    everybody = client.get("/api/people", params={"disagrees": "no"})
    assert everybody.status_code == 200, everybody.text
    assert everybody.json()["total"] == 2


def test_the_sites_wall_declares_the_disagreements_column_too(
    client: TestClient, library: Library
) -> None:
    _ = library
    sign_in(client)
    make_username(client, "Kestrel Media", "aria.solano")

    counted = _facets(client, "sites", "disagrees")
    assert [(one["value"], one["count"]) for one in counted] == [("no", 1)]

    narrowed = client.get("/api/sites", params={"disagrees": "yes"})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["total"] == 0


def test_the_people_wall_counts_which_box_enriched_each_person(
    client: TestClient, library: Library
) -> None:
    _ = library
    sign_in(client)
    known = make_person(client, "Neve Arbor")
    shared = make_person(client, "Wren Halloway")
    make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (
                "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
                " VALUES (?, ?, ?, ?, 0)",
                (box, name, f"https://{box}.test/graphql", slug),
            )
            for box, name, slug in (
                ("box-fans", "FansDB", "fansdb"),
                ("box-stash", "StashDB", "stashdb"),
            )
        ]
        + [
            (
                "INSERT INTO person_stash_box_links"
                " (person_id, box_id, remote_id, payload, fetched_at) VALUES (?, ?, ?, '{}', 0)",
                (person, box, f"remote-{box}"),
            )
            for person, box in (
                (known, "box-fans"),
                (shared, "box-fans"),
                (shared, "box-stash"),
            )
        ],
    )

    counted = _facets(client, "people", "enriched")
    assert sorted((str(one["value"]), one["count"]) for one in counted) == [
        ("fansdb", 2),
        ("none", 1),
        ("stashdb", 1),
    ]

    only_fans = client.get("/api/people", params={"enriched": "fansdb"})
    assert only_fans.status_code == 200, only_fans.text
    assert only_fans.json()["total"] == 2

    untouched = client.get("/api/people", params={"enriched": "none"})
    assert untouched.status_code == 200, untouched.text
    assert untouched.json()["total"] == 1

    either = client.get("/api/people", params=[("enriched", "stashdb"), ("enriched", "none")])
    assert either.status_code == 200, either.text
    assert either.json()["total"] == 2


def test_the_retired_linked_word_still_narrows_and_is_not_a_spelling_of_enriched(
    client: TestClient, library: Library
) -> None:
    _ = library
    sign_in(client)
    known = make_person(client, "Neve Arbor")
    own = make_person(client, "Wren Halloway")
    make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (
                "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
                " VALUES (?, ?, ?, ?, 0)",
                (box, name, f"https://{box}.test/graphql", slug),
            )
            for box, name, slug in (
                ("box-fans", "FansDB", "fansdb"),
                ("box-own", "A box of my own", None),
            )
        ]
        + [
            (
                "INSERT INTO person_stash_box_links"
                " (person_id, box_id, remote_id, payload, fetched_at) VALUES (?, ?, ?, '{}', 0)",
                (person, box, f"remote-{box}"),
            )
            for person, box in ((known, "box-fans"), (own, "box-own"))
        ],
    )

    linked = client.get("/api/people", params={"linked": "yes"})
    assert linked.status_code == 200, linked.text
    assert linked.json()["total"] == 2

    unlinked = client.get("/api/people", params={"linked": "no"})
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["total"] == 1

    counted = _facets(client, "people", "enriched")
    assert sorted((str(one["value"]), one["count"]) for one in counted) == [
        ("fansdb", 1),
        ("none", 1),
    ]
    every_row = client.get("/api/people", params=[("enriched", "fansdb"), ("enriched", "none")])
    assert every_row.status_code == 200, every_row.text
    assert every_row.json()["total"] == 2
    assert {one["name"] for one in every_row.json()["items"]} == {"Neve Arbor", "Cass Ivory"}


def test_the_created_by_column_names_the_task_sift_made_each_person_by(
    client: TestClient,
) -> None:
    sign_in(client)
    by_folder = make_person(client, "Neve Arbor")
    by_prints = make_person(client, "Wren Halloway")
    older = make_person(client, "Cass Ivory")
    write(
        db_path(client),
        [
            (
                "UPDATE people SET created_by_kind = 'sift', created_by_user_id = NULL,"
                " created_by_via = ? WHERE id = ?",
                (via, person),
            )
            for via, person in (
                ("folder", by_folder),
                ("facial_fingerprints", by_prints),
                (None, older),
            )
        ],
    )

    counted = _facets(client, "people", "created")
    assert sorted((str(one["value"]), one["count"]) for one in counted) == [
        ("facial_fingerprints", 1),
        ("folder", 1),
        ("sift", 1),
    ]

    def total(**params: str) -> int:
        answer = client.get("/api/people", params=params)
        assert answer.status_code == 200, answer.text
        return int(answer.json()["total"])

    assert total(created="facial_fingerprints") == 1
    assert total(created="folder") == 1
    assert total(created="sift") == 3


def _tagged(client: TestClient, person_id: str, name: str) -> str:
    write(
        db_path(client),
        [
            (
                "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)"
                " ON CONFLICT(name) DO NOTHING",
                (new_id(), name),
            ),
            (
                "INSERT INTO person_tags (person_id, tag_id) SELECT ?, id FROM tags WHERE name = ?",
                (person_id, name),
            ),
        ],
    )
    return str(read(db_path(client), "SELECT id FROM tags WHERE name = ?", (name,))[0]["id"])


def _named(rows: list[dict[str, object]]) -> list[tuple[object, object]]:
    return [(one["label"], one["count"]) for one in rows]


def test_the_people_walls_tag_box_finds_a_tag_below_the_values_held(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    first = make_person(client, "Neve Arbor")
    second = make_person(client, "Wren Halloway")
    assign(client, [library.shared], [first, second])
    _tagged(client, first, "harbour")
    _tagged(client, second, "harbour")
    cove = _tagged(client, second, "sea-cove")

    assert ("sea-cove", 1) not in _named(_facets(client, "people", "tags", limit="1"))
    assert _named(_facets(client, "people", "tags", match="COVE", limit="1")) == [("sea-cove", 1)]
    assert _facets(client, "people", "tags", match="cove")[0]["value"] == cove
    wall = client.get("/api/people", params={"tags": cove, "limit": "50"})
    assert wall.json()["total"] == 1
    assert _named(_facets(client, "people", "tags", match="ha", limit="1")) == [("harbour", 2)]
    assert _facets(client, "people", "tags", match="nothing like it") == []
    on_file = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO tags (id, name, created_at) VALUES (?, 'dunes', 0)", (on_file,)),
            ("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (library.shared, on_file)),
        ],
    )
    under = _facets(client, "people", "tags", match="cove", tag=on_file)
    assert _named(under) == [("sea-cove", 1)]
    refused = client.get("/api/people/facets", params={"facet": "hair_color", "match": "a"})
    assert refused.status_code == 422


def test_the_people_walls_tag_box_tells_a_guest_only_what_the_column_shows(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    seen = make_person(client, "Neve Arbor")
    unseen = make_person(client, "Wren Halloway")
    assign(client, [library.shared], [seen])
    assign(client, [library.private], [unseen])
    cove = _tagged(client, seen, "sea-cove")
    _tagged(client, seen, "only-on-the-person-cove")
    _tagged(client, unseen, "secret-cove")
    filed = client.post("/api/assets/tags", json={"asset_ids": [library.shared], "tag_ids": [cove]})
    assert filed.status_code == 200, filed.text
    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")

    assert _named(_facets(client, "people", "tags", match="cove")) == [("sea-cove", 1)]


def test_a_hidden_tag_stays_out_of_the_walls_search(client: TestClient, library: Library) -> None:
    admin = sign_in(client)
    person = make_person(client, "Neve Arbor")
    assign(client, [library.shared], [person])
    _tagged(client, person, "sea-cove")
    hidden = _tagged(client, person, "secret-cove")
    write(
        db_path(client),
        [
            (
                "INSERT INTO tag_user_state (tag_id, user_id, hidden, hidden_at, updated_at)"
                " VALUES (?, ?, 1, 0, 0)",
                (hidden, admin),
            )
        ],
    )

    assert _named(_facets(client, "people", "tags", match="cove")) == [("sea-cove", 1)]


def test_the_sites_walls_network_box_finds_a_network_by_name(client: TestClient) -> None:
    sign_in(client)
    network = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO sites (id, name) VALUES (?, 'Tidecrest')", (network,)),
            (
                "INSERT INTO sites (id, name, parent_id) VALUES (?, 'Tidecrest Blue', ?)",
                (new_id(), network),
            ),
        ],
    )

    assert _facets(client, "sites", "parent", match="DECR") == [
        {"value": network, "count": 1, "label": "Tidecrest"}
    ]
    assert _facets(client, "sites", "parent", match="blue") == []
