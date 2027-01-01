# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.testing.auth import TEST_PIN, give_pin

from .conftest import Library, Reach, db_path, sign_in, visible_ids, write

pytestmark = [pytest.mark.integration]


def _share(client: TestClient, **body: object) -> int:
    return int(client.put("/api/sharing", json=body).status_code)


def _revoke(client: TestClient, **body: object) -> int:
    return int(client.post("/api/sharing/revoke", json=body).status_code)


def test_a_guest_starts_seeing_nothing_at_all(client: TestClient, library: Library) -> None:
    sign_in(client, "guest")

    assert visible_ids(client) == []


def test_sharing_one_item_shows_that_item_and_nothing_else(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]


def test_sharing_a_folder_reaches_what_is_inside_it(client: TestClient, library: Library) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")
    assert sorted(visible_ids(client)) == sorted([library.first, library.second])


def test_sharing_a_person_reaches_only_what_they_are_in(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]


def test_a_restrict_inside_a_share_takes_it_back(client: TestClient, library: Library) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest_id,
        effect="restrict",
    )

    sign_in(client, "guest")
    assert visible_ids(client) == [library.second]


def test_revoking_applies_to_the_very_next_request(client: TestClient, library: Library) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest_id,
        effect="share",
    )
    sign_in(client, "guest")
    assert visible_ids(client) == [library.first]

    sign_in(client, "admin")
    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )

    sign_in(client, "guest")
    assert visible_ids(client) == []


def test_sharing_the_same_thing_twice_is_one_grant(client: TestClient, library: Library) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    body = {
        "object_type": "item",
        "object_id": library.first,
        "subject_user_id": guest_id,
        "effect": "share",
    }

    client.put("/api/sharing", json=body)
    second = client.put("/api/sharing", json=body)

    assert second.status_code == 200
    assert len(second.json()["grants"]) == 1


def test_revoking_something_never_granted_is_not_an_error(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 200
    )


def test_the_panel_lists_both_effects_with_the_names_beside_them(
    client: TestClient, library: Library
) -> None:
    first_guest = sign_in(client, "guest", username="sharing-first")
    second_guest = sign_in(client, "guest", username="sharing-second")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=first_guest,
        effect="share",
    )
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=second_guest,
        effect="restrict",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )

    assert panel.status_code == 200
    assert {(row["username"], row["effect"]) for row in panel.json()} == {
        ("sharing-first", "share"),
        ("sharing-second", "restrict"),
    }


def test_something_nobody_was_given_reads_back_empty(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    panel = client.get("/api/sharing", params={"object_type": "item", "object_id": library.second})

    assert panel.status_code == 200
    assert panel.json() == []


def test_the_share_control_is_offered_every_account(client: TestClient) -> None:
    sign_in(client, "guest")
    sign_in(client, "admin")

    listed = client.get("/api/sharing/users")

    assert listed.status_code == 200
    assert {(row["username"], row["role"]) for row in listed.json()} == {
        ("sharing-admin", "admin"),
        ("sharing-guest", "guest"),
    }


def test_sharing_with_an_admin_is_refused_rather_than_stored(
    client: TestClient, library: Library
) -> None:
    admin_id = sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=admin_id,
            effect="restrict",
        )
        == 409
    )


def test_sharing_with_an_account_that_does_not_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id="01HX0000000000000000000404",
            effect="share",
        )
        == 404
    )


