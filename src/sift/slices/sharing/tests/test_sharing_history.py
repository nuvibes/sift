# SPDX-License-Identifier: AGPL-3.0-or-later
"""What History says of a share: the thing and the guest by name, each a way to it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.sharing.tests.conftest import Library, db_path, sign_in, write

pytestmark = [pytest.mark.integration]

GUESTS = "/settings/users#users.guests"
GROUPS = "/settings/users#users.groups"


def _press(client: TestClient, path: str, body: dict[str, Any], method: str = "PUT") -> Any:
    answer = client.request(method, f"/api/sharing{path}", json=body)
    assert answer.status_code < 300, answer.text
    return answer.json() if answer.content else None


def feed_lines(client: TestClient) -> list[dict[str, Any]]:
    """The feed, newest first, each line with its words as one sentence."""
    items = client.get("/api/ledger").json()["items"]
    return [{**one, "what": "".join(piece["text"] for piece in one["pieces"])} for one in items]


def _linked(line: dict[str, Any]) -> dict[str, str | None]:
    return {one["text"]: one["href"] for one in line["pieces"] if one["kind"]}


def test_a_share_names_the_thing_and_the_guest_and_links_both(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, '', 'Poolside Movies')",
                (new_id(), library.root),
            )
        ],
    )
    for object_type, object_id, effect in (
        ("folder", library.folder, "share"),
        ("root", library.root, "share"),
        ("global", None, "share"),
        ("tag", library.tag, "restrict"),
    ):
        _press(
            client,
            "",
            {
                "object_type": object_type,
                "object_id": object_id,
                "subject_user_id": guest,
                "effect": effect,
            },
        )

    private, shared = feed_lines(client)[:2]
    assert private["what"] == "You kept the tag seeded tag private from guest sharing-guest"
    # Two whole folders and the library are one press: nothing is named "a share".
    assert shared["what"] == ("You shared the whole library and 2 folders with guest sharing-guest")
    assert _linked(shared)["sharing-guest"] == GUESTS


def test_one_folder_taken_back_is_named_and_not_counted(
    client: TestClient, library: Library
) -> None:
    """ "You stopped sharing 1 folder with guest wren" told an admin nothing."""
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    grant = {
        "object_type": "folder",
        "object_id": library.folder,
        "subject_user_id": guest,
        "effect": "share",
    }
    _press(client, "", grant)
    _press(client, "/revoke", grant, "POST")

    line = feed_lines(client)[0]
    assert line["what"] == "You stopped sharing the folder clips with guest sharing-guest"
    assert set(_linked(line)) == {"clips", "sharing-guest"}
    assert all(_linked(line).values())


def test_a_group_is_said_as_the_group_and_two_of_them_as_two(
    client: TestClient, library: Library
) -> None:
    """Never "the group 2 groups of guests"; one that is gone says so, unlinked."""
    sign_in(client, "admin")
    made = [_press(client, "/groups", {"name": name}, "POST") for name in ("Friends", "Cousins")]
    assert feed_lines(client)[0]["what"] == "You created 2 groups of guests"

    _press(client, f"/groups/{made[0]['id']}", {}, "DELETE")
    line = feed_lines(client)[0]
    assert line["what"] == "You removed the group Friends"
    assert _linked(line) == {}

    _press(
        client,
        "/groups/grants",
        {
            "group_id": made[1]["id"],
            "object_type": "tag",
            "object_id": library.tag,
            "effect": "share",
        },
    )
    line = feed_lines(client)[0]
    assert line["what"] == "You shared the tag seeded tag with the group Cousins"
    assert _linked(line)["Cousins"] == GROUPS
