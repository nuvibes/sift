# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's own collections: made by them, filled from what they are shown, told to nobody else.

The claims: a guest adds only files they are shown, and an id they are not shown is answered as
one that never existed; another guest learns nothing of the collection from any list, count,
filter or picker; an admin sees one only on asking, and may open or delete it but not change it;
and a guest's collections go with the guest.
"""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.front_door import TOO_FAST
from sift.kernel.ids import new_id
from sift.slices.collections.tests.conftest import (
    NEVER_EXISTED,
    Library,
    db_path,
    edit_items,
    item_ids,
    make_collection,
    read,
    share,
    sign_in,
    write,
)
from sift.slices.insights.metrics_things import VIEWED_MS_COLLECTION

pytestmark = [pytest.mark.integration]

# The module, not the router object the package exports under the same name.
collections_router = importlib.import_module("sift.slices.collections.router")

_GRANTS_ON = "SELECT id FROM acl_grants WHERE object_type = 'collection' AND object_id = ?"
_PLAY = (
    "INSERT INTO plays (id, user_id, asset_id, started_at, duration_ms, made_at)"
    " VALUES (?, ?, ?, 1000000, 60000, 1000000)"
)
_UNSHARE = (
    "DELETE FROM acl_grants WHERE object_type = 'item' AND object_id = ? AND subject_user_id = ?"
)


def _guests(client: TestClient, library: Library) -> tuple[str, str]:
    """Two guests, each shown the first two files; the admin signs in first, so the library has
    one. Returns their user ids; nobody is signed in as either yet."""
    sign_in(client)
    first = sign_in(client, "guest", who="a")
    second = sign_in(client, "guest", who="b")
    for guest in (first, second):
        share(client, library.first, guest)
        share(client, library.second, guest)
    return first, second


def _listed(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get("/api/collections", params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def _memberships(client: TestClient, asset_ids: list[str]) -> dict[str, Any]:
    response = client.post("/api/assets/memberships", json={"asset_ids": asset_ids})
    assert response.status_code == 200, response.text
    return dict(response.json())


def test_a_guest_makes_a_collection_of_their_own_and_fills_it(
    client: TestClient, library: Library
) -> None:
    first, _second = _guests(client, library)
    sign_in(client, "guest", who="a")

    collection_id = make_collection(client, "Mine")
    added = edit_items(client, collection_id, [library.first])

    assert added.status_code == 200, added.text
    assert added.json()["changed"] == 1
    assert item_ids(client, collection_id) == [library.first]
    [row] = _listed(client)["items"]
    assert (row["id"], row["item_count"], row["editable"]) == (collection_id, 1, True)
    [made] = read(
        db_path(client),
        "SELECT owner_id, created_by_kind, created_by_user_id FROM collections WHERE id = ?",
        (collection_id,),
    )
    assert made == {"owner_id": first, "created_by_kind": "user", "created_by_user_id": first}
    # And the picker ticks it, with the admin's lists absent rather than empty.
    asked = _memberships(client, [library.first])
    assert asked["collections"]["all"] == [collection_id]
    assert set(asked) == {"collections", "favorite"}


def test_a_file_a_guest_is_not_shown_is_answered_as_one_that_never_existed(
    client: TestClient, library: Library
) -> None:
    _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")

    unshown = edit_items(client, collection_id, [library.third])
    invented = edit_items(client, collection_id, [NEVER_EXISTED])

    assert unshown.status_code == invented.status_code == 200
    assert unshown.json() == invented.json()
    assert unshown.json()["changed"] == 0
    assert item_ids(client, collection_id) == []


def test_a_guest_cannot_add_to_an_admins_collection_or_another_guests(
    client: TestClient, library: Library
) -> None:
    """Both answered exactly as a collection that does not exist."""
    _guests(client, library)
    sign_in(client)
    admins = make_collection(client, "Mixtape")
    edit_items(client, admins, [library.first])
    sign_in(client, "guest", who="b")
    theirs = make_collection(client, "B's")

    sign_in(client, "guest", who="a")
    nowhere = edit_items(client, NEVER_EXISTED, [library.second])
    for target in (admins, theirs):
        refused = edit_items(client, target, [library.second])
        assert (refused.status_code, refused.json()) == (nowhere.status_code, nowhere.json())
    assert nowhere.status_code == 404
    sign_in(client)
    assert item_ids(client, admins) == [library.first]


def test_another_guest_learns_nothing_of_a_guests_collection(
    client: TestClient, library: Library
) -> None:
    """Guest B is shown the same file guest A filed: no list, count, filter, facet or picker of
    B's names A's collection or counts it."""
    _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "A's secret")
    edit_items(client, collection_id, [library.first])

    sign_in(client, "guest", who="b")
    listed = _listed(client)
    assert (listed["items"], listed["total"]) == ([], 0)
    assert _listed(client, asset=library.first)["items"] == []
    assert client.get(f"/api/collections/{collection_id}").status_code == 404
    assert client.get(f"/api/collections/{collection_id}/items").status_code == 404
    assert client.get(f"/api/collections/{collection_id}/cover").status_code == 404
    whose = client.get("/api/collections/facets", params={"facet": "mine"})
    assert whose.status_code == 200, whose.text
    assert whose.json()["values"] == []
    filtered = client.get("/api/assets", params={"collections": collection_id})
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["items"] == []
    named = client.get("/api/assets/facets", params={"facet": "collections"})
    assert named.status_code == 200, named.text
    assert all(one["value"] != "A's secret" for one in named.json()["values"])
    assert [one for one in named.json()["values"] if one["value"] not in ("", "none")] == []
    assert _memberships(client, [library.first])["collections"]["all"] == []


def test_an_admin_sees_a_guests_collection_only_on_asking_and_may_not_change_it(
    client: TestClient, library: Library
) -> None:
    _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "A's")
    edit_items(client, collection_id, [library.first])

    sign_in(client)
    own = make_collection(client, "Admin's")
    assert [one["id"] for one in _listed(client)["items"]] == [own]
    assert _listed(client)["total"] == 1
    assert _memberships(client, [library.first])["collections"]["all"] == []
    whose = client.get("/api/collections/facets", params={"facet": "mine"}).json()["values"]
    assert {one["value"]: one["count"] for one in whose} == {"yes": 1, "guests": 1}

    asked = _listed(client, mine="guests")["items"]
    assert [(one["id"], one["guest_owner"], one["editable"]) for one in asked] == [
        (collection_id, "collections-guest-a", False)
    ]
    assert client.get(f"/api/collections/{collection_id}").status_code == 200
    assert edit_items(client, collection_id, [library.third]).status_code == 404
    renamed = client.put(f"/api/collections/{collection_id}", json={"name": "x", "vault": False})
    assert renamed.status_code == 404
    assert client.delete(f"/api/collections/{collection_id}").status_code == 204
    assert read(db_path(client), "SELECT id FROM collections WHERE id = ?", (collection_id,)) == []


def test_a_file_no_longer_shown_leaves_the_guests_collection_and_its_count(
    client: TestClient, library: Library
) -> None:
    first, _second = _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")
    edit_items(client, collection_id, [library.first, library.second])
    assert _listed(client)["items"][0]["item_count"] == 2

    write(db_path(client), [(_UNSHARE, (library.second, first))])

    assert item_ids(client, collection_id) == [library.first]
    assert _listed(client)["items"][0]["item_count"] == 1


def test_deleting_a_guest_takes_their_collections(client: TestClient, library: Library) -> None:
    first, _second = _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")
    edit_items(client, collection_id, [library.first])

    sign_in(client)
    assert client.delete(f"/api/auth/users/{first}").status_code == 204

    assert read(db_path(client), "SELECT id FROM collections WHERE owner_id = ?", (first,)) == []
    held = "SELECT asset_id FROM collection_items WHERE collection_id = ?"
    assert read(db_path(client), held, (collection_id,)) == []
    # And the other guest's counts never held it.
    sign_in(client, "guest", who="b")
    assert _listed(client)["total"] == 0


def test_a_guest_has_no_limit_of_collections_but_a_burst_of_creates_waits(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """More of them than the 200 a guest was once held to."""
    first, _second = _guests(client, library)
    held = [(new_id(), f"kept {n}") for n in range(200)]
    write(
        db_path(client),
        [
            (
                "INSERT INTO collections (id, name, name_sort, owner_id, created_at)"
                " VALUES (?, ?, ?, ?, 1000000)",
                (one, name, name, first),
            )
            for one, name in held
        ],
    )
    monkeypatch.setattr(collections_router, "COLLECTIONS_BURST", 2)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")
    assert _listed(client)["total"] == 201
    assert edit_items(client, collection_id, [library.first, library.second]).status_code == 200

    make_collection(client, "Two")
    refused = client.post("/api/collections", json={"name": "Three"})
    assert (refused.status_code, refused.json()["detail"]) == (429, TOO_FAST)
    # Held to per guest, and an admin not at all.
    sign_in(client, "guest", who="b")
    make_collection(client, "One")
    sign_in(client)
    for name in ("One", "Two", "Three"):
        make_collection(client, name)


def test_a_guests_collection_cannot_be_shared(client: TestClient, library: Library) -> None:
    """No grant names a guest's own collection: refused as one that does not exist."""
    _first, second = _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")

    sign_in(client)
    for target in (collection_id, NEVER_EXISTED):
        asked = {
            "object_type": "collection",
            "object_id": target,
            "subject_user_id": second,
            "effect": "share",
        }
        assert client.put("/api/sharing", json=asked).status_code == 404
    assert read(db_path(client), _GRANTS_ON, (collection_id,)) == []