def test_a_grant_stored_the_wrong_way_round_is_refused(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="global",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )
    assert (
        _share(
            client,
            object_type="folder",
            object_id=None,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


def test_asking_the_panel_about_a_shape_that_cannot_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    asked = client.get("/api/sharing", params={"object_type": "folder"})

    assert asked.status_code == 422


def test_revoking_a_shape_that_cannot_exist_is_refused(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _revoke(
            client,
            object_type="global",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


def test_a_kind_of_thing_that_is_not_shareable_is_refused_at_the_edge(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")

    assert (
        _share(
            client,
            object_type="playlist",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="share",
        )
        == 422
    )


def test_deleting_a_guest_takes_their_grants_with_them(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    created = client.post(
        "/api/auth/users",
        json={"username": "temporary", "password": "A-Sharing-Test-Passw0rd!"},
    )
    guest_id = created.json()["id"]
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    client.delete(f"/api/auth/users/{guest_id}")

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert panel.json() == []


def test_a_guest_cannot_read_who_else_something_is_shared_with(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest_id,
        effect="share",
    )

    sign_in(client, "guest")

    assert (
        client.get(
            "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
        ).status_code
        == 403
    )
    assert client.get("/api/sharing/users").status_code == 403


def test_a_guest_cannot_share_anything_with_themselves(
    client: TestClient, library: Library
) -> None:
    guest_id = sign_in(client, "guest")

    assert (
        _share(
            client,
            object_type="global",
            object_id=None,
            subject_user_id=guest_id,
            effect="share",
        )
        == 403
    )
    assert (
        _revoke(
            client,
            object_type="item",
            object_id=library.first,
            subject_user_id=guest_id,
            effect="restrict",
        )
        == 403
    )
    sign_in(client, "guest")
    assert visible_ids(client) == []


def test_sharing_something_restricted_replaces_the_restrict(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", username="sharing-swap-one")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="restrict",
    )

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert [row["effect"] for row in panel.json()] == ["share"]


def test_restricting_something_shared_replaces_the_share(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", username="sharing-swap-two")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="restrict",
    )

    panel = client.get(
        "/api/sharing", params={"object_type": "folder", "object_id": library.folder}
    )
    assert [row["effect"] for row in panel.json()] == ["restrict"]


def test_the_panel_can_say_where_a_grant_came_from(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest", username="sharing-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )
    _share(
        client, object_type="tag", object_id=library.tag, subject_user_id=guest, effect="restrict"
    )
    _share(
        client, object_type="item", object_id=library.first, subject_user_id=guest, effect="share"
    )

    found = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    )
    assert found.status_code == 200

    said = {(row["effect"], row["source_type"], row["here"]) for row in found.json()}
    assert ("share", "folder", False) in said
    assert ("restrict", "tag", False) in said
    assert ("share", "item", True) in said
    named = {row["source_type"]: row["source_name"] for row in found.json()}
    assert named["folder"] and named["tag"]


def test_where_it_came_from_names_only_what_reaches_this_file(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", username="sharing-elsewhere")
    sign_in(client, "admin")
    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="share",
    )

    found = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.second}
    ).json()
    assert [row for row in found if row["source_type"] == "person"] == []

    reaches = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    ).json()
    assert [row["source_type"] for row in reaches] == ["person"]


def test_a_restrict_sift_kept_says_which_folder_the_file_left(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", username="sharing-kept")
    sign_in(client, "admin")
    _share(
        client,
        object_type="item",
        object_id=library.first,
        subject_user_id=guest,
        effect="restrict",
    )

    def said() -> list[object]:
        found = client.get(
            "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
        ).json()
        return [row["carried"] for row in found if row["here"]]

    assert said() == [None]
    write(
        db_path(client),
        [
            (
                "INSERT INTO held_carried (user_id, asset_id, held, at, through)"
                " VALUES (?, ?, 'restricted', 0, ?)",
                (guest, library.first, library.folder),
            )
        ],
    )
    assert said() == [{"kind": "folder", "id": library.folder, "name": "clips"}]


def test_where_it_came_from_is_an_admin_question(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest", username="sharing-nosy")
    sign_in(client, "admin")
    _share(
        client, object_type="item", object_id=library.first, subject_user_id=guest, effect="share"
    )

    sign_in(client, "guest", username="sharing-nosy")
    refused = client.get(
        "/api/sharing/sources", params={"object_type": "item", "object_id": library.first}
    )
    assert refused.status_code == 403


def _hidden_by(client: TestClient, object_type: str, object_id: str) -> list[dict[str, object]]:
    found = client.get(
        "/api/sharing/hidden-by", params={"object_type": object_type, "object_id": object_id}
    )
    assert found.status_code == 200, found.text
    return list(found.json())


def test_the_panel_can_say_which_folder_is_hiding_a_file(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    assert client.put(f"/api/folders/{library.folder}/vault", json={"vault": True}).status_code

    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    said = _hidden_by(client, "item", library.first)

    assert [(row["source_type"], row["source_name"], row["here"]) for row in said] == [
        ("folder", "clips", False)
    ]


def test_a_file_nobody_has_hidden_says_nothing(client: TestClient, library: Library) -> None:
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    assert _hidden_by(client, "item", library.first) == []


def test_what_is_hiding_a_file_is_not_said_while_the_vault_is_shut(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client, "admin")
    give_pin(db_path(client), user_id)
    client.put(f"/api/folders/{library.folder}/vault", json={"vault": True})

    assert _hidden_by(client, "item", library.first) == []

    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    assert _hidden_by(client, "item", library.first) != []


def test_what_is_hiding_something_is_asked_and_answered_per_account(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest", username="sharing-hidden-nosy")

    answered = client.get(
        "/api/sharing/hidden-by", params={"object_type": "item", "object_id": library.first}
    )
    assert answered.status_code == 200
    assert answered.json() == []


def test_where_it_came_from_answers_about_a_folder_too(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", username="sharing-folder-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="folder",
        object_id=library.folder,
        subject_user_id=guest,
        effect="share",
    )

    said = client.get(
        "/api/sharing/sources", params={"object_type": "folder", "object_id": library.folder}
    )
    assert said.status_code == 200, said.text
    rows = said.json()
    assert [(row["source_type"], row["here"], row["decides"]) for row in rows] == [
        ("folder", True, True)
    ]


def test_where_it_came_from_answers_about_a_person(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest", username="sharing-person-why")
    sign_in(client, "admin")
    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="share",
    )

    shared = client.get(
        "/api/sharing/sources", params={"object_type": "person", "object_id": library.person}
    ).json()
    assert [(row["effect"], row["decides"]) for row in shared] == [("share", True)]

    _share(
        client,
        object_type="person",
        object_id=library.person,
        subject_user_id=guest,
        effect="restrict",
    )
    _share(client, object_type="global", object_id=None, subject_user_id=guest, effect="share")

    both = client.get(
        "/api/sharing/sources", params={"object_type": "person", "object_id": library.person}
    ).json()
    assert {(row["source_type"], row["effect"], row["decides"]) for row in both} == {
        ("global", "share", False),
        ("person", "restrict", True),
    }


def test_a_turned_off_sign_in_changes_nothing_the_panel_says_is_set(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guest = sign_in(client, "guest", username="sharing-turned-off")
    sign_in(client, "admin")
    for kind, thing, effect in (
        ("person", library.person, "share"),
        ("folder", library.folder, "share"),
        ("tag", library.tag, "restrict"),
        ("site", reach.network, "share"),
        ("photo_set", reach.photo_set, "share"),
    ):
        assert (
            _share(
                client,
                object_type=kind,
                object_id=thing,
                subject_user_id=guest,
                effect=effect,
            )
            == 200
        )
    asked = (
        ("item", library.first),
        ("item", library.second),
        ("folder", library.folder),
        ("person", library.person),
        ("tag", library.tag),
        ("site", reach.network),
        ("photo_set", reach.photo_set),
    )

    def off() -> dict[str, bool]:
        return {one["id"]: one["disabled"] for one in client.get("/api/sharing/users").json()}

    before = {one: _sources(client, *one) for one in asked}
    assert ("tag", "seeded tag", True) in before["item", library.first]
    assert ("folder", True) in [(kind, told) for kind, _, told in before["item", library.second]]
    assert off()[guest] is False

    turned = client.put(f"/api/auth/users/{guest}/disabled", json={"disabled": True})
    assert turned.status_code == 200, turned.text

    assert {one: _sources(client, *one) for one in asked} == before
    assert [one for one, is_off in off().items() if is_off] == [guest]


def _sources(client: TestClient, object_type: str, object_id: str) -> list[tuple[Any, ...]]:
    found = client.get(
        "/api/sharing/sources", params={"object_type": object_type, "object_id": object_id}
    )
    assert found.status_code == 200, found.text
    return [(row["source_type"], row["source_name"], row["decides"]) for row in found.json()]


def test_a_share_on_a_network_is_named_on_the_file_its_label_released(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guest = sign_in(client, "guest", username="sources-network")
    sign_in(client, "admin")
    _share(
        client,
        object_type="site",
        object_id=reach.network,
        subject_user_id=guest,
        effect="share",
    )

    assert _sources(client, "item", library.second) == [("site", "seeded network", True)]
    assert _sources(client, "site", reach.label) == [("site", "seeded network", True)]


def test_the_sites_walls_sharing_column_counts_what_a_network_gives(
    client: TestClient, reach: Reach
) -> None:
    guest = sign_in(client, "guest", username="column-network")
    sign_in(client, "admin")

    def column() -> dict[str, int]:
        found = client.get("/api/sites/facets", params={"facet": "sharing"})
        assert found.status_code == 200, found.text
        return {row["value"]: row["count"] for row in found.json()["values"]}

    def filtered(word: str) -> set[str]:
        found = client.get("/api/sites", params={"sharing": word, "limit": 200})
        assert found.status_code == 200, found.text
        return {row["id"] for row in found.json()["items"]}

    def set_on(site: str, effect: str) -> None:
        _share(client, object_type="site", object_id=site, subject_user_id=guest, effect=effect)

    set_on(reach.network, "share")
    assert column() == {"shared": 2}
    assert filtered("shared") == {reach.network, reach.label}

    set_on(reach.label, "restrict")
    assert column() == {"shared": 1, "restricted": 1}
    assert filtered("shared") == {reach.network}
    assert filtered("restricted") == {reach.label}
    assert _sources(client, "site", reach.label) == [
        ("site", "seeded label", True),
        ("site", "seeded network", False),
    ]


def test_a_label_under_a_shared_network_is_shared_but_not_shared_here(
    client: TestClient, reach: Reach
) -> None:
    guest = sign_in(client, "guest", username="mark-network")
    sign_in(client, "admin")
    _share(
        client,
        object_type="site",
        object_id=reach.network,
        subject_user_id=guest,
        effect="share",
    )

    sites = {
        one["id"]: one for one in client.get("/api/sites", params={"limit": 200}).json()["items"]
    }
    assert (sites[reach.label]["shared"], sites[reach.label]["shared_here"]) == (True, False)
    assert (sites[reach.network]["shared"], sites[reach.network]["shared_here"]) == (True, True)


def test_a_share_on_a_photo_set_is_named_on_the_file_in_it(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guest = sign_in(client, "guest", username="sources-photo-set")
    sign_in(client, "admin")
    _share(
        client,
        object_type="photo_set",
        object_id=reach.photo_set,
        subject_user_id=guest,
        effect="share",
    )

    assert _sources(client, "item", library.first) == [("photo_set", "seeded set", True)]


def test_a_guest_s_own_collection_cannot_be_shared_with_another_guest(
    client: TestClient, library: Library
) -> None:
    owner = sign_in(client, "guest", username="shelf-owner")
    other = sign_in(client, "guest", username="shelf-other")
    shelf = "01HX0000000000000000SHELF1"
    write(
        db_path(client),
        [
            (
                "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)",
                (shelf, "Kept for later", owner),
            )
        ],
    )
    sign_in(client, "admin")

    answer = client.put(
        "/api/sharing",
        json={
            "object_type": "collection",
            "object_id": shelf,
            "subject_user_id": other,
            "effect": "share",
        },
    )

    assert answer.status_code == 404, answer.text
    assert answer.json()["detail"] == "there's no such Collection"
    panel = client.get("/api/sharing", params={"object_type": "collection", "object_id": shelf})
    assert panel.status_code == 200 and panel.json() == []


@pytest.mark.parametrize("object_type", ["item", "folder", "tag", "person", "collection", "site"])
def test_sharing_something_that_has_gone_is_a_404_not_a_crash(
    client: TestClient, library: Library, object_type: str
) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    gone = "01HX00000000000000000000GO"

    answer = client.put(
        "/api/sharing",
        json={
            "object_type": object_type,
            "object_id": gone,
            "subject_user_id": guest_id,
            "effect": "share",
        },
    )
    assert answer.status_code == 404, answer.text
    assert "there's no such" in answer.json()["detail"]
    assert (
        _revoke(
            client,
            object_type=object_type,
            object_id=gone,
            subject_user_id=guest_id,
            effect="share",
        )
        == 404
    )
