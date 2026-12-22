# SPDX-License-Identifier: AGPL-3.0-or-later
"""Groups of guests over HTTP: a group given a thing reaches each guest in it on their next
request, a guest taken out loses it on theirs, and no guest can read a group, its name or who else
is in it."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from .conftest import Library, sign_in, visible_ids

GROUPS = "/api/sharing/groups"


def _group(client: TestClient, name: str, *guests: str) -> str:
    made = client.post(GROUPS, json={"name": name})
    assert made.status_code == 201, made.text
    group_id = str(made.json()["id"])
    if guests:
        added = client.put(f"{GROUPS}/{group_id}/members", json={"user_ids": list(guests)})
        assert added.status_code == 200, added.text
    return group_id


def _give(client: TestClient, group_id: str, kind: str, thing: str, effect: str = "share") -> Any:
    body = {"group_id": group_id, "object_type": kind, "object_id": thing, "effect": effect}
    answer = client.put(f"{GROUPS}/grants", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _guests(client: TestClient) -> tuple[str, str, str]:
    """Three guests; the client is left signed in as the admin."""
    made = [sign_in(client, "guest", username=name) for name in ("inside", "also", "outside")]
    sign_in(client, "admin")
    return made[0], made[1], made[2]


def _seen_by(client: TestClient, username: str) -> list[str]:
    sign_in(client, "guest", username=username)
    seen = visible_ids(client)
    sign_in(client, "admin")
    return seen


def test_a_group_given_a_tag_reaches_its_guests_and_a_guest_taken_out_loses_it_at_once(
    client: TestClient, library: Library
) -> None:
    inside, also, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside, also)
    panel = _give(client, group, "tag", library.tag)
    assert [(one["name"], one["effect"], one["members"]) for one in panel["groups"]] == [
        ("Zebrafinch", "share", 2)
    ]
    # Each guest's own row says it is the group's, never theirs.
    assert sorted((one["username"], one["direct"]) for one in panel["grants"]) == [
        ("also", False),
        ("inside", False),
    ]
    assert {one["name"] for row in panel["grants"] for one in row["through"]} == {"Zebrafinch"}
    assert _seen_by(client, "inside") == [library.first]
    assert _seen_by(client, "also") == [library.first]
    assert _seen_by(client, "outside") == []
    taken = client.delete(f"{GROUPS}/{group}/members/{inside}")
    assert taken.status_code == 200, taken.text
    assert [one["username"] for one in taken.json()["members"]] == ["also"]
    # The very next request, with nothing in between.
    assert _seen_by(client, "inside") == []
    assert _seen_by(client, "also") == [library.first]


def test_a_direct_unshare_leaves_what_the_group_gives_and_the_panel_says_why(
    client: TestClient, library: Library
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    body = {
        "object_type": "tag",
        "object_id": library.tag,
        "subject_user_id": inside,
        "effect": "share",
    }
    assert client.put("/api/sharing", json=body).status_code == 200
    _give(client, group, "tag", library.tag)
    (row,) = client.post("/api/sharing/revoke", json=body).json()
    assert (row["direct"], [one["name"] for one in row["through"]]) == (False, ["Zebrafinch"])
    assert _seen_by(client, "inside") == [library.first]
    # The true act: taken back from the group, it is gone.
    grant = {"group_id": group, "object_type": "tag", "object_id": library.tag, "effect": "share"}
    panel = client.post(f"{GROUPS}/grants/revoke", json=grant).json()
    assert panel == {"grants": [], "groups": []}
    assert _seen_by(client, "inside") == []


def test_removing_a_group_says_what_is_lost_and_takes_it_in_the_same_request(
    client: TestClient, library: Library
) -> None:
    inside, also, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside, also)
    _give(client, group, "tag", library.tag)
    _give(client, group, "person", library.person)
    share = {"object_type": "tag", "object_id": library.tag, "effect": "share"}
    assert client.put("/api/sharing", json={**share, "subject_user_id": also}).status_code == 200
    found = client.get(f"{GROUPS}/{group}").json()
    # Both lose the person; the tag is lost by the one who was not given it themselves.
    assert (found["losing_guests"], found["losing_things"], found["things"]) == (2, 2, 2)
    assert client.delete(f"{GROUPS}/{group}").status_code == 204
    assert client.get(GROUPS).json() == []
    assert _seen_by(client, "inside") == []
    assert _seen_by(client, "also") == [library.first]
    assert client.get(f"{GROUPS}/{group}").status_code == 404
    assert client.delete(f"{GROUPS}/{group}").status_code == 404


def test_a_group_takes_only_guests_and_one_name(client: TestClient, library: Library) -> None:
    inside, _, _ = _guests(client)
    admin = sign_in(client, "admin")
    group = _group(client, "Zebrafinch")
    refused = client.put(f"{GROUPS}/{group}/members", json={"user_ids": [inside, admin]})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Only a guest can be in a group. An admin sees everything."
    # Refused whole: the guest named beside the admin was not added either.
    assert client.get(f"{GROUPS}/{group}").json()["members"] == []
    assert client.post(GROUPS, json={"name": "zebraFINCH"}).status_code == 409
    other = _group(client, "Kestrel")
    assert client.put(f"{GROUPS}/{other}", json={"name": "ZEBRAFINCH"}).status_code == 409
    assert client.put(f"{GROUPS}/{other}", json={"name": "Merlin"}).json()["name"] == "Merlin"
    assert client.put(f"{GROUPS}/missing", json={"name": "Merlin"}).status_code == 404
    gone = {
        "group_id": "missing",
        "object_type": "tag",
        "object_id": library.tag,
        "effect": "share",
    }
    assert client.put(f"{GROUPS}/grants", json=gone).status_code == 404
    nothing = {"group_id": group, "object_type": "tag", "object_id": "missing", "effect": "share"}
    assert client.put(f"{GROUPS}/grants", json=nothing).status_code == 404


def test_no_guest_can_read_a_group_its_name_or_who_else_is_in_it(
    client: TestClient, library: Library
) -> None:
    inside, also, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside, also)
    _give(client, group, "tag", library.tag)
    _give(client, group, "item", library.first)
    for username in ("inside", "outside"):
        sign_in(client, "guest", username=username)
        body = {
            "group_id": group,
            "object_type": "tag",
            "object_id": library.tag,
            "effect": "share",
        }
        refused = [
            client.get(GROUPS),
            client.post(GROUPS, json={"name": "Mine"}),
            client.get(f"{GROUPS}/on", params={"object_type": "tag", "object_id": library.tag}),
            client.put(f"{GROUPS}/grants", json=body),
            client.post(f"{GROUPS}/grants/revoke", json=body),
            client.get(f"{GROUPS}/{group}"),
            client.put(f"{GROUPS}/{group}", json={"name": "Mine"}),
            client.delete(f"{GROUPS}/{group}"),
            client.put(f"{GROUPS}/{group}/members", json={"user_ids": [inside]}),
            client.delete(f"{GROUPS}/{group}/members/{also}"),
        ]
        assert [one.status_code for one in refused] == [403] * 10
        # And nothing a guest may read says the group's name or the other guest's.
        read = [
            client.get("/api/assets"),
            client.get(f"/api/assets/{library.first}"),
            client.get(f"/api/assets/{library.first}/history"),
            client.get("/api/messages"),
            client.get("/api/tags"),
            client.get(
                "/api/sharing/hidden-by", params={"object_type": "tag", "object_id": library.tag}
            ),
        ]
        # The guest inside reads the file and its thread; to the one outside there is no file.
        file = 200 if username == "inside" else 404
        assert [one.status_code for one in read] == [200, file, file, 200, 200, 200], username
        told = " ".join(one.text for one in read)
        assert "Zebrafinch" not in told, username
        assert "also" not in told, username
        assert group not in told, username
    sign_in(client, "admin")
    assert len(client.get(f"{GROUPS}/{group}").json()["members"]) == 2
    # An admin's thread of the file says the group once, by name.
    history = client.get(f"/api/assets/{library.first}/history").text
    assert history.count("Zebrafinch") >= 1


def test_history_says_who_made_a_group_and_names_the_one_guest_added(
    client: TestClient, library: Library
) -> None:
    inside, also, third = _guests(client)
    group = _group(client, "Zebrafinch", inside)

    def lines() -> list[str]:
        feed = client.get("/api/ledger", params={"limit": 10})
        assert feed.status_code == 200, feed.text
        return ["".join(piece["text"] for piece in one["pieces"]) for one in feed.json()["items"]]

    assert "You created the group Zebrafinch" in lines()
    # One guest is named: "1 user" would say nobody.
    assert "You added guest inside to the group Zebrafinch" in lines()

    added = client.put(f"{GROUPS}/{group}/members", json={"user_ids": [also, third]})
    assert added.status_code == 200, added.text
    assert "You added 3 guests to the group Zebrafinch" in lines()

    renamed = client.put(f"{GROUPS}/{group}", json={"name": "Waxwing"})
    assert renamed.status_code == 200, renamed.text
    assert "You renamed the group Zebrafinch to Waxwing" in lines()
    # The same name again is no rename, and writes no line.
    client.put(f"{GROUPS}/{group}", json={"name": "Waxwing"})
    assert sum(line.startswith("You renamed the group") for line in lines()) == 1
