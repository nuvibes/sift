# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's request for a swap, over HTTP: asked for only what they may see, re-read through what
they may see when an admin reads it and when the swap is opened, never opened with nothing left
to send, written on History with what was asked for, and readable by nobody else.

The swap it opens is a real one on loopback (`test_session`'s stand-ins): nothing is dialled.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from structlog.testing import capture_logs

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel import changes, messages, wiring
from sift.kernel.access import Concealment, Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history import history_of_asset
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.changes import About, ChangeBus, Subscription
from sift.kernel.db import Database
from sift.kernel.front_door import TOO_FAST
from sift.kernel.ids import new_id
from sift.kernel.tunnels import TunnelError
from sift.kernel.wiring import provide
from sift.slices.auth import csrf_protect, current_viewer, master_key
from sift.slices.messages.sentences import HOLDS, held_by, names_of, sentence_of
from sift.slices.sharing.service import SharingService
from sift.slices.swap import lock, requests, router_requests
from sift.slices.swap.device import ensure_device
from sift.slices.swap.handshake import LOCKED, REASON_DONE
from sift.slices.swap.models import Chosen
from sift.slices.swap.router import router
from sift.slices.swap.router_requests import REQUESTS, answers
from sift.slices.swap.session import SESSIONS, SwapSessions
from sift.slices.swap.tests.test_session import (
    _ADDRESS,
    _MASTER,
    _PORT,
    _Context,
    _Hosted,
    _Hoster,
    _join_host,
    _sessions,
    _until,
)
from sift.slices.swap.token import parse
from sift.testing.fixtures import Actors, World, create_user, hide, plain_files
from sift.testing.steps import Counted

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13"),
]


@dataclass
class _View:
    id: str
    can_host: bool | None

    @property
    def name(self) -> str:
        return self.id.title()


async def _no_default() -> str | None:
    return None


class _Tunnels:
    def __init__(self, *views: _View) -> None:
        self.views = list(views)

    async def list(self) -> list[_View]:
        return self.views


class _Refusing(_Hoster):
    async def host_on(self, tunnel_id: str, **_kwargs: Any) -> Any:
        raise TunnelError("This tunnel's provider did not give it a port.")


@dataclass
class Rig:
    client: httpx.AsyncClient
    requests: requests.SwapRequests
    sessions: SwapSessions
    sharing: SharingService
    access: Repository
    who: dict[str, Viewer]
    actors: Actors
    world: World
    database: Database

    def as_(self, viewer: Viewer) -> None:
        self.who["now"] = viewer

    async def ask(self, *ids: str) -> httpx.Response:
        return await self.client.post("/api/swap/requests", json={"asset_ids": list(ids)})

    async def listed(self, path: str = "") -> list[dict[str, Any]]:
        answer = await self.client.get(f"/api/swap/requests{path}")
        assert answer.status_code == 200, answer.text
        return list(answer.json()["items"])

    async def unshare(self, asset_id: str) -> None:
        await self.sharing.revoke(
            self.actors.admin, ObjectType.ITEM, asset_id, self.actors.guest.id, Effect.SHARE
        )
        await _settled(self.sharing)


async def _settled(sharing: SharingService) -> None:
    if sharing._folding is not None:
        await sharing._folding


@pytest.fixture
async def rig(
    temp_db: Database, access: Repository, actors: Actors, world: World, tmp_path: Path
) -> AsyncIterator[Rig]:
    sharing = SharingService(temp_db, access)
    for asset in (world.solo, world.twin):
        await sharing.share(actors.admin, ObjectType.ITEM, asset, actors.guest.id, Effect.SHARE)
    await _settled(sharing)
    sessions = _sessions(temp_db, tmp_path, hoster=_Hoster())
    service = requests.SwapRequests(temp_db, sessions, access)
    sessions.still_asked = service.still_asked
    sessions.sent_whole = service.sent_whole
    HOLDS[requests.ABOUT] = service.asked_said
    app = FastAPI()
    provide(app, REQUESTS, service)
    provide(app, SESSIONS, sessions)
    app.include_router(router, prefix="/api")
    who = {"now": actors.guest}
    app.dependency_overrides[current_viewer] = lambda: who["now"]
    app.dependency_overrides[wiring.access] = lambda: access
    app.dependency_overrides[csrf_protect] = lambda: None
    app.dependency_overrides[master_key] = lambda: _MASTER
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://sift.test") as client:
        yield Rig(client, service, sessions, sharing, access, who, actors, world, temp_db)
    for session_id in list(sessions._live):
        await sessions.end(session_id)
    del HOLDS[requests.ABOUT]


async def _more_files(rig: Rig, count: int) -> list[str]:
    """`count` more files the guest is shared, in a folder of their own."""
    folder = rig.world.mid
    await plain_files(rig.database, folder, count)
    await rig.sharing.share(
        rig.actors.admin, ObjectType.FOLDER, folder, rig.actors.guest.id, Effect.SHARE
    )
    await _settled(rig.sharing)
    rows = await rig.database.fetch_all(
        "SELECT asset_id FROM asset_locations WHERE folder_id = ? ORDER BY asset_id", (folder,)
    )
    return [str(row["asset_id"]) for row in rows]