def test_another_guest_counts_no_file_through_a_guests_collection(
    client: TestClient, library: Library
) -> None:
    """The total under `collections=` is counted from the files the filter keeps, never from the
    stored count, which every User shown a file in the collection holds."""
    _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")
    edit_items(client, collection_id, [library.first])
    assert client.get("/api/assets", params={"collections": collection_id}).json()["total"] == 1

    sign_in(client, "guest", who="b")
    filtered = client.get("/api/assets", params={"collections": collection_id})
    assert (filtered.json()["items"], filtered.json()["total"]) == ([], 0)


def test_insights_count_a_guests_collection_for_that_guest_alone(
    client: TestClient, library: Library
) -> None:
    first, second = _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Mine")
    edit_items(client, collection_id, [library.first])
    plays = [(new_id(), who) for who in (first, second)]
    write(db_path(client), [(_PLAY, (play, who, library.first)) for play, who in plays])

    def viewed(play: str, who: str) -> list[dict[str, object]]:
        asked = {"start": 0, "end": 2_000_000_000, "hidden": "[]", "views": f'["{play}"]'}
        return read(db_path(client), VIEWED_MS_COLLECTION, {**asked, "user": who})  # type: ignore[arg-type]

    assert [row["key"] for row in viewed(*plays[0])] == [collection_id]
    assert viewed(*plays[1]) == []


def test_an_admins_history_counts_a_guests_collection_and_does_not_name_it(
    client: TestClient, library: Library
) -> None:
    _guests(client, library)
    sign_in(client, "guest", who="a")
    collection_id = make_collection(client, "Lantern Hum")
    edit_items(client, collection_id, [library.first])

    sign_in(client)
    feed = client.get("/api/ledger", params={"limit": 50})
    assert feed.status_code == 200, feed.text
    told = feed.text
    assert "Collection" in told
    assert "Lantern Hum" not in told
    assert collection_id not in told
    # The file's own History says the same of it.
    of_file = client.get(f"/api/assets/{library.first}/history")
    assert of_file.status_code == 200, of_file.text
    assert "Lantern Hum" not in of_file.text and collection_id not in of_file.text
    said = ["".join(piece["text"] for piece in one["pieces"]) for one in feed.json()["items"]]
    assert "collections-guest-a added a Collection to the library" in said
    assert "collections-guest-a added first.mp4 to a Collection" in said
