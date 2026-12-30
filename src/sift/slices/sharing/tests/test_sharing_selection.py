# SPDX-License-Identifier: AGPL-3.0-or-later
"""A selection shared with a guest is one request, and leaves what a press on each thing leaves."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.sharing import selection
from sift.slices.sharing.models import MAX_SHARED_AT_ONCE
from sift.slices.sharing.tests.conftest import Library, Reach, db_path, sign_in, visible_ids, write
from sift.slices.sharing.tests.test_sharing_history import feed_lines

pytestmark = [pytest.mark.integration]

SELECTION = "/api/sharing/selection"

_GRANTS = (
    "SELECT object_type, object_id, effect,"
    " EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = g.id) AS by_group"
    " FROM acl_grants g WHERE subject_user_id = ? ORDER BY object_type, object_id, effect"
)
_EVENTS = (
    "SELECT d.verb, d.queue, d.actor_kind, d.actor_id, d.object_kind, d.under,"
    " s.kind, s.subject_id, s.name"
    " FROM workbench_decisions d JOIN workbench_decision_subjects s ON s.decision_id = d.id"
    " WHERE d.verb IN ('shared', 'unshared', 'restricted', 'unrestricted') ORDER BY d.id"
)
#: What each message is about, one that holds several things by each of them.
_MESSAGES = (
    "SELECT m.kind, m.about_kind, COALESCE(t.about_id, m.about_id) AS about FROM messages m"
    " LEFT JOIN message_things t ON t.message_id = m.id"
    " WHERE m.user_id = ? ORDER BY m.about_kind, about"
)
_SEEN = "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ? ORDER BY asset_id"


def _read(client: TestClient, sql: str, *values: object) -> list[tuple[Any, ...]]:
    async def run() -> list[tuple[Any, ...]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            return [tuple(row) for row in await database.fetch_all(sql, values)]
        finally:
            await database.close()

    return asyncio.run(run())


def _things(library: Library, reach: Reach) -> list[dict[str, str | None]]:
    named = [
        ("folder", library.folder),
        ("root", library.root),
        ("item", library.second),
        ("tag", library.tag),
        ("person", library.person),
        ("site", reach.network),
        ("photo_set", reach.photo_set),
        ("global", None),
    ]
    return [{"object_type": kind, "object_id": one} for kind, one in named]


def _left(client: TestClient, guest: str) -> tuple[list[tuple[Any, ...]], ...]:
    """What a press leaves of one guest: grants, messages and the files they may see."""
    return tuple(_read(client, sql, guest) for sql in (_GRANTS, _MESSAGES, _SEEN))


def _events(client: TestClient, since: int) -> list[tuple[Any, ...]]:
    return _read(client, _EVENTS)[since:]


def _both(
    client: TestClient,
    things: list[dict[str, str | None]],
    guests: tuple[str, str],
    effect: str,
    *,
    back: bool = False,
) -> None:
    """The same press for two guests, a request a thing for the first and one for the second: what
    is left of each, and what History was told, is the same."""
    one_by_one, together = guests
    method, path = ("POST", "/revoke") if back else ("PUT", "")
    begun = len(_events(client, 0))
    for thing in things:
        body = {**thing, "subject_user_id": one_by_one, "effect": effect}
        assert client.request(method, f"/api/sharing{path}", json=body).status_code == 200
    told = _events(client, begun)
    sent = {"things": things, "subject_user_id": together, "effect": effect}
    answer = client.request(method, f"{SELECTION}{path}", json=sent)
    assert answer.status_code == 200, answer.text
    # The files are one act of the press, written before its other things.
    assert sorted(_events(client, begun + len(told)), key=str) == sorted(told, key=str)
    assert len(told) == len(things)
    assert _left(client, one_by_one) == _left(client, together)


def test_a_selection_leaves_what_a_press_on_each_thing_leaves(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guests = (sign_in(client, "guest", username="ada"), sign_in(client, "guest", username="kip"))
    sign_in(client, "admin")
    things = _things(library, reach)
    _both(client, things, guests, "share")
    _grants, messages, seen = _left(client, guests[1])
    assert (len(messages), len(seen)) == (len(things), 2), "a message a thing, and both files"
    # Restricting replaces each share, and sharing again each restrict.
    _both(client, things[:5], guests, "restrict")
    assert _left(client, guests[1])[2] == []
    _both(client, things[:5], guests, "restrict", back=True)
    _both(client, things, guests, "share", back=True)
    assert _left(client, guests[1]) == ([], [], [])


def test_a_group_a_guest_is_in_keeps_what_it_gives(
    client: TestClient, library: Library, reach: Reach
) -> None:
    """Taken back from the guest, a thing their group was given stays, as the group's."""
    guests = (sign_in(client, "guest", username="ada"), sign_in(client, "guest", username="kip"))
    sign_in(client, "admin")
    group = client.post("/api/sharing/groups", json={"name": "Friends"}).json()["id"]
    client.put(f"/api/sharing/groups/{group}/members", json={"user_ids": list(guests)})
    given = {"object_type": "tag", "object_id": library.tag}
    client.put("/api/sharing/groups/grants", json={**given, "group_id": group, "effect": "share"})

    things = _things(library, reach)[:4]
    _both(client, things, guests, "share")
    assert {row[3] for row in _left(client, guests[1])[0]} == {0}, "each made to the guest too"
    _both(client, things, guests, "share", back=True)
    assert _left(client, guests[1])[0] == [("tag", library.tag, "share", 1)]


