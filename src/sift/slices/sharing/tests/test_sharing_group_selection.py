# SPDX-License-Identifier: AGPL-3.0-or-later
"""A selection shared with a group is one request, and leaves what a press on each thing leaves."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import visibility_withdrawing
from sift.kernel.ids import new_id
from sift.slices.sharing import group_selection
from sift.slices.sharing.models import MAX_SHARED_AT_ONCE
from sift.slices.sharing.tests.conftest import Library, Reach, sign_in, visible_ids
from sift.slices.sharing.tests.test_sharing_history import feed_lines
from sift.slices.sharing.tests.test_sharing_selection import _events, _left, _read, _things

pytestmark = [pytest.mark.integration]

GRANTS = "/api/sharing/groups/grants"
SELECTION = f"{GRANTS}/selection"

_HELD = (
    "SELECT object_type, object_id, effect FROM acl_group_grants WHERE group_id = ?"
    " ORDER BY object_type, object_id, effect"
)

Pair = tuple[str, list[str]]


def _group(client: TestClient, name: str, *usernames: str) -> Pair:
    """A group and its guests; the client is left signed in as the admin."""
    guests = [sign_in(client, "guest", username=one) for one in usernames]
    sign_in(client, "admin")
    group = str(client.post("/api/sharing/groups", json={"name": name}).json()["id"])
    client.put(f"/api/sharing/groups/{group}/members", json={"user_ids": guests})
    return group, guests


def _both(
    client: TestClient,
    things: list[dict[str, str | None]],
    pairs: tuple[Pair, Pair],
    effect: str,
    *,
    back: bool = False,
) -> None:
    """The same press on two groups, a request a thing for the first and one for the second: what
    each holds, what is left of each guest and what History was told are the same."""
    (one_by_one, theirs), (together, others) = pairs
    method, path = ("POST", "/revoke") if back else ("PUT", "")
    begun = len(_events(client, 0))
    for thing in things:
        body = {**thing, "group_id": one_by_one, "effect": effect}
        assert client.request(method, f"{GRANTS}{path}", json=body).status_code == 200
    told = _events(client, begun)
    sent = {"things": things, "group_id": together, "effect": effect}
    answer = client.request(method, f"{SELECTION}{path}", json=sent)
    assert answer.status_code == 200, answer.text
    assert sorted(_events(client, begun + len(told)), key=str) == sorted(told, key=str)
    assert len(told) == len(things)
    assert _read(client, _HELD, one_by_one) == _read(client, _HELD, together)
    for guest, other in zip(theirs, others, strict=True):
        assert _left(client, guest) == _left(client, other)


def test_a_selection_leaves_what_a_press_on_each_thing_leaves(
    client: TestClient, library: Library, reach: Reach
) -> None:
    pairs = (_group(client, "Friends", "ada", "kip"), _group(client, "Cousins", "ivo", "mae"))
    things = _things(library, reach)
    # One guest of each was given the tag directly too: it stays theirs whatever the group does.
    for guest in (pairs[0][1][0], pairs[1][1][0]):
        body = {"object_type": "tag", "object_id": library.tag, "effect": "share"}
        client.put("/api/sharing", json={**body, "subject_user_id": guest})
    _both(client, things, pairs, "share")
    grants, messages, seen = _left(client, pairs[1][1][1])
    assert (len(grants), len(messages), len(seen)) == (8, 8, 2)
    _both(client, things[:5], pairs, "restrict")
    assert _left(client, pairs[1][1][1])[2] == []
    _both(client, things[:5], pairs, "restrict", back=True)
    _both(client, things, pairs, "share", back=True)
    assert _left(client, pairs[1][1][1])[0] == []
    assert [row[:2] for row in _left(client, pairs[1][1][0])[0]] == [("tag", library.tag)]
    assert _read(client, "SELECT 1 FROM visibility_may_defer") == []


def test_history_reads_it_as_one_line_and_a_guest_sees_it(
    client: TestClient, library: Library, reach: Reach
) -> None:
    group, _guests = _group(client, "Friends", "ada")
    things = _things(library, reach)[2:4]
    body = {"things": [*things, things[0]], "group_id": group, "effect": "share"}
    before = len(_events(client, 0))
    assert client.put(SELECTION, json=body).status_code == 200
    line = feed_lines(client)[0]["what"]
    assert line.startswith("You shared ") and line.endswith(" with the group Friends")
    assert len(_events(client, before)) == 2, "a thing named twice is shared once"
    sign_in(client, "guest", username="ada")
    assert set(visible_ids(client)) == {library.first, library.second}


@pytest.mark.parametrize(
    ("method", "path"), [("PUT", ""), ("POST", "/revoke")], ids=["shared", "taken back"]
)
def test_one_thing_refused_writes_nothing(
    client: TestClient, library: Library, method: str, path: str
) -> None:
    group, _guests = _group(client, "Friends", "ada")
    gone = new_id()
    kept = {"object_type": "folder", "object_id": library.folder}
    tag = {"object_type": "tag", "object_id": gone}
    for things, whom, status, said in (
        ([kept, tag], group, 404, f"there's no such tag: {gone}"),
        ([kept, {**tag, "object_id": None}], group, 422, "a tag grant needs an object to name"),
        ([kept], gone, 404, "There's no such group."),
    ):
        body = {"things": things, "group_id": whom, "effect": "share"}
        answer = client.request(method, f"{SELECTION}{path}", json=body)
        assert (answer.status_code, answer.json()["detail"]) == (status, said)
    for count in (0, MAX_SHARED_AT_ONCE + 1):
        body = {"things": [kept] * count, "group_id": group, "effect": "share"}
        assert client.request(method, f"{SELECTION}{path}", json=body).status_code == 422
    assert _read(client, _HELD, group) == [] and _events(client, 0) == []


def test_a_group_removed_during_the_press_is_said_to_be_gone(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    group, guests = _group(client, "Friends", "ada")
    sharing = client.app.state.sharing  # type: ignore[attr-defined]
    real = sharing._group_selection._named

    async def removed_first(kind: Any, thing: Any) -> Any:
        await sharing._access.remove_group(group)
        return await real(kind, thing)

    monkeypatch.setattr(sharing._group_selection, "_named", removed_first)
    thing = {"object_type": "tag", "object_id": library.tag}
    body = {"things": [thing], "group_id": group, "effect": "share"}
    answer = client.put(SELECTION, json=body)
    assert (answer.status_code, answer.json()["detail"]) == (404, "There's no such group.")
    assert _events(client, 0) == [] and _left(client, guests[0]) == ([], [], [])


@pytest.mark.parametrize(("target_ms", "writes"), [(60_000, 1), (0, 8)], ids=["brief", "long"])
def test_it_is_one_write_until_it_holds_the_writer_too_long(
    client: TestClient,
    library: Library,
    reach: Reach,
    monkeypatch: pytest.MonkeyPatch,
    target_ms: int,
    writes: int,
) -> None:
    group, guests = _group(client, "Friends", "ada", "kip", "mae")
    monkeypatch.setattr(group_selection, "PRESS_HOLD_TARGET_MS", target_ms)
    done: list[int] = []
    real = group_selection.GroupSelectionSharing._page

    async def counted(self: Any, press: Any, left: Any) -> int:
        done.append(await real(self, press, left))
        return done[-1]

    monkeypatch.setattr(group_selection.GroupSelectionSharing, "_page", counted)
    body = {"things": _things(library, reach), "group_id": group, "effect": "share"}
    assert client.put(SELECTION, json=body).status_code == 200
    assert len(done) == writes and sum(done) == 8
    assert [len(_left(client, one)[0]) for one in guests] == [8, 8, 8]


def test_who_is_told_of_a_press_on_a_group(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A guest with files still to be taken is told their library moved, and that things went once
    they have; a group with nobody in it tells nobody."""
    group, guests = _group(client, "Friends", "ada")
    empty, _nobody = _group(client, "Nobody yet")
    thing = {"object_type": "tag", "object_id": library.tag}
    body = {"things": [thing], "effect": "share"}
    assert client.put(SELECTION, json={**body, "group_id": group}).status_code == 200
    told: list[tuple[str, Any]] = []
    monkeypatch.setattr(group_selection, "announce", lambda to, _about: told.append(("moved", to)))
    monkeypatch.setattr(group_selection, "announce_taken", lambda to: told.append(("went", to)))

    assert client.put(SELECTION, json={**body, "group_id": empty}).status_code == 200
    assert told == []

    async def files_left(_connection: Any, _user_id: str) -> bool:
        return True

    monkeypatch.setattr(visibility_withdrawing, "takes_later", files_left)
    answer = client.post(f"{SELECTION}/revoke", json={**body, "group_id": group})
    assert answer.status_code == 200
    [(what, whom)] = told
    assert what == "moved" and guests[0] in whom.users
