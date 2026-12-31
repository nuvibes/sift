# SPDX-License-Identifier: AGPL-3.0-or-later
"""Groups of guests over HTTP: a group given a thing reaches each guest in it on their next
request, a guest taken out loses it on theirs, and no guest can read a group, its name or who else
is in it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import messages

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


def _give(
    client: TestClient, group_id: str, kind: str, thing: str | None, effect: str = "share"
) -> Any:
    body = {"group_id": group_id, "object_type": kind, "object_id": thing, "effect": effect}
    answer = client.put(f"{GROUPS}/grants", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _history(client: TestClient) -> list[str]:
    feed = client.get("/api/ledger", params={"limit": 10})
    assert feed.status_code == 200, feed.text
    return ["".join(piece["text"] for piece in one["pieces"]) for one in feed.json()["items"]]


def _told(client: TestClient, username: str) -> list[str]:
    """What a guest's messages say, newest first; the client is left signed in as the admin."""
    sign_in(client, "guest", username=username)
    messages = client.get("/api/messages").json()["messages"]
    sign_in(client, "admin")
    return [str(one["what"]) for one in messages]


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


def test_a_sheet_open_on_many_things_reads_them_in_one_request(
    client: TestClient, library: Library
) -> None:
    """Each thing's guests and groups, in the order asked; a guest is refused."""
    guest = sign_in(client, "guest", username="inside")
    sign_in(client, "admin")
    group = client.post(GROUPS, json={"name": "Crew"}).json()["id"]
    tag = {"object_type": "tag", "object_id": library.tag}
    person = {"object_type": "person", "object_id": library.person}
    assert client.put("/api/sharing", json={**tag, "subject_user_id": guest, "effect": "share"})
    assert client.put(f"{GROUPS}/grants", json={**person, "group_id": group, "effect": "restrict"})

    found = client.post("/api/sharing/on", json={"things": [person, tag]})
    assert found.status_code == 200, found.text
    of_person, of_tag = found.json()
    assert of_person == client.get(f"{GROUPS}/on", params=person).json()
    assert of_tag == client.get(f"{GROUPS}/on", params=tag).json()
    assert [one["effect"] for one in of_person["groups"]] == ["restrict"]
    assert [one["subject_user_id"] for one in of_tag["grants"]] == [guest]

    assert client.post("/api/sharing/on", json={"things": []}).status_code == 422
    nameless = client.post("/api/sharing/on", json={"things": [{**tag, "object_id": None}]})
    assert nameless.status_code == 422
    assert nameless.json()["detail"] == "a tag grant needs an object to name"
    sign_in(client, "guest", username="inside")
    assert client.post("/api/sharing/on", json={"things": [tag]}).status_code == 403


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
    (row,) = client.post("/api/sharing/revoke", json=body).json()["grants"]
    assert (row["direct"], [one["name"] for one in row["through"]]) == (False, ["Zebrafinch"])
    assert _seen_by(client, "inside") == [library.first]
    # The true act: taken back from the group, it is gone.
    grant = {"group_id": group, "object_type": "tag", "object_id": library.tag, "effect": "share"}
    panel = client.post(f"{GROUPS}/grants/revoke", json=grant).json()
    assert panel == {"grants": [], "groups": [], "job_id": None}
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
    gone = client.delete(f"{GROUPS}/{group}")
    # Few files: taken in the press, so no task is named.
    assert (gone.status_code, gone.json()) == (200, {"job_id": None})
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
    assert (
        refused.json()["detail"]
        == "Only guests can be in a group. Admins can already see everything."
    )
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

    assert "You created the group Zebrafinch" in _history(client)
    # One guest is named: "1 user" would say nobody.
    assert "You added guest inside to the group Zebrafinch" in _history(client)

    added = client.put(f"{GROUPS}/{group}/members", json={"user_ids": [also, third]})
    assert added.status_code == 200, added.text
    assert "You added 3 guests to the group Zebrafinch" in _history(client)

    renamed = client.put(f"{GROUPS}/{group}", json={"name": "Waxwing"})
    assert renamed.status_code == 200, renamed.text
    assert "You renamed the group Zebrafinch to Waxwing" in _history(client)
    # The same name again is no rename, and writes no line.
    client.put(f"{GROUPS}/{group}", json={"name": "Waxwing"})
    assert sum(line.startswith("You renamed the group") for line in _history(client)) == 1