async def _said(database: Database, viewer: Viewer) -> list[tuple[str, str, list[str]]]:
    """The viewer's messages about requests: kind, words and presses."""
    reader = messages.Reader(user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=False)
    found = await messages.shown(database, reader, limit=50)
    names = await names_of(database, found.messages)
    held = await held_by(viewer, found.messages)
    from sift.slices.messages.sentences import ACTIONS

    return [
        (
            one.kind,
            say.text_of(sentence_of(one, names.get(one.id), held.get(one.id, ()))),
            [act.label for act in ACTIONS.get(one.kind, ())],
        )
        for one in found.messages
        if one.kind.startswith("swap_")
    ]


def _named(request: dict[str, Any]) -> list[tuple[str, str | None, bool]]:
    return [(one["id"], one["name"], one["shared"]) for one in request["files"]["items"]]


async def _stored_files(database: Database, request_id: str) -> list[str]:
    rows = await database.fetch_all(
        "SELECT asset_id FROM swap_request_files WHERE request_id = ? ORDER BY asset_id",
        (request_id,),
    )
    return [str(row["asset_id"]) for row in rows]


async def test_a_guest_asks_only_for_what_they_may_see(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    hidden, missing = world.loose, new_id()

    asked = await rig.ask(world.solo, hidden, missing)

    assert asked.status_code == 200, asked.text
    mine = asked.json()
    assert (mine["state"], mine["files"]["total"], mine["token"], mine["code"]) == (
        "waiting",
        1,
        None,
        None,
    )
    assert await _stored_files(rig.database, mine["id"]) == [world.solo]
    assert await _said(rig.database, admin) == [
        (
            messages.Kind.SWAP_ASKED,
            f"{guest_name(guest)} asked for a Swap of the file solo.mp4",
            ["Approve", "Decline"],
        )
    ]
    assert await _said(rig.database, guest) == [], "nothing is told to the asker yet"

    # Only what they may not see, or what does not exist, is the same answer.
    rig.as_(guest)
    only_hidden = await rig.ask(hidden)
    only_missing = await rig.ask(missing)
    assert (only_hidden.status_code, only_hidden.json()) == (
        only_missing.status_code,
        only_missing.json(),
    )
    assert only_hidden.json()["detail"] == requests.NOTHING_TO_ASK


def guest_name(viewer: Viewer) -> str:
    return f"guest-{viewer.id}"


async def _steps(path: Path, statement: str, params: dict[str, object]) -> int:
    counted = Counted(path)
    try:
        await counted.fetch_all(statement, params)
    finally:
        counted.connection.close()
    return counted.steps


async def test_a_hidden_file_costs_what_a_missing_one_does(rig: Rig) -> None:
    world, guest = rig.world, rig.actors.guest
    path = Path(rig.database.path)

    async def cost(*ids: str) -> int:
        return await _steps(
            path, requests._SEEN, {"ids": json.dumps(sorted(ids)), "guest": guest.id}
        )

    hidden, missing = await cost(world.loose), await cost(new_id())
    assert hidden == missing, (hidden, missing)
    assert await cost(world.loose, world.solo) == await cost(new_id(), world.solo)


async def test_approve_opens_a_swap_of_exactly_what_the_guest_may_still_see(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo, world.twin)).json()
    await rig.unshare(world.twin)

    rig.as_(admin)
    (listed,) = await rig.listed()
    assert (listed["no_longer_shared"], listed["guest_name"]) == (1, guest_name(guest))
    assert _named(listed) == [(world.solo, "solo.mp4", True), (world.twin, "twin.mp4", False)]
    rig.as_(guest)
    (mine,) = await rig.listed("/mine")
    assert _named(mine) == [(world.solo, "solo.mp4", True)]
    assert mine["files"]["total"] == 1, "the guest's count leaves out what they may not see now"

    rig.as_(admin)
    approved = await rig.client.post(
        f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    assert approved.status_code == 200, approved.text
    session_id = approved.json()["session_id"]
    row = await rig.sessions.row(session_id)
    assert row is not None and row.chosen == [{"kind": "asset", "id": world.solo}]
    assert approved.json()["state"] == "open"

    again = await rig.client.post(
        f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    assert (again.status_code, again.json()["detail"]) == (409, requests.NOT_WAITING)
    assert await _said(rig.database, admin) == [], "an answered request leaves every admin's list"

    rig.as_(guest)
    (mine,) = await rig.listed("/mine")
    facts = rig.sessions.facts(session_id)
    assert facts is not None and facts.token
    assert (mine["state"], mine["token"]) == ("open", facts.token)
    assert await _said(rig.database, guest) == [
        (messages.Kind.SWAP_APPROVED, "Your request for a Swap was approved", [])
    ]

    # Unshared after Approve and before the guest's Sift joined: it does not go.
    picks = [Chosen(kind="asset", id=world.solo)]
    assert await rig.sessions.still_asked(session_id, picks) == (picks, {world.solo})
    assert await rig.sessions.still_asked("another-swap", picks) == (picks, None)
    await rig.unshare(world.solo)
    assert await rig.sessions.still_asked(session_id, picks) == (picks, set())

    await rig.sessions.end(session_id)
    (mine,) = await rig.listed("/mine")
    assert (mine["state"], mine["token"]) == ("ended", None), "the token goes with the swap"


async def test_approve_with_nothing_left_is_refused_and_the_request_waits(rig: Rig) -> None:
    """Nobody declined it, so nothing says so: it waits, and both cards say nothing is shared."""
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.twin)).json()
    await rig.unshare(world.twin)

    rig.as_(admin)
    refused = await rig.client.post(
        f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    name = guest_name(guest)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        f"{name} can't see anything in this request anymore. Decline it, or share the items"
        f" with {name} again first.",
    )
    assert rig.sessions._live == {}, "no swap is opened"
    (row,) = await rig.listed()
    assert (row["state"], row["session_id"], row["no_longer_shared"]) == ("waiting", None, 1)

    rig.as_(guest)
    (mine,) = await rig.listed("/mine")
    assert (mine["state"], mine["files"]) == ("waiting", {"items": [], "total": 0})
    assert await _said(rig.database, guest) == [], "the guest is told of no decline"

    # Shared again, the same request approves.
    await rig.sharing.share(admin, ObjectType.ITEM, world.twin, guest.id, Effect.SHARE)
    await _settled(rig.sharing)
    rig.as_(admin)
    approved = await rig.client.post(
        f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    assert (approved.status_code, approved.json()["state"]) == (200, "open")


async def test_a_request_an_older_sift_emptied_says_so_to_its_guest(rig: Rig) -> None:
    asked = (await rig.ask(rig.world.solo)).json()
    await rig.database.execute(
        "UPDATE swap_requests SET state = 'emptied', answered_at = asked_at WHERE id = ?",
        (asked["id"],),
    )
    (mine,) = await rig.listed("/mine")
    assert mine["state"] == "emptied", "never read as declined: nobody declined it"


async def test_another_guest_reaches_nothing_of_a_request(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()
    rig.as_(admin)
    await rig.client.post(
        f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    other = await create_user(rig.database, Role.GUEST)

    rig.as_(other)
    assert await rig.listed("/mine") == []
    files = await rig.client.get(f"/api/swap/requests/{asked['id']}/files")
    none = await rig.client.get(f"/api/swap/requests/{new_id()}/files")
    assert (files.status_code, files.json()) == (none.status_code, none.json())
    assert files.status_code == 404
    theirs = await rig.client.post(f"/api/swap/requests/{asked['id']}/withdraw")
    nobodys = await rig.client.post(f"/api/swap/requests/{new_id()}/withdraw")
    assert (theirs.status_code, theirs.json()) == (nobodys.status_code, nobodys.json())
    assert theirs.json()["detail"] == requests.NO_REQUEST
    assert await _said(rig.database, other) == []

    # A guest cannot answer one, their own or anybody's.
    for viewer in (other, guest):
        rig.as_(viewer)
        assert (await rig.client.get("/api/swap/requests")).status_code == 403
        for act in ("approve", "decline"):
            pressed = await rig.client.post(
                f"/api/swap/requests/{asked['id']}/{act}", json={"tunnel_id": "tunnel-host"}
            )
            assert pressed.status_code == 403, (act, pressed.text)


async def test_the_token_is_said_to_the_asker_alone(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    with capture_logs() as written:
        asked = (await rig.ask(world.solo)).json()
        rig.as_(admin)
        listed = await rig.client.post(
            f"/api/swap/requests/{asked['id']}/approve", json={"tunnel_id": "tunnel-host"}
        )
        every = await rig.client.get("/api/swap/requests")
        rig.as_(guest)
        mine = await rig.client.get("/api/swap/requests/mine")
    facts = rig.sessions.facts(listed.json()["session_id"])
    assert facts is not None and facts.token
    token = facts.token
    assert token in mine.text
    assert token not in listed.text and token not in every.text
    assert all(token not in json.dumps(line, default=str) for line in written)
    tables = await rig.database.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE '%VIRTUAL%'"
    )
    for table in (str(row["name"]) for row in tables):
        # Every table by its name as the database lists it: nothing here comes from a request.
        whole = f'SELECT * FROM "{table}"'  # noqa: S608
        rows = await rig.database.fetch_all(whole)  # nosemgrep: sift-no-string-built-sql
        assert all(token not in json.dumps(dict(row), default=str) for row in rows), table


async def test_a_guest_asks_as_often_as_they_like_and_withdraws(rig: Rig) -> None:
    world, admin = rig.world, rig.actors.admin
    sent = requests.LISTED + 1
    ids = [(await rig.ask(one)).json()["id"] for one in await _more_files(rig, sent)]
    assert len(set(ids)) == sent
    first = (await rig.client.get("/api/swap/requests/mine")).json()
    rest = (await rig.client.get(f"/api/swap/requests/mine?offset={requests.LISTED}")).json()
    assert (len(first["items"]), first["total"], rest["total"]) == (requests.LISTED, sent, sent)
    assert {one["id"] for one in first["items"] + rest["items"]} == set(ids)

    assert (await rig.client.post(f"/api/swap/requests/{ids[0]}/withdraw")).status_code == 204
    again = await rig.client.post(f"/api/swap/requests/{ids[0]}/withdraw")
    assert (again.status_code, again.json()["detail"]) == (409, requests.NOT_WAITING)

    rig.as_(admin)
    every = (await rig.client.get(f"/api/swap/requests?offset={requests.LISTED}")).json()
    assert every["total"] == sent
    assert [one["id"] for one in every["items"]] == [ids[0]], "waiting first, a page at a time"
    own = await rig.client.post("/api/swap/requests", json={"asset_ids": [world.solo]})
    assert (own.status_code, own.json()["detail"]) == (409, requests.ADMINS_START)
    assert requests.ADMINS_START == (
        "Admins don't need to ask. Use Start a Swap on the Swaps page."
    )


def test_a_file_with_no_name_is_said_as_the_one_chosen() -> None:
    assert requests.already_waiting([("asset", "a")], None) == (
        "You already asked for the file you chose. The request is waiting for an admin."
    )


async def test_a_burst_of_requests_waits(rig: Rig) -> None:
    assert (await rig.ask(rig.world.solo)).status_code == 200
    for _ in range(router_requests.REQUESTS_BURST - 1):
        # The same file again is refused in words, and counts toward the pace all the same.
        again = await rig.ask(rig.world.solo)
        assert (again.status_code, again.json()["detail"]) == (
            409,
            requests.already_waiting([("asset", rig.world.solo)], "solo.mp4"),
        )
    refused = await rig.ask(rig.world.solo)
    assert (refused.status_code, refused.json()["detail"]) == (429, TOO_FAST)
    assert int(refused.headers["retry-after"]) >= 1


async def test_a_request_names_only_what_its_reader_may_see(rig: Rig) -> None:
    """Neither reader is told of a file that is hidden from them or deleted, by name or by count."""
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo, world.twin)).json()
    assert _named(asked) == [(world.solo, "solo.mp4", True), (world.twin, "twin.mp4", True)]

    await hide(rig.database, "asset", world.twin, admin.id)
    for concealment in Concealment:
        rig.as_(replace(admin, show_hidden=False, concealment=concealment))
        answer = await rig.client.get("/api/swap/requests")
        (listed,) = answer.json()["items"]
        assert _named(listed) == [(world.solo, "solo.mp4", True)]
        assert (listed["files"]["total"], listed["no_longer_shared"]) == (1, 0)
        assert world.twin not in answer.text and "twin" not in answer.text
    rig.as_(replace(admin, show_hidden=True))
    (listed,) = await rig.listed()
    assert listed["files"]["total"] == 2

    # What a guest put in their own Hidden is not sent, and their card does not list it.
    await hide(rig.database, "asset", world.twin, guest.id)
    rig.as_(replace(guest, show_hidden=True))
    (mine,) = await rig.listed("/mine")
    assert _named(mine) == [(world.solo, "solo.mp4", True)]
    await hide(rig.database, "asset", world.twin, guest.id, hidden=False)

    rig.as_(guest)
    await rig.unshare(world.solo)
    answer = await rig.client.get("/api/swap/requests/mine")
    assert world.solo not in answer.text and "solo" not in answer.text
    await rig.database.execute("DELETE FROM assets WHERE id = ?", (world.twin,))
    (mine,) = await rig.listed("/mine")
    assert mine["files"] == {"items": [], "total": 0}


async def test_a_long_request_is_read_a_page_of_files_at_a_time(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    world, admin = rig.world, rig.actors.admin
    monkeypatch.setattr(requests, "FILES_A_PAGE", 1)
    asked = (await rig.ask(world.solo, world.twin)).json()
    assert (len(asked["files"]["items"]), asked["files"]["total"]) == (1, 2)
    await rig.unshare(world.twin)
    path = f"/api/swap/requests/{asked['id']}/files?offset=1"
    assert (await rig.client.get(path)).json() == {"items": [], "total": 1}
    rig.as_(admin)
    more = (await rig.client.get(path)).json()
    assert (more["total"], [one["name"] for one in more["items"]]) == (2, ["twin.mp4"])


async def test_an_open_swap_keeps_its_request_however_many_follow(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The swap reads its request to leave out what the guest may no longer see."""
    monkeypatch.setattr(requests, "KEPT", 0)
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    rig.as_(admin)
    opened = await rig.client.post(
        f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
    )
    rig.as_(guest)
    declined = (await rig.ask(world.twin)).json()["id"]
    await rig.client.post(f"/api/swap/requests/{declined}/withdraw")
    late = (await rig.ask(world.twin)).json()["id"]
    await rig.database.execute("UPDATE swap_requests SET expires_at = 0 WHERE id = ?", (late,))

    last = (await rig.ask(world.twin)).json()["id"]
    assert {one["id"] for one in await rig.listed("/mine")} == {asked, last}
    await rig.unshare(world.solo)
    picks = [Chosen(kind="asset", id=world.solo)]
    assert await rig.sessions.still_asked(opened.json()["session_id"], picks) == (picks, set())

    await rig.sessions.end(opened.json()["session_id"])
    await rig.client.post(f"/api/swap/requests/{last}/withdraw")
    assert (await rig.ask(world.twin)).status_code == 200
    assert asked not in {one["id"] for one in await rig.listed("/mine")}


async def test_an_expired_or_turned_off_guests_request_waits_no_more(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    late = (await rig.ask(world.solo)).json()["id"]
    off = (await rig.ask(world.twin)).json()["id"]
    await rig.database.execute(
        "UPDATE swap_requests SET expires_at = asked_at - 1 WHERE id = ?", (late,)
    )
    assert len(await _said(rig.database, admin)) == 1
    rig.as_(admin)
    listed = {one["id"]: one for one in await rig.listed()}
    assert (listed[late]["state"], listed[off]["state"]) == ("expired", "waiting")

    await rig.database.execute("UPDATE users SET disabled = 1 WHERE id = ?", (guest.id,))
    listed = {one["id"]: one for one in await rig.listed()}
    assert listed[off]["state"] == "withdrawn"
    assert _named(listed[off]) == [(world.twin, "twin.mp4", False)], "one turned off sees nothing"
    for one in (late, off):
        pressed = await rig.client.post(
            f"/api/swap/requests/{one}/approve", json={"tunnel_id": "tunnel-host"}
        )
        assert (pressed.status_code, pressed.json()["detail"]) == (409, requests.NOT_WAITING)
    assert await _said(rig.database, admin) == []


@pytest.mark.parametrize(
    ("default", "opens"),
    [
        ("slow", "slow"),
        ("untried", "untried"),
        ("gone", "hosts"),
        (None, "hosts"),
        ("cannot", None),
    ],
)
async def test_approve_from_the_message_opens_on_the_default_tunnel_or_says_why_not(
    rig: Rig, default: str | None, opens: str | None
) -> None:
    """The default for swaps where it can host or has not been tried; with none chosen, or one
    since deleted, the tunnel Start offers first; a default that cannot host is refused by name
    and no other tunnel is taken in its place."""
    asked = (await rig.ask(rig.world.solo)).json()["id"]
    tunnels = _Tunnels(
        _View("cannot", False), _View("untried", None), _View("hosts", True), _View("slow", True)
    )

    async def chosen() -> str | None:
        return default

    approve, _ = answers(
        lambda: rig.requests, lambda: cast(Any, tunnels), lambda _user: _MASTER, chosen
    )
    if opens is None:
        with pytest.raises(HTTPException) as refused:
            await approve(rig.actors.admin, asked)
        assert refused.value.status_code == 409
        assert refused.value.detail == router_requests.default_cannot_host("Cannot")
        assert rig.sessions._live == {}, "no swap is opened on another tunnel"
        return
    await approve(rig.actors.admin, asked)
    ((opened,), _) = await rig.requests.every(rig.access, rig.actors.admin, only=asked)
    row = await rig.sessions.row(opened.request.session_id or "")
    assert row is not None and row.tunnel_id == opens


async def test_approve_from_the_message_and_its_refusals(rig: Rig, tmp_path: Path) -> None:
    world, admin = rig.world, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    tunnels = _Tunnels()
    approve, decline = answers(
        lambda: rig.requests, lambda: cast(Any, tunnels), lambda _user: _MASTER, _no_default
    )

    with pytest.raises(
        Exception,
        match=(
            r"You need a tunnel for a Swap, so the other person can't see your IP "
            r"address. Import one in Settings > Sites and Tunnels."
        ),
    ) as none:
        await approve(admin, asked)
    assert getattr(none.value, "status_code", None) == 409

    tunnels.views = [_View("untried", None), _View("hosts", True)]
    refusing = requests.SwapRequests(
        rig.database,
        _sessions(rig.database, tmp_path / "refusing", hoster=_Refusing()),
        rig.access,
    )
    _approve, _ = answers(
        lambda: refusing, lambda: cast(Any, tunnels), lambda _user: _MASTER, _no_default
    )
    with pytest.raises(Exception, match="did not give it a port"):
        await _approve(admin, asked)
    ((left,), _) = await rig.requests.every(rig.access, admin, only=asked)
    assert left.request.state == "waiting", "still waiting"

    await approve(admin, asked)
    ((opened,), _) = await rig.requests.every(rig.access, admin, only=asked)
    row = await rig.sessions.row(opened.request.session_id or "")
    assert row is not None and row.tunnel_id == "hosts", "the tunnel Start offers first"

    other = (await rig.ask(world.twin)).json()["id"]
    await decline(admin, other)
    with pytest.raises(Exception, match=r"This request already has an answer\."):
        await decline(admin, other)
    assert await requests.seen_by_guest(rig.database, rig.actors.guest.id, []) == set()
    assert await rig.requests.mine(rig.access, admin) == ([], 0)


async def _press(rig: Rig, request_id: str, act: str) -> httpx.Response:
    return await rig.client.post(f"/api/swap/requests/{request_id}/{act}")


async def _acts(rig: Rig) -> list[tuple[str, str | None, set[str]]]:
    """The requests' acts on the History feed, newest first: the verb, the guest, the files."""
    found: list[tuple[str, str | None, set[str]]] = []
    for verb in ("swap_put_back", "swap_declined"):
        lines, _total = await presses_recent(rig.database, rig.actors.admin, verb=verb)
        for one in lines:
            guest = one.event.object
            named = {thing.id for thing in one.event.subjects}
            found.append((verb, None if guest is None else guest.name, named))
    return found


async def test_a_decline_is_recorded_and_undo_puts_the_request_back_as_it_was(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo, world.twin)).json()
    rig.as_(admin)
    assert (await _press(rig, asked["id"], "decline")).status_code == 204
    (row,) = await rig.listed()
    assert (row["state"], row["declined_by"], row["declined_by_you"]) == (
        "declined",
        f"admin-{admin.id}",
        True,
    )
    both = {world.solo, world.twin}
    assert await _acts(rig) == [("swap_declined", guest_name(guest), both)]
    rig.as_(await create_user(rig.database, Role.ADMIN))
    (row,) = await rig.listed()
    assert row["declined_by_you"] is False and row["declined_by"] == f"admin-{admin.id}"

    # The guest is told of the decline by no name, and cannot take it back.
    rig.as_(guest)
    assert (await _press(rig, asked["id"], "decline/undo")).status_code == 403
    mine = await rig.client.get("/api/swap/requests/mine")
    assert mine.json()["items"][0]["state"] == "declined" and "admin-" not in mine.text

    rig.as_(admin)
    assert (await _press(rig, asked["id"], "decline/undo")).status_code == 204
    (row,) = await rig.listed()
    assert (row["state"], row["expires_at"], row["declined_by"]) == (
        "waiting",
        asked["expires_at"],
        None,
    )
    assert {one["id"] for one in row["files"]["items"]} == both
    assert await _acts(rig) == [
        ("swap_put_back", guest_name(guest), both),
        ("swap_declined", guest_name(guest), both),
    ]
    assert await _said(rig.database, guest) == [], "nothing says it was declined any more"
    assert [kind for kind, _words, _acts in await _said(rig.database, admin)] == [
        messages.Kind.SWAP_ASKED
    ]
    again = await _press(rig, asked["id"], "decline/undo")
    assert (again.status_code, again.json()["detail"]) == (409, requests.NOT_DECLINED)
    assert (await _press(rig, new_id(), "decline/undo")).status_code == 404


async def test_a_file_says_who_declined_it_to_an_admin_alone(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    rig.as_(admin)
    await _press(rig, asked, "decline")

    async def said_to(viewer: Viewer) -> list[str]:
        history = await history_of_asset(rig.database, rig.access, viewer, world.solo)
        return [say.text_of(one.pieces) for one in history if one.kind == "swap_declined"]

    assert await said_to(admin) == [
        f"You declined a swap of solo.mp4 that guest {guest_name(guest)} asked for"
    ]
    assert await said_to(guest) == []


async def test_undo_of_a_decline_is_refused_when_the_request_cannot_wait_again(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    now = 1_000_000
    service = requests.SwapRequests(rig.database, rig.sessions, rig.access, clock=lambda: now)
    older, _ = await service.ask(guest, [world.solo])
    apart, _ = await service.ask(guest, [world.twin])
    now += 5
    await service.decline(admin, older)
    await service.decline(admin, apart)
    now += 5
    await service.ask(guest, [world.solo])

    with pytest.raises(
        requests.RequestRefused, match=r"has already asked again, so you can't undo this."
    ):
        await service.put_back(admin, older)
    ((left,), _) = await service.every(rig.access, admin, only=older)
    assert left.request.state == "declined"
    assert not [one for one in await _acts(rig) if one[0] == "swap_put_back"]

    # A newer request for other files is no answer to this one.
    await rig.database.execute("UPDATE users SET disabled = 1 WHERE id = ?", (guest.id,))
    with pytest.raises(
        requests.RequestRefused, match=r"can't sign in right now, so you can't undo this\."
    ):
        await service.put_back(admin, apart)
    await rig.database.execute("UPDATE users SET disabled = 0 WHERE id = ?", (guest.id,))
    now += requests.WAITS_SECONDS
    with pytest.raises(
        requests.RequestRefused, match=r"It's been more than 14 days, so you can't undo this\."
    ):
        await service.put_back(admin, apart)
    now -= requests.WAITS_SECONDS
    await service.put_back(admin, apart)
    ((back,), _) = await service.every(rig.access, admin, only=apart)
    assert (back.request.state, back.request.answered_at) == ("waiting", None)


async def test_a_decline_with_no_file_left_names_its_guest(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    await rig.database.execute("DELETE FROM assets WHERE id = ?", (world.solo,))
    rig.as_(admin)
    assert (await _press(rig, asked, "decline")).status_code == 204
    assert (await rig.listed())[0]["declined_by"] is None, "said of no admin rather than guessed"
    assert await _acts(rig) == [("swap_declined", None, {guest.id})]


def _heard(window: Subscription) -> tuple[About, ...]:
    return window.take(as_admin=False).about


async def test_the_asker_alone_is_told_when_their_token_code_or_end_comes(
    rig: Rig, tmp_path: Path
) -> None:
    """Each bell comes once what it is about can be read, and at nothing else the swap does."""
    guest, admin = rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(rig.world.solo)).json()["id"]
    rig.as_(admin)
    opened = await rig.client.post(
        f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
    )
    session_id = opened.json()["session_id"]
    rig.as_(guest)

    async def mine() -> tuple[str, str | None, str | None]:
        (one,) = await rig.listed("/mine")
        return one["state"], one["token"], one["code"]

    hoster = cast(_Hoster, rig.sessions.hoster)
    bus = ChangeBus()
    changes.listens(bus)
    asker, other = bus.subscribe(guest.id), bus.subscribe(new_id())
    try:
        _state, first, _code = await mine()
        await hoster.on_moved(_Hosted(_ADDRESS, _PORT + 1))
        assert _heard(asker) == (About.MESSAGES,)
        state, token, _code = await mine()
        assert state == "open" and token is not None and token != first

        context = _Context(session_id, tmp_path / "ws")
        running = asyncio.create_task(rig.sessions.run(context))  # type: ignore[arg-type]
        assert hoster.target is not None
        secret = parse(token, rig.sessions.now()).secret
        conn, joined = await _join_host(hoster.target, secret)
        await _until(lambda: About.MESSAGES in _heard(asker))
        assert await mine() == ("moving", None, joined.code)

        # A step or a count of the swap changes nothing the asker's request says.
        await rig.sessions.store.move(session_id, "transferring")
        await rig.sessions.store.add_sent(session_id, files=1)
        assert _heard(asker) == ()

        live = rig.sessions.live(session_id)
        assert live is not None
        # Cut off, then hosted again on another port: the guest needs the new token to join again.
        await live.cut("silent")
        assert (await mine())[1:] == (None, joined.code), "the old port reaches nothing"
        _heard(asker)
        await hoster.on_moved(_Hosted(_ADDRESS, _PORT + 2))
        assert _heard(asker) == (About.MESSAGES,)
        state, again, code = await mine()
        assert (state, code) == ("moving", None) and again is not None
        assert parse(again, rig.sessions.now()).port == _PORT + 2

        await live.end(REASON_DONE)
        assert _heard(asker) == (About.MESSAGES,)
        assert await mine() == ("done", None, None)
        assert _heard(other) == (), "another guest hears nothing of it"
        await running
        conn.close()
    finally:
        changes.listens(None)


async def test_as_its_swap_ends_a_request_hands_out_neither_token_nor_code(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read once the end is written and before the running swap is let go."""
    asked = (await rig.ask(rig.world.solo)).json()["id"]
    rig.as_(rig.actors.admin)
    opened = (
        await rig.client.post(
            f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
        )
    ).json()["session_id"]
    rig.as_(rig.actors.guest)
    end = rig.sessions.store.end
    read: list[dict[str, Any]] = []

    async def read_as_it_ends(session_id: str, **how: Any) -> bool:
        ended = await end(session_id, **how)
        facts = rig.sessions.facts(session_id)
        assert facts is not None and facts.token, "the swap still holds its token"
        read.extend(await rig.listed("/mine"))
        return ended

    monkeypatch.setattr(rig.sessions.store, "end", read_as_it_ends)
    await rig.sessions.end(opened)

    (mine,) = read
    assert (mine["state"], mine["token"], mine["code"], mine["token_expires"]) == (
        "ended",
        None,
        None,
        None,
    )


async def test_an_admins_answer_to_a_request_that_is_not_there_is_refused(rig: Rig) -> None:
    rig.as_(rig.actors.admin)
    missing = new_id()
    approved = await rig.client.post(
        f"/api/swap/requests/{missing}/approve", json={"tunnel_id": "tunnel-host"}
    )
    declined = await _press(rig, missing, "decline")
    sent = await rig.client.get(f"/api/swap/requests/{missing}/sent")
    for answer in (approved, declined, sent):
        assert (answer.status_code, answer.json()["detail"]) == (404, requests.NO_REQUEST)
    assert rig.sessions._live == {}, "no swap is opened"
    assert await _acts(rig) == [], "and History says no decline"


async def test_approve_with_the_keys_locked_says_so_and_the_request_waits(rig: Rig) -> None:
    admin = rig.actors.admin
    asked = (await rig.ask(rig.world.solo)).json()["id"]
    # A device made earlier: its id needs no key, so only the refusal stops the swap.
    await ensure_device(rig.sessions.store, rig.sessions.secrets, _MASTER)
    app = cast(Any, rig.client._transport).app
    app.dependency_overrides[master_key] = lambda: None
    rig.as_(admin)

    refused = await rig.client.post(
        f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
    )

    assert (refused.status_code, refused.json()["detail"]) == (409, LOCKED)
    tunnels = _Tunnels(_View("hosts", True))
    approve, _ = answers(
        lambda: rig.requests, lambda: cast(Any, tunnels), lambda _user: None, _no_default
    )
    with pytest.raises(HTTPException) as pressed:
        await approve(admin, asked)
    assert (pressed.value.status_code, pressed.value.detail) == (409, LOCKED)
    assert rig.sessions._live == {}, "no swap is opened"
    (row,) = await rig.listed()
    assert (row["state"], row["session_id"]) == ("waiting", None)


async def test_a_guest_turned_off_while_an_admin_approves_is_sent_nothing(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Turned off after what they may see was read, and before the swap's files are."""
    guest, admin = rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(rig.world.solo)).json()["id"]
    load = rig.access.load_viewer

    async def turned_off_first(user_id: str, **how: Any) -> Viewer | None:
        await rig.database.execute("UPDATE users SET disabled = 1 WHERE id = ?", (user_id,))
        return await load(user_id, **how)

    monkeypatch.setattr(rig.access, "load_viewer", turned_off_first)
    rig.as_(admin)
    refused = await rig.client.post(
        f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
    )

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        requests.nothing_left(guest_name(guest)),
    )
    assert rig.sessions._live == {}, "no swap is opened"
    (row,) = await rig.listed()
    assert (row["state"], row["session_id"]) == ("withdrawn", None)


async def test_with_no_swap_under_way_none_is_listed(rig: Rig) -> None:
    rig.as_(rig.actors.admin)
    answer = await rig.client.get("/api/swap/running")
    assert (answer.status_code, answer.json()) == (200, {"items": [], "total": 0})


async def test_every_swap_under_way_is_listed_to_an_admin_alone(rig: Rig) -> None:
    """Live is a session's own states: a swap that ended is not listed, whatever its reason."""
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    store = rig.sessions.store
    asked = (await rig.ask(world.solo)).json()["id"]
    rig.as_(admin)
    opened = await rig.client.post(
        f"/api/swap/requests/{asked}/approve", json={"tunnel_id": "tunnel-host"}
    )
    from_request = opened.json()["session_id"]
    device = "ABCD-EFGH"
    await store.create(
        "01HRUNNINGJOINED0000000000",
        role="guest",
        started_at=20,
        started_by=admin.id,
        peer_device=device,
        token_expires=99,
    )
    await store.remember_partner(device, "01HRUNNINGJOINED0000000000", 21)
    await store.name_partner(device, "Attic")
    await store.move("01HRUNNINGJOINED0000000000", "transferring")
    await store.cut_off("01HRUNNINGJOINED0000000000", 22)
    for at, state in enumerate(("done", "ended", "failed")):
        over = f"01HRUNNINGOVER00000000000{at}"
        await store.create(over, role="host", started_at=30 + at, started_by=admin.id)
        await store.end(over, state=state, reason="lost", now=40)

    answer = await rig.client.get("/api/swap/running")
    assert answer.status_code == 200, answer.text
    listed = answer.json()
    assert listed["total"] == 2
    newest, joined = listed["items"]
    assert (newest["session_id"], newest["state"], newest["role"], newest["guest_name"]) == (
        from_request,
        "waiting",
        "host",
        guest_name(guest),
    )
    assert (joined["state"], joined["device"], joined["device_name"], joined["rejoin_until"]) == (
        "cut_off",
        device,
        "Attic",
        # Joined: a day from the cut at 22, not the token's end.
        22 + 24 * 60 * 60,
    )
    assert joined["guest_name"] is None
    facts = rig.sessions.facts(from_request)
    assert facts is not None and facts.token and facts.token not in answer.text

    page = (await rig.client.get("/api/swap/running?limit=1&offset=1")).json()
    assert (page["total"], [one["session_id"] for one in page["items"]]) == (
        2,
        [joined["session_id"]],
    )
    assert (await rig.client.get("/api/swap/running?limit=1000")).status_code == 422
    rig.as_(guest)
    assert (await rig.client.get("/api/swap/running")).status_code == 403

    await rig.sessions.end(from_request)
    rig.as_(admin)
    assert (await rig.client.get("/api/swap/running")).json()["total"] == 1


async def _feed_said(rig: Rig, verb: str, by: str | None = None) -> list[str]:
    """The lines App History says for one act, newest first, as the admin reads them: one act as
    it is, several folded into their press."""
    by = by or guest_name(rig.actors.guest)
    lines, _total = await presses_recent(rig.database, rig.actors.admin, verb=verb)

    def piece(thing: Any) -> say.Piece:
        return say.thing(thing.kind, thing.id, thing.name or "")

    said = []
    for one in lines:
        event = one.event
        guest = event.object
        if one.folded == 1:
            line = say.feed_line(
                verb,
                by=by,
                subjects=[(thing.kind, piece(thing)) for thing in event.subjects],
                object_kind=None if guest is None else guest.kind,
                object_piece=None if guest is None else piece(guest),
                count=event.count,
            )
        else:
            line = say.feed_folded(
                verb,
                by=by,
                acts=one.folded,
                object_kind=None if guest is None else guest.kind,
                objects=[piece(thing) for thing in one.objects],
                objects_total=one.objects_total,
                subjects=[
                    (thing.kind, piece(thing)) for thing in (*one.subjects, *one.first_files)
                ],
                subject_counts=one.subject_counts,
            )
        said.append(say.text_of(line.pieces))
    return said


async def test_asking_and_withdrawing_are_on_history_for_the_guest_and_an_admin(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    name = guest_name(guest)
    assert await _feed_said(rig, "swap_asked") == [f"{name} asked for a Swap of the file solo.mp4"]
    assert await _feed_said(rig, "swap_withdrawn") == []

    assert (await _press(rig, asked, "withdraw")).status_code == 204
    assert await _feed_said(rig, "swap_withdrawn") == [
        f"{name} withdrew a request for a Swap of the file solo.mp4"
    ]

    async def said_to(viewer: Viewer) -> list[str]:
        history = await history_of_asset(rig.database, rig.access, viewer, world.solo)
        return [
            say.text_of(one.pieces)
            for one in history
            if one.kind in ("swap_asked", "swap_withdrawn")
        ]

    assert await said_to(guest) == [
        "You asked for a Swap of solo.mp4",
        "You withdrew a request for a Swap of solo.mp4",
    ]
    assert await said_to(admin) == [
        f"{name} asked for a Swap of solo.mp4",
        f"{name} withdrew a request for a Swap of solo.mp4",
    ]
    # Another guest who may see the file is told of neither.
    other = await create_user(rig.database, Role.GUEST)
    await rig.sharing.share(admin, ObjectType.ITEM, world.solo, other.id, Effect.SHARE)
    await _settled(rig.sharing)
    assert await said_to(other) == []
