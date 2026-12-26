# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a group was given, by name, and which of its guests would lose which: each thing named as a
way to it, a page at a time, and never one the admin asking has in a locked Hidden."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.testing.library import hidden_row

from .conftest import Library, db_path, sign_in, write
from .test_sharing_groups import GROUPS, _give, _group, _guests


def _things(client: TestClient, group: str, what: str = "things", **query: int) -> dict[str, Any]:
    answer = client.get(f"{GROUPS}/{group}/{what}", params=query)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _hide(client: TestClient, kind: str, thing: str) -> None:
    write(db_path(client), [hidden_row(kind, thing, sign_in(client, "admin"))])


def test_a_group_lists_each_thing_it_was_given_as_a_way_to_it(
    client: TestClient, library: Library
) -> None:
    _guests(client)
    group = _group(client, "Zebrafinch")
    _give(client, group, "tag", library.tag)
    _give(client, group, "folder", library.folder)
    _give(client, group, "item", library.second, "restrict")

    found = _things(client, group)

    assert found["total"] == 3
    said = {one["kind"]: (one["id"], one["effect"], one["place"]) for one in found["items"]}
    assert said == {
        "tag": (library.tag, "share", None),
        "folder": (library.folder, "share", library.folder),
        "item": (library.second, "restrict", None),
    }
    assert {one["name"] for one in found["items"]} >= {"second.mp4"}
    assert all(one["name"] for one in found["items"])
    # A page at a time, the total with each.
    second = _things(client, group, limit=1, offset=1)
    assert (second["total"], second["items"]) == (3, found["items"][1:2])


def test_the_one_thing_a_group_was_given_is_named_on_the_list(
    client: TestClient, library: Library
) -> None:
    _guests(client)
    one, two, none = (_group(client, name) for name in ("Zebrafinch", "Kestrel", "Merlin"))
    _give(client, one, "root", library.root)
    _give(client, two, "tag", library.tag)
    _give(client, two, "person", library.person)

    only = {group["id"]: group["only"] for group in client.get(GROUPS).json()}

    assert (only[one]["kind"], only[one]["id"]) == ("root", library.root)
    assert only[one]["name"]
    assert (only[two], only[none]) == (None, None)


def test_a_group_given_the_whole_library_lists_it_with_nothing_to_open(
    client: TestClient, library: Library
) -> None:
    """The whole library has no id, name or folder, on its own row and beside a thing that has."""
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    _give(client, group, "global", None)

    whole = {"kind": "global", "id": None, "name": None, "place": None, "effect": "share"}
    assert client.get(GROUPS).json()[0]["only"] == {**whole, "guest": None}
    assert _things(client, group, "losing")["items"] == [{**whole, "guest": "inside"}]

    _give(client, group, "tag", library.tag)
    listed = _things(client, group)["items"]
    assert [(one["kind"], one["id"]) for one in listed] == [("global", None), ("tag", library.tag)]
    assert listed[1]["name"]


def test_each_guest_and_what_they_would_lose_is_a_row_of_its_own(
    client: TestClient, library: Library
) -> None:
    inside, also, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside, also)
    _give(client, group, "tag", library.tag)
    _give(client, group, "person", library.person)
    share = {"object_type": "tag", "object_id": library.tag, "effect": "share"}
    assert client.put("/api/sharing", json={**share, "subject_user_id": also}).status_code == 200

    found = _things(client, group, "losing")

    # The tag was shared with one of them directly, so only the other loses it.
    assert [(one["guest"], one["kind"]) for one in found["items"]] == [
        ("also", "person"),
        ("inside", "person"),
        ("inside", "tag"),
    ]
    counted = client.get(f"{GROUPS}/{group}").json()
    assert found["total"] == 3
    assert len({one["guest"] for one in found["items"]}) == counted["losing_guests"]
    assert len({one["id"] for one in found["items"]}) == counted["losing_things"]


@pytest.mark.parametrize("kind", ["tag", "person", "item", "folder", "root"])
def test_a_thing_in_the_admins_locked_hidden_is_listed_by_its_kind_alone(
    client: TestClient, library: Library, kind: str
) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    thing = {"item": library.first}.get(kind) or str(getattr(library, kind, ""))
    _give(client, group, kind, thing)
    _hide(client, "asset" if kind == "item" else kind, thing)

    bare = {"kind": kind, "id": None, "name": None, "place": None, "effect": "share"}
    for what, guest in (("things", None), ("losing", "inside")):
        assert _things(client, group, what)["items"] == [{**bare, "guest": guest}]
    assert client.get(GROUPS).json()[0]["only"] == {**bare, "guest": None}


def test_an_empty_folder_inside_a_hidden_one_is_withheld_too(
    client: TestClient, library: Library
) -> None:
    _guests(client)
    inner = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, 'clips/inner', 'inner')",
                (inner, library.root, library.folder),
            )
        ],
    )
    group = _group(client, "Zebrafinch")
    _give(client, group, "folder", inner)
    assert _things(client, group)["items"][0]["name"] == "inner"

    _hide(client, "folder", library.folder)

    (one,) = _things(client, group)["items"]
    assert (one["id"], one["name"], one["place"]) == (None, None, None)


def test_a_group_that_is_gone_is_not_found(client: TestClient, library: Library) -> None:
    del library
    sign_in(client, "admin")
    for what in ("things", "losing"):
        assert client.get(f"{GROUPS}/{new_id()}/{what}").status_code == 404


def test_no_guest_reads_what_a_group_was_given(client: TestClient, library: Library) -> None:
    inside, _, _ = _guests(client)
    group = _group(client, "Zebrafinch", inside)
    _give(client, group, "tag", library.tag)
    sign_in(client, "guest", username="inside")
    for what in ("things", "losing"):
        assert client.get(f"{GROUPS}/{group}/{what}").status_code == 403