def test_history_reads_a_selection_as_one_line_and_the_guest_sees_it(
    client: TestClient, library: Library, reach: Reach
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    things = _things(library, reach)[2:4]
    body = {"things": [*things, things[0]], "subject_user_id": guest, "effect": "share"}
    assert client.put(SELECTION, json=body).status_code == 200
    line = feed_lines(client)[0]["what"]
    assert line.startswith("You shared ") and line.endswith(" with guest sharing-guest")
    assert len(_events(client, 0)) == 2, "a thing named twice is shared once"
    sign_in(client, "guest")
    assert set(visible_ids(client)) == {library.first, library.second}


@pytest.mark.parametrize(
    ("method", "path"), [("PUT", ""), ("POST", "/revoke")], ids=["shared", "taken back"]
)
def test_one_thing_refused_writes_nothing(
    client: TestClient, library: Library, method: str, path: str
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    gone = new_id()
    kept = {"object_type": "folder", "object_id": library.folder}
    for refused, status, said in (
        ({"object_type": "tag", "object_id": gone}, 404, f"there's no such tag: {gone}"),
        ({"object_type": "tag", "object_id": None}, 422, "a tag grant needs an object to name"),
        ({"object_type": "global", "object_id": gone}, 422, "a global grant names no object"),
    ):
        body = {"things": [kept, refused], "subject_user_id": guest, "effect": "share"}
        answer = client.request(method, f"{SELECTION}{path}", json=body)
        assert (answer.status_code, answer.json()["detail"]) == (status, said)
    assert _left(client, guest) == ([], [], []) and _events(client, 0) == []


def test_only_a_guest_is_shared_with_and_never_their_own_collection(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client, "admin")
    shelf, ours = new_id(), new_id()
    made = "INSERT INTO collections (id, name, owner_id, created_at) VALUES (?, ?, ?, 0)"
    write(db_path(client), [(made, (shelf, "shelf", guest)), (made, (ours, "ours", admin))])
    folder = {"object_type": "folder", "object_id": library.folder}
    both = [{"object_type": "collection", "object_id": one} for one in (ours, shelf)]
    for things, subject, status in (
        ([folder], admin, 409),
        ([folder], new_id(), 404),
        ([folder, *both], guest, 404),
        ([folder, both[0]], guest, 200),
    ):
        body = {"things": things, "subject_user_id": subject, "effect": "share"}
        assert client.put(SELECTION, json=body).status_code == status
    assert len(_left(client, guest)[0]) == 2


def test_a_selection_past_the_cap_is_refused(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    thing = {"object_type": "folder", "object_id": library.folder}
    for method, path in (("PUT", ""), ("POST", "/revoke")):
        for count in (0, MAX_SHARED_AT_ONCE + 1):
            body = {"things": [thing] * count, "subject_user_id": guest, "effect": "share"}
            assert client.request(method, f"{SELECTION}{path}", json=body).status_code == 422
    assert _left(client, guest)[0] == []


@pytest.mark.parametrize(("target_ms", "writes"), [(60_000, 1), (0, 8)], ids=["brief", "long"])
def test_a_selection_is_one_write_until_it_holds_the_writer_too_long(
    client: TestClient,
    library: Library,
    reach: Reach,
    monkeypatch: pytest.MonkeyPatch,
    target_ms: int,
    writes: int,
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    monkeypatch.setattr(selection, "PRESS_HOLD_TARGET_MS", target_ms)
    done: list[int] = []
    real = selection.SelectionSharing._page

    async def counted(self: Any, press: Any, left: Any) -> int:
        done.append(await real(self, press, left))
        return done[-1]

    monkeypatch.setattr(selection.SelectionSharing, "_page", counted)
    body = {"things": _things(library, reach), "subject_user_id": guest, "effect": "share"}
    assert client.put(SELECTION, json=body).status_code == 200
    assert len(done) == writes and sum(done) == 8
    assert len(_left(client, guest)[0]) == 8
    assert _read(client, "SELECT 1 FROM visibility_may_defer") == []