def test_a_guest_who_joins_is_told_of_each_thing_the_group_shares_and_once(
    client: TestClient, library: Library
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch")
    _give(client, group, "tag", library.tag)
    _give(client, group, "person", library.person)
    _give(client, group, "global", None)
    _give(client, group, "item", library.second, "restrict")
    assert _told(client, "inside") == []

    member = f"{GROUPS}/{group}/members"
    assert client.put(member, json={"user_ids": [inside]}).status_code == 200
    told = _told(client, "inside")
    # Three things shared; the file kept from the group is not named to them.
    assert sorted(told) == [
        "You were given access to seeded person",
        "You were given access to seeded tag",
        "You were given access to the whole library",
    ]

    # Somebody already in it is not added again: no message, and no line on History.
    said = _history(client)
    again = client.put(member, json={"user_ids": [inside]})
    assert [one["username"] for one in again.json()["members"]] == ["inside"]
    assert _told(client, "inside") == told
    assert _history(client) == said


def test_joining_a_group_that_shares_many_things_keeps_the_guests_other_messages(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messages, "MOST_UNREAD", 3)
    inside, _, _ = _guests(client)
    one = _group(client, "Zebrafinch")
    _give(client, one, "person", library.person)
    many = _group(client, "Waxwing")
    for file in (library.first, library.second):
        _give(client, many, "item", file)
    _give(client, many, "tag", library.tag)

    for group in (one, many):
        joined = client.put(f"{GROUPS}/{group}/members", json={"user_ids": [inside]})
        assert joined.status_code == 200, joined.text

    # One message for the two files, one for the tag: the older one is still there.
    assert sorted(_told(client, "inside")) == [
        "You were given access to 2 files",
        "You were given access to seeded person",
        "You were given access to seeded tag",
    ]


def test_taking_out_a_guest_who_is_not_in_the_group_changes_nothing(
    client: TestClient, library: Library
) -> None:
    inside, _, outside = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    _give(client, group, "tag", library.tag)
    said = _history(client)

    answer = client.delete(f"{GROUPS}/{group}/members/{outside}")

    assert answer.status_code == 200, answer.text
    assert [one["username"] for one in answer.json()["members"]] == ["inside"]
    assert _history(client) == said
    assert _seen_by(client, "inside") == [library.first]


def test_every_press_on_a_group_that_is_not_there_says_so(
    client: TestClient, library: Library
) -> None:
    inside, _, _ = _guests(client)
    grant = {
        "group_id": "missing",
        "object_type": "tag",
        "object_id": library.tag,
        "effect": "share",
    }
    answers = [
        client.put(f"{GROUPS}/missing/members", json={"user_ids": [inside]}),
        client.delete(f"{GROUPS}/missing/members/{inside}"),
        client.post(f"{GROUPS}/grants/revoke", json=grant),
    ]
    assert [one.status_code for one in answers] == [404] * 3
    assert len({one.json()["detail"] for one in answers}) == 1


def test_a_group_is_refused_a_grant_that_could_match_nothing(
    client: TestClient, library: Library
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    said = _history(client)
    for kind, thing in (("tag", None), ("global", library.tag)):
        grant = {"group_id": group, "object_type": kind, "object_id": thing, "effect": "share"}
        named = {"object_type": kind} | ({} if thing is None else {"object_id": thing})
        refused = [
            client.put(f"{GROUPS}/grants", json=grant),
            client.post(f"{GROUPS}/grants/revoke", json=grant),
            client.get(f"{GROUPS}/on", params=named),
        ]
        assert [one.status_code for one in refused] == [422] * 3, kind
        assert len({one.json()["detail"] for one in refused}) == 1, kind
    assert client.get(f"{GROUPS}/{group}").json()["things"] == 0
    assert _history(client) == said
    assert _seen_by(client, "inside") == []


@pytest.mark.parametrize("press", ["remove", "share"])
def test_a_group_another_admin_removed_during_the_press_is_said_to_be_gone(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, press: str
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    said = _history(client)
    access = client.app.state.sharing._access  # type: ignore[attr-defined]
    read = access.lost_with_group

    async def removed_after_the_read(group_id: str) -> Any:
        found = await read(group_id)
        await access.remove_group(group_id)
        return found

    monkeypatch.setattr(access, "lost_with_group", removed_after_the_read)
    if press == "remove":
        answer = client.delete(f"{GROUPS}/{group}")
    else:
        grant = {"object_type": "tag", "object_id": library.tag, "effect": "share"}
        answer = client.put(f"{GROUPS}/grants", json={"group_id": group, **grant})

    assert answer.status_code == 404, answer.text
    # No line for a press that did nothing; the lines from before say the group has gone.
    assert len(_history(client)) == len(said)
    assert _told(client, "inside") == []


def test_lifting_a_restrict_leaves_the_message_of_what_the_group_shares(
    client: TestClient, library: Library
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch")
    _give(client, group, "tag", library.tag)
    withheld = {
        "object_type": "tag",
        "object_id": library.tag,
        "subject_user_id": inside,
        "effect": "restrict",
    }
    assert client.put("/api/sharing", json=withheld).status_code == 200
    added = client.put(f"{GROUPS}/{group}/members", json={"user_ids": [inside]})
    assert added.status_code == 200, added.text
    assert _seen_by(client, "inside") == []

    (left,) = client.post("/api/sharing/revoke", json=withheld).json()["grants"]

    assert (left["effect"], left["direct"]) == ("share", False)
    assert _seen_by(client, "inside") == [library.first]
    [told] = _told(client, "inside")
    assert "seeded tag" in told
