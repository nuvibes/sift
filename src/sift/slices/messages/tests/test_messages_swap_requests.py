# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's request for a swap in the message center: every admin is told while it waits, with
Approve and Decline on the row, and the guest who asked is told the answer; nobody else is told
anything, and the admins' message goes once the request stops waiting or its guest is turned off.
"""

from __future__ import annotations

import time

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel import messages
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.sentences_pieces import said, text_of, thing
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.messages import Kind, Reader, Stored, Thing
from sift.slices.messages.sentences import (
    ACTIONS,
    HOLDS,
    REQUESTS,
    held_by,
    names_of,
    sentence_of,
)
from sift.testing.fixtures import Actors, create_user

pytestmark = [pytest.mark.integration]


def _said(kind: Kind, name: str | None) -> str:
    one = Stored(id="m", kind=kind.value, about=Thing("swap_request", "r"), at=0, read_at=None)
    return "".join(piece.text for piece in sentence_of(one, name))


def test_each_requests_sentence_and_presses() -> None:
    assert _said(Kind.SWAP_ASKED, "oren") == "oren asked for a swap"
    assert _said(Kind.SWAP_ASKED, None) == "A guest asked for a swap"
    assert _said(Kind.SWAP_APPROVED, "oren") == "Your request for a swap was approved"
    assert _said(Kind.SWAP_DECLINED, None) == "Your request for a swap was declined"
    one = Stored(id="m", kind=Kind.SWAP_ASKED, about=Thing("swap_request", "r"), at=0, read_at=None)
    assert [piece.href for piece in sentence_of(one, "oren")] == [REQUESTS, None]
    assert sentence_of(Stored("m", Kind.SWAP_DECLINED, None, 0, None), None)[0].id is None
    assert [act.id for act in ACTIONS[Kind.SWAP_ASKED]] == ["approve", "decline"]
    assert Kind.SWAP_APPROVED not in ACTIONS and Kind.SWAP_DECLINED not in ACTIONS


async def test_a_request_is_said_with_what_its_owner_says_it_holds(
    actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, list[str]]] = []

    async def holds(viewer: Viewer, ids: list[str]) -> dict[str, tuple[object, ...]]:
        asked.append((viewer.id, list(ids)))
        return {"r1": said("the tag ", thing("tag", "t1", "poolside"))}

    monkeypatch.setitem(HOLDS, "swap_request", holds)
    told = tuple(
        Stored(id=one, kind=Kind.SWAP_ASKED, about=Thing("swap_request", one), at=0, read_at=None)
        for one in ("r1", "r2")
    )
    shared = Stored(id="s", kind=Kind.SHARED, about=Thing("tag", "t1"), at=0, read_at=None)

    held = await held_by(actors.admin, (*told, shared))

    assert asked == [(actors.admin.id, ["r1", "r2"])], "asked once, for the kind that has an owner"
    assert set(held) == {"r1"}
    named, bare = (sentence_of(one, "oren", held.get(one.id, ())) for one in told)
    assert text_of(named) == "oren asked for a swap of the tag poolside"
    assert [(piece.kind, piece.id) for piece in named][-1] == ("tag", "t1")
    assert text_of(bare) == "oren asked for a swap"


async def _request(database: Database, guest: Viewer, *, waits: bool = True) -> str:
    now = int(time.time())
    request_id = new_id()
    await database.execute(
        "INSERT INTO swap_requests (id, user_id, asked_at, expires_at, state)"
        " VALUES (?, ?, ?, ?, ?)",
        (request_id, guest.id, now, now + 60, "waiting" if waits else "declined"),
    )
    return request_id


async def _words(database: Database, viewer: Viewer) -> list[str]:
    reader = Reader(user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=False)
    found = await messages.shown(database, reader, limit=50)
    names = await names_of(database, found.messages)
    return ["".join(p.text for p in sentence_of(one, names.get(one.id))) for one in found.messages]


async def test_admins_are_told_while_it_waits_and_the_guest_of_the_answer(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    other_admin = await create_user(temp_db, Role.ADMIN)
    other_guest = await create_user(temp_db, Role.GUEST)
    request_id = await _request(temp_db, actors.guest)
    about = Thing("swap_request", request_id)
    async with temp_db.write() as connection:
        await messages.post_to_admins(connection, Kind.SWAP_ASKED, about)

    asked = f"guest-{actors.guest.id} asked for a swap"
    assert await _words(temp_db, actors.admin) == [asked]
    assert await _words(temp_db, other_admin) == [asked]
    assert await _words(temp_db, other_guest) == []

    await temp_db.execute("UPDATE swap_requests SET state = 'declined' WHERE id = ?", (request_id,))
    await messages.tell(temp_db, actors.guest.id, Kind.SWAP_DECLINED, about)
    assert await _words(temp_db, actors.admin) == [], "answered by one admin, gone for every one"
    assert await _words(temp_db, actors.guest) == ["Your request for a swap was declined"]

    # A request that has run out, or whose guest is turned off, waits for nobody.
    late = await _request(temp_db, actors.guest)
    async with temp_db.write() as connection:
        await messages.post_to_admins(connection, Kind.SWAP_ASKED, Thing("swap_request", late))
    assert await _words(temp_db, actors.admin) == [asked]
    await temp_db.execute("UPDATE swap_requests SET expires_at = 0 WHERE id = ?", (late,))
    assert await _words(temp_db, actors.admin) == []
    await messages.tell(temp_db, actors.guest.id, Kind.SWAP_APPROVED, Thing("swap_request", late))
    assert await _words(temp_db, actors.guest) == [
        "Your request for a swap was approved",
        "Your request for a swap was declined",
    ]
    await temp_db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (actors.guest.id,))
    assert await _words(temp_db, actors.guest) == []
