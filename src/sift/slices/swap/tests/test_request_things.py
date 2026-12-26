# SPDX-License-Identifier: AGPL-3.0-or-later
"""A request that names things: asked for only where the guest may see the thing, sent as the
thing is when an admin approves and never past what the guest may see, and remembered as sent for
the guest who asked and nobody else.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from sift.kernel import messages
from sift.kernel.access import Effect, ObjectType
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.ids import new_id
from sift.slices.swap import (
    lock,
    offer,
    receipt,
    request_things,
    requests,
    schema,
    sent_to_guests,
)
from sift.slices.swap.live import _Live
from sift.slices.swap.models import Chosen
from sift.slices.swap.request_history import asked_line
from sift.slices.swap.tests.test_requests import (  # noqa: F401
    Rig,
    _feed_said,
    _more_files,
    _said,
    _settled,
    guest_name,
    rig,
)
from sift.testing.fixtures import hide

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13"),
]

_EPOCH = 1_700_000_000


async def _ask(rig: Rig, *things: tuple[str, str], files: tuple[str, ...] = ()) -> Any:  # noqa: F811
    body = {"asset_ids": list(files), "things": [{"kind": k, "id": i} for k, i in things]}
    return await rig.client.post("/api/swap/requests", json=body)


async def _approve(rig: Rig, request_id: str) -> Any:  # noqa: F811
    rig.as_(rig.actors.admin)
    return await rig.client.post(
        f"/api/swap/requests/{request_id}/approve", json={"tunnel_id": "tunnel-host"}
    )


async def _put_on_person(rig: Rig, asset_id: str, person_id: str) -> None:  # noqa: F811
    await rig.database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person_id)
    )
    await rig.sharing.share(
        rig.actors.admin, ObjectType.ITEM, asset_id, rig.actors.guest.id, Effect.SHARE
    )
    await _settled(rig.sharing)


async def _share_folder(rig: Rig, folder_id: str) -> None:  # noqa: F811
    await rig.sharing.share(
        rig.actors.admin, ObjectType.FOLDER, folder_id, rig.actors.guest.id, Effect.SHARE
    )
    await _settled(rig.sharing)


async def _unseen_person(rig: Rig) -> str:  # noqa: F811
    """A person on a file the guest is not shared."""
    person = new_id()
    await rig.database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'unseen', 'unseen', ?)",
        (person, _EPOCH),
    )
    await rig.database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (rig.world.loose, person)
    )
    return person


def _listed(request: dict[str, Any]) -> list[tuple[str, str, str | None, bool, int | None]]:
    return [
        (one["kind"], one["id"], one["name"], one["shared"], one["files"])
        for one in request["files"]["items"]
    ]


async def test_a_guest_asks_for_every_kind_they_may_see_and_nothing_else(rig: Rig) -> None:  # noqa: F811
    world = rig.world
    unseen = await _unseen_person(rig)
    await _share_folder(rig, world.leaf)
    things = [
        ("person", world.person),
        ("site", world.site),
        ("tag", world.tag),
        ("folder", world.leaf),
        ("collection", world.collection),
        ("photo_set", world.photo_set),
    ]

    asked = await _ask(rig, *things, ("person", unseen), ("tag", new_id()), files=(world.twin,))

    assert asked.status_code == 200, asked.text
    mine = asked.json()
    assert _listed(mine) == [
        ("person", world.person, "person", True, 1),
        ("site", world.site, "site", True, 1),
        ("tag", world.tag, "tag", True, 1),
        ("folder", world.leaf, "leaf", True, 2),
        ("collection", world.collection, "collection", True, 1),
        ("photo_set", world.photo_set, "photo set", True, 1),
        ("asset", world.twin, "twin.mp4", True, None),
    ]
    assert mine["files"]["total"] == 7, "one request holds things and a file"

    # A thing the guest may not see and one that does not exist are the same answer.
    hidden = await _ask(rig, ("person", unseen))
    missing = await _ask(rig, ("person", new_id()))
    assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())
    assert hidden.json()["detail"] == requests.NOTHING_TO_ASK

    rig.as_(rig.actors.admin)
    (row,) = await rig.listed()
    assert _listed(row) == _listed(mine), "the admin's card says the same things"
    assert (row["no_longer_shared"], row["deleted_things"], row["already_sent"]) == (0, 0, 0)


async def test_a_request_holds_as_many_things_as_a_swap(rig: Rig, monkeypatch: Any) -> None:  # noqa: F811
    monkeypatch.setattr(requests, "MOST_THINGS", 1)
    refused = await _ask(rig, ("person", rig.world.person), files=(rig.world.solo,))
    assert (refused.status_code, refused.json()["detail"]) == (409, requests.TOO_MANY_THINGS)


async def test_a_thing_is_sent_as_it_is_when_the_admin_approves(rig: Rig) -> None:  # noqa: F811
    world, guest = rig.world, rig.actors.guest
    asked = (await _ask(rig, ("person", world.person))).json()
    assert _listed(asked) == [("person", world.person, "person", True, 1)]
    # On the person after the guest asked, and before Approve: it goes.
    await _put_on_person(rig, world.twin, world.person)

    approved = await _approve(rig, asked["id"])

    assert approved.status_code == 200, approved.text
    session_id = approved.json()["session_id"]
    row = await rig.sessions.row(session_id)
    picks = [Chosen(kind="person", id=world.person)]
    assert row is not None and row.chosen == [{"kind": "person", "id": world.person}]
    assert await rig.sessions.still_asked(session_id, picks) == (picks, {world.solo, world.twin})

    # On the person after Approve: it does not go, though the guest may see it.
    await _put_on_person(rig, world.loose, world.person)
    assert await requests.seen_by_guest(rig.database, guest.id, [world.loose]) == {world.loose}
    assert await rig.sessions.still_asked(session_id, picks) == (picks, {world.solo, world.twin})
    # Unshared after Approve: it does not go either.
    await rig.unshare(world.twin)
    _picks, only = await rig.sessions.still_asked(session_id, picks)
    assert only == {world.solo}

    selection = await offer.files_of(
        rig.access, rig.database, cast(Any, None), rig.actors.admin, picks, only=only
    )
    assert [one.asset.id for one in selection.files] == [world.solo]
    whole = await offer.files_of(rig.access, rig.database, cast(Any, None), rig.actors.admin, picks)
    assert {one.asset.id for one in whole.files} == {world.solo, world.twin, world.loose}


async def test_approval_never_sends_a_file_the_guest_may_not_see(rig: Rig) -> None:  # noqa: F811
    world, admin = rig.world, rig.actors.admin
    # The person is on a file the guest is not shared, beside the one they are.
    await rig.database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (world.loose, world.person)
    )
    asked = (await _ask(rig, ("person", world.person))).json()

    approved = await _approve(rig, asked["id"])

    session_id = approved.json()["session_id"]
    picks = [Chosen(kind="person", id=world.person)]
    # Twice over: what Approve read as the guest, and what the offer is held to.
    assert rig.requests._approved[session_id] == {world.solo}
    assert await rig.sessions.still_asked(session_id, picks) == (picks, {world.solo})
    as_host = await offer.files_of(rig.access, rig.database, cast(Any, None), admin, picks)
    assert {one.asset.id for one in as_host.files} == {world.solo, world.loose}


async def test_a_thing_gone_or_unseen_is_left_out_and_said(rig: Rig) -> None:  # noqa: F811
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    other = new_id()
    await rig.database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'other', 'other', ?)",
        (other, _EPOCH),
    )
    await rig.database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (world.twin, other)
    )
    asked = (
        await _ask(rig, ("person", world.person), ("person", other), ("tag", world.tag))
    ).json()
    assert len(asked["files"]["items"]) == 3
    await rig.database.execute("DELETE FROM tags WHERE id = ?", (world.tag,))
    await rig.unshare(world.twin)

    rig.as_(admin)
    (row,) = await rig.listed()
    assert sorted(_listed(row), key=lambda one: one[3], reverse=True) == [
        ("person", world.person, "person", True, 1),
        ("person", other, "other", False, None),
    ]
    assert (row["deleted_things"], row["no_longer_shared"]) == (1, 1)
    rig.as_(guest)
    (mine,) = await rig.listed("/mine")
    assert _listed(mine) == [("person", world.person, "person", True, 1)]
    assert "deleted_things" not in mine and "already_sent" not in mine

    approved = await _approve(rig, asked["id"])
    opened = await rig.sessions.row(approved.json()["session_id"])
    assert opened is not None and opened.chosen == [{"kind": "person", "id": world.person}]

    # Hidden shut: a person in this admin's Hidden is not named on the card.
    await hide(rig.database, "person", world.person, admin.id)
    await _settled(rig.sharing)
    (row,) = await rig.listed()
    assert [one["id"] for one in row["files"]["items"]] == [other]


async def test_a_song_is_asked_for_and_sent_with_the_files_the_guest_may_see(rig: Rig) -> None:  # noqa: F811
    world, song = rig.world, new_id()
    await rig.database.execute(
        "INSERT INTO songs (id, name, name_sort, created_at, created_by_kind)"
        " VALUES (?, 'Harbour Lights', 'harbour lights', ?, 'user')",
        (song, _EPOCH),
    )
    # On a file the guest is shared, and on one they are not.
    for asset_id in (world.solo, world.loose):
        await rig.database.execute(
            "INSERT INTO song_files (asset_id, song_id, source, added_at) VALUES (?, ?, NULL, 0)",
            (asset_id, song),
        )

    asked = await _ask(rig, ("song", song), ("song", new_id()))

    assert asked.status_code == 200, asked.text
    assert _listed(asked.json()) == [("song", song, "Harbour Lights", True, 1)]
    approved = await _approve(rig, asked.json()["id"])
    assert approved.status_code == 200, approved.text
    session_id = approved.json()["session_id"]
    row = await rig.sessions.row(session_id)
    assert row is not None and row.chosen == [{"kind": "song", "id": song}]
    assert rig.requests._approved[session_id] == {world.solo}


async def test_a_collection_deleted_since_is_left_off_the_card_and_counted(rig: Rig) -> None:  # noqa: F811
    world = rig.world
    things = (("collection", world.collection), ("photo_set", world.photo_set))
    asked = (await _ask(rig, *things)).json()
    assert asked["files"]["total"] == 2
    await rig.database.execute("DELETE FROM collections WHERE id = ?", (world.collection,))

    rig.as_(rig.actors.admin)
    (row,) = await rig.listed()

    assert _listed(row) == [("photo_set", world.photo_set, "photo set", True, 1)]
    assert (row["deleted_things"], row["no_longer_shared"]) == (1, 0)
    approved = await _approve(rig, asked["id"])
    opened = await rig.sessions.row(approved.json()["session_id"])
    assert opened is not None and opened.chosen == [{"kind": "photo_set", "id": world.photo_set}]


async def test_a_guest_turned_off_may_see_none_of_what_they_asked_for(rig: Rig) -> None:  # noqa: F811
    world = rig.world
    await _ask(rig, ("person", world.person))
    await rig.database.execute("UPDATE users SET disabled = 1 WHERE id = ?", (rig.actors.guest.id,))

    rig.as_(rig.actors.admin)
    (row,) = await rig.listed()

    assert _listed(row) == [("person", world.person, "person", False, None)]
    assert (row["state"], row["no_longer_shared"]) == ("withdrawn", 1)


async def test_things_with_nothing_left_refuse_approve_as_files_do(rig: Rig) -> None:  # noqa: F811
    world, guest = rig.world, rig.actors.guest
    asked = (await _ask(rig, ("tag", world.tag))).json()
    await rig.unshare(world.solo)

    refused = await _approve(rig, asked["id"])

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        requests.nothing_left(guest_name(guest)),
    )
    assert rig.sessions._live == {}
    (row,) = await rig.listed()
    assert row["state"] == "waiting"


async def test_more_files_than_a_swap_offers_refuse_approve(rig: Rig, monkeypatch: Any) -> None:  # noqa: F811
    world, guest = rig.world, rig.actors.guest
    await _share_folder(rig, world.leaf)
    asked = (await _ask(rig, ("folder", world.leaf))).json()
    monkeypatch.setattr(request_things, "MAX_OFFER_FILES", 1)

    refused = await _approve(rig, asked["id"])

    assert refused.status_code == 409
    assert refused.json()["detail"] == requests.too_many_files(guest_name(guest))
    (row,) = await rig.listed()
    assert row["state"] == "waiting", "the admin can still decline it"


async def test_what_a_guest_was_sent_is_said_on_their_next_request(rig: Rig) -> None:  # noqa: F811
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    first = (await _ask(rig, files=(world.solo,))).json()
    opened = (await _approve(rig, first["id"])).json()["session_id"]
    await rig.requests.sent_whole(opened, [world.solo])
    # A swap nobody asked for has no guest on record.
    await rig.requests.sent_whole("started-by-hand", [world.twin])
    stored = await rig.database.fetch_all(
        "SELECT s.user_id, a.id, s.session_id FROM swap_sent s JOIN assets a USING (identity)"
    )
    assert [tuple(row) for row in stored] == [(guest.id, world.solo, opened)]
    await rig.sessions.end(opened)

    rig.as_(guest)
    by_thing = (await _ask(rig, ("person", world.person), files=(world.twin,))).json()
    by_file = (await _ask(rig, files=(world.solo, world.twin))).json()
    assert "already_sent" not in by_thing

    rig.as_(admin)
    rows = {one["id"]: one for one in await rig.listed()}
    assert rows[by_thing["id"]]["already_sent"] == 1, "the person's file that was sent"
    assert rows[by_file["id"]]["already_sent"] == 1
    for request_id in (by_thing["id"], by_file["id"]):
        sent = (await rig.client.get(f"/api/swap/requests/{request_id}/sent")).json()
        assert sent["total"] == 1
        assert [(one["id"], one["name"]) for one in sent["items"]] == [(world.solo, "solo.mp4")]
        assert sent["items"][0]["sent_at"] > 0
    guests = (await rig.client.get("/api/swap/sent")).json()
    assert [(one["guest_id"], one["files"], one["requests"]) for one in guests["items"]] == [
        (guest.id, 1, 3)
    ]
    theirs = (await rig.client.get(f"/api/swap/sent/{guest.id}")).json()
    assert [one["id"] for one in theirs["items"]] == [world.solo] and theirs["total"] == 1

    # Hidden shut: a file in this admin's Hidden is counted nowhere on the card and not named.
    await hide(rig.database, "asset", world.solo, admin.id)
    await _settled(rig.sharing)
    rows = {one["id"]: one for one in await rig.listed()}
    assert rows[by_file["id"]]["already_sent"] == 0
    assert (await rig.client.get(f"/api/swap/sent/{guest.id}")).json() == {"items": [], "total": 0}
    # Nor is the guest listed for it, or counted: the number would say a hidden file was sent.
    assert (await rig.client.get("/api/swap/sent")).json() == {"items": [], "total": 0}
    await rig.requests.sent_whole(opened, [world.twin])
    guests = (await rig.client.get("/api/swap/sent")).json()
    assert [(one["guest_id"], one["files"]) for one in guests["items"]] == [(guest.id, 1)]
    rig.as_(replace(admin, show_hidden=True))
    guests = (await rig.client.get("/api/swap/sent")).json()
    assert [(one["guest_id"], one["files"]) for one in guests["items"]] == [(guest.id, 2)]
    assert (await rig.client.get(f"/api/swap/sent/{guest.id}")).json()["total"] == 2


async def test_a_request_of_a_guest_sent_nothing_lists_nothing_sent(rig: Rig) -> None:  # noqa: F811
    asked = (await _ask(rig, ("person", rig.world.person), files=(rig.world.twin,))).json()
    rig.as_(rig.actors.admin)
    sent = await rig.client.get(f"/api/swap/requests/{asked['id']}/sent")
    assert (sent.status_code, sent.json()) == (200, {"items": [], "total": 0})


async def test_a_guest_reads_nobodys_record_of_what_was_sent(rig: Rig) -> None:  # noqa: F811
    world, guest = rig.world, rig.actors.guest
    asked = (await _ask(rig, files=(world.solo,))).json()
    for path in (
        "/api/swap/sent",
        f"/api/swap/sent/{guest.id}",
        f"/api/swap/requests/{asked['id']}/sent",
    ):
        assert (await rig.client.get(path)).status_code == 403, path


async def test_a_swap_that_ends_says_which_files_it_sent_whole(rig: Rig) -> None:  # noqa: F811
    world = rig.world
    told: list[tuple[str, list[str]]] = []

    async def sent_whole(session_id: str, asset_ids: list[str]) -> None:
        told.append((session_id, list(asset_ids)))

    files = [SimpleNamespace(key=world.solo), SimpleNamespace(key=world.twin)]
    sending = SimpleNamespace(offer=SimpleNamespace(files=files), done_files={1})
    live = SimpleNamespace(
        id="a-swap",
        short_id="a-swap",
        owner=SimpleNamespace(sent_whole=sent_whole),
        sending_half=lambda: sending,
    )
    await _Live.keep_receipt(cast(Any, live))
    assert told == [("a-swap", [world.twin])], "only the files sent whole"

    sending.done_files = set()
    await _Live.keep_receipt(cast(Any, live))
    assert len(told) == 1, "a swap that sent nothing tells nobody"


async def test_a_swap_ends_though_what_it_sent_cannot_be_kept(rig: Rig) -> None:  # noqa: F811
    asked = (await _ask(rig, files=(rig.world.solo,))).json()
    opened = (await _approve(rig, asked["id"])).json()["session_id"]
    live = cast(Any, rig.sessions.live(opened))
    live.offer = SimpleNamespace(files=[SimpleNamespace(key=rig.world.solo)])
    live.done_files = {0}
    await rig.database.execute("DROP TABLE swap_sent")

    with capture_logs() as written:
        await rig.sessions.end(opened)

    (said,) = [one for one in written if one["event"] == "swap.sent_not_kept"]
    assert (said["swap"], said["error"]) == (live.short_id, "OperationalError")
    row = await rig.sessions.row(opened)
    assert row is not None and row.state == "ended"
    assert rig.sessions.live(opened) is None
    assert await receipt.read(rig.database, opened) is not None, "its receipt is kept"


async def test_the_step_adds_things_and_sent_beside_requests_already_kept(rig: Rig) -> None:  # noqa: F811
    world = rig.world
    before = (await _ask(rig, files=(world.solo,))).json()
    async with rig.database.write() as connection:
        await connection.execute("DROP TABLE swap_request_things")
        await connection.execute("DROP TABLE swap_sent")
        await schema.initialize(connection, 13)

    (mine,) = await rig.listed("/mine")
    assert (mine["id"], _listed(mine)) == (
        before["id"],
        [("asset", world.solo, "solo.mp4", True, None)],
    )
    approved = await _approve(rig, before["id"])
    row = await rig.sessions.row(approved.json()["session_id"])
    assert row is not None and row.chosen == [{"kind": "asset", "id": world.solo}]
    rig.as_(rig.actors.guest)
    assert (await _ask(rig, ("person", world.person))).status_code == 200


async def test_one_wish_never_waits_twice(rig: Rig) -> None:  # noqa: F811
    world, admin, guest = rig.world, rig.actors.admin, rig.actors.guest
    first = (await _ask(rig, ("person", world.person), files=(world.solo,))).json()
    assert first["already_waiting"] == 0

    name = first["files"]["items"][0]["name"]
    same_file = await _ask(rig, files=(world.solo,))
    same_thing = await _ask(rig, ("person", world.person))
    both = await _ask(rig, ("person", world.person), files=(world.solo,))
    assert (same_file.status_code, same_file.json()["detail"]) == (
        409,
        "You already asked for the file solo.mp4, and that request is still waiting for an admin.",
    )
    assert same_thing.json()["detail"] == (
        f"You already asked for the person {name}, and that request is still waiting for an admin."
    )
    assert both.json()["detail"] == requests.already_waiting(
        [("person", "a"), ("asset", "b")], None
    )

    # What is new goes in a request of its own, and what already waits is counted, not repeated.
    more = (
        await _ask(rig, ("person", world.person), ("tag", world.tag), files=(world.twin,))
    ).json()
    assert more["already_waiting"] == 1
    assert [(one["kind"], one["id"]) for one in more["files"]["items"]] == [
        ("tag", world.tag),
        ("asset", world.twin),
    ]
    rig.as_(admin)
    assert len(await rig.listed()) == 2

    # Answered or withdrawn, it can be asked for again.
    await rig.client.post(f"/api/swap/requests/{first['id']}/decline")
    rig.as_(guest)
    assert (await _ask(rig, files=(world.solo,))).status_code == 200


async def _sent(rig: Rig, *files: str) -> str:  # noqa: F811
    """A swap opened for a request of these files that sent each whole, and ended."""
    rig.as_(rig.actors.guest)
    asked = (await _ask(rig, files=files)).json()
    opened = (await _approve(rig, asked["id"])).json()["session_id"]
    await rig.requests.sent_whole(opened, list(files))
    await rig.sessions.end(opened)
    rig.as_(rig.actors.guest)
    return str(opened)


async def test_a_file_deleted_and_imported_again_is_still_one_the_guest_was_sent(rig: Rig) -> None:  # noqa: F811
    guest, admin = rig.actors.guest, rig.actors.admin
    first, again = await _more_files(rig, 2)
    await _sent(rig, first)
    row = await rig.database.fetch_one("SELECT identity FROM assets WHERE id = ?", (first,))
    assert row is not None
    await rig.database.execute("DELETE FROM assets WHERE id = ?", (first,))
    assert await sent_to_guests.sent_to(rig.database, guest.id) == frozenset()

    # The same bytes imported again are another row of the library with the same identity.
    await rig.database.execute(
        "UPDATE assets SET identity = ? WHERE id = ?", (row["identity"], again)
    )
    assert await sent_to_guests.sent_to(rig.database, guest.id) == {again}
    later = (await _ask(rig, files=(again,))).json()
    rig.as_(admin)
    rows = {one["id"]: one for one in await rig.listed()}
    assert rows[later["id"]]["already_sent"] == 1
    theirs = (await rig.client.get(f"/api/swap/sent/{guest.id}")).json()
    assert [one["id"] for one in theirs["items"]] == [again]


async def test_a_file_sent_again_keeps_the_day_it_was_first_sent(rig: Rig) -> None:  # noqa: F811
    world, guest = rig.world, rig.actors.guest
    first = await _sent(rig, world.solo)
    await rig.database.execute("UPDATE swap_sent SET sent_at = 100")

    await sent_to_guests.keep(rig.database, guest.id, first, [world.solo, world.twin], 200)

    when = await sent_to_guests.when_sent(rig.database, guest.id, [world.solo, world.twin])
    assert when == {world.solo: 100, world.twin: 200}


async def test_approve_leaves_out_what_the_guest_was_already_sent(rig: Rig) -> None:  # noqa: F811
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    await _sent(rig, world.solo)
    again = (await _ask(rig, files=(world.solo,))).json()

    refused = await _approve(rig, again["id"])
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        requests.all_sent_before(guest_name(guest)),
    )
    (row,) = [one for one in await rig.listed() if one["id"] == again["id"]]
    assert row["state"] == "waiting"

    ticked = await rig.client.post(
        f"/api/swap/requests/{again['id']}/approve",
        json={"tunnel_id": "tunnel-host", "send_again": True},
    )
    assert ticked.status_code == 200, ticked.text
    assert rig.requests._approved[ticked.json()["session_id"]] == {world.solo}
    await rig.sessions.end(ticked.json()["session_id"])

    rig.as_(guest)
    both = (await _ask(rig, files=(world.solo, world.twin))).json()
    opened = (await _approve(rig, both["id"])).json()["session_id"]
    assert rig.requests._approved[opened] == {world.twin}, "the file already sent stays behind"
    assert admin.is_admin


async def test_undo_of_a_decline_is_refused_once_the_same_thing_is_asked_again(rig: Rig) -> None:  # noqa: F811
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    person = (await _ask(rig, ("person", world.person))).json()["id"]
    tag = (await _ask(rig, ("tag", world.tag))).json()["id"]
    rig.as_(admin)
    for one in (person, tag):
        assert (await rig.client.post(f"/api/swap/requests/{one}/decline")).status_code == 204
    rig.as_(guest)
    assert (await _ask(rig, ("person", world.person))).status_code == 200

    rig.as_(admin)
    refused = await rig.client.post(f"/api/swap/requests/{person}/decline/undo")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        requests.asked_again(guest_name(guest)),
    )
    # A newer request for another thing is no answer to this one.
    assert (await rig.client.post(f"/api/swap/requests/{tag}/decline/undo")).status_code == 204


async def test_history_and_the_message_name_the_things_asked_for(rig: Rig) -> None:  # noqa: F811
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    name = guest_name(guest)
    one = (await _ask(rig, ("person", world.person))).json()["id"]
    assert await _feed_said(rig, "swap_asked") == [f"{name} asked for a swap of the person person"]
    assert [words for _kind, words, _acts in await _said(rig.database, admin)] == [
        f"{name} asked for a swap of the person person"
    ]
    rig.as_(admin)
    assert (await rig.client.post(f"/api/swap/requests/{one}/decline")).status_code == 204
    by = f"admin-{admin.id}"
    assert await _feed_said(rig, "swap_declined", by) == [
        f"{by} declined a swap of the person person that guest {name} asked for"
    ]
    (row,) = await rig.listed()
    assert row["declined_by_you"] is True, "a decline of things alone still says who declined"

    rig.as_(guest)
    mixed = (
        await _ask(rig, ("tag", world.tag), ("site", world.site), files=(world.solo, world.twin))
    ).json()["id"]
    assert [words for _kind, words, _acts in await _said(rig.database, admin)] == [
        f"{name} asked for a swap of the Site site, the tag tag and 2 files"
    ]
    assert (await rig.client.post(f"/api/swap/requests/{mixed}/withdraw")).status_code == 204
    assert await _feed_said(rig, "swap_withdrawn") == [
        f"{name} withdrew a request for a swap of the tag tag, the Site site and 2 files"
    ]
    assert messages.Kind.SWAP_ASKED not in [
        kind for kind, _w, _a in await _said(rig.database, admin)
    ]


def test_what_was_asked_names_one_of_a_kind_and_counts_several() -> None:
    seen = [("person", "p1"), ("tag", "t1"), ("tag", "t2"), ("asset", "a1")]
    line = asked_line(seen, {("person", "p1"): "Ava Example", ("asset", "a1"): None})
    assert text_of(line) == "the person Ava Example, 2 tags and 1 file"
    assert [(one.kind, one.id) for one in line if one.kind] == [("person", "p1")]
