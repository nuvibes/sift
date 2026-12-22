# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's request for a swap, over HTTP: asked for only what they may see, re-read through what
they may see when an admin reads it and when the swap is opened, answered to them in words that
never tell a declined request from one with nothing left, and readable by nobody else.

The swap it opens is a real one on loopback (`test_session`'s stand-ins): nothing is dialled.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI
from structlog.testing import capture_logs

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel import messages, wiring
from sift.kernel.access import Concealment, Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history import history_of_asset
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.db import Database
from sift.kernel.front_door import TOO_FAST
from sift.kernel.ids import new_id
from sift.kernel.tunnels import TunnelError
from sift.kernel.wiring import provide
from sift.slices.auth import csrf_protect, current_viewer, master_key
from sift.slices.messages.sentences import names_of, sentence_of
from sift.slices.sharing.service import SharingService
from sift.slices.swap import lock, requests, router_requests
from sift.slices.swap.models import Chosen
from sift.slices.swap.router import router
from sift.slices.swap.router_requests import REQUESTS, answers
from sift.slices.swap.session import SESSIONS, SwapSessions
from sift.slices.swap.tests.test_session import _MASTER, _Hoster, _sessions
from sift.testing.fixtures import Actors, World, create_user, hide
from sift.testing.steps import Counted

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not lock.PSK_AVAILABLE, reason="TLS with a key needs CPython 3.13"),
]


@dataclass
class _View:
    id: str
    can_host: bool | None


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
    service = requests.SwapRequests(temp_db, sessions)
    sessions.still_asked = service.still_asked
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


async def _said(database: Database, viewer: Viewer) -> list[tuple[str, str, list[str]]]:
    """The viewer's messages about requests: kind, words and presses."""
    reader = messages.Reader(user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=False)
    found = await messages.shown(database, reader, limit=50)
    names = await names_of(database, found.messages)
    from sift.slices.messages.sentences import ACTIONS

    return [
        (
            one.kind,
            "".join(piece.text for piece in sentence_of(one, names.get(one.id))),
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
        (messages.Kind.SWAP_ASKED, f"{guest_name(guest)} asked for a swap", ["Approve", "Decline"])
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
        (messages.Kind.SWAP_APPROVED, "Your request for a swap was approved", [])
    ]

    # Unshared after Approve and before the guest's Sift joined: it does not go.
    picks = [Chosen(kind="asset", id=world.solo)]
    assert list(await rig.sessions.still_asked(session_id, picks)) == picks
    assert list(await rig.sessions.still_asked("another-swap", picks)) == picks
    await rig.unshare(world.solo)
    assert list(await rig.sessions.still_asked(session_id, picks)) == []

    await rig.sessions.end(session_id)
    (mine,) = await rig.listed("/mine")
    assert (mine["state"], mine["token"]) == ("ended", None), "the token goes with the swap"


async def test_nothing_left_reads_to_the_guest_exactly_as_declined(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    declined = (await rig.ask(world.twin)).json()
    emptied = (await rig.ask(world.twin)).json()
    await rig.unshare(world.twin)

    rig.as_(admin)
    said_no = await rig.client.post(f"/api/swap/requests/{declined['id']}/decline")
    approved = await rig.client.post(
        f"/api/swap/requests/{emptied['id']}/approve", json={"tunnel_id": "tunnel-host"}
    )
    assert said_no.status_code == 204
    assert (approved.status_code, approved.json()["state"]) == (200, "emptied")
    assert approved.json()["session_id"] is None, "no swap is opened"
    assert rig.sessions._live == {}

    rig.as_(guest)
    first, second = await rig.listed("/mine")

    def without_which_and_when(one: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in one.items() if k not in ("id", "asked_at", "expires_at")}

    assert (
        without_which_and_when(first)
        == without_which_and_when(second)
        == {
            "state": "declined",
            "files": {"items": [], "total": 0},
            "token": None,
            "token_expires": None,
            "code": None,
        }
    )
    told = await _said(rig.database, guest)
    assert told == [(messages.Kind.SWAP_DECLINED, "Your request for a swap was declined", [])] * 2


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
    ids = [(await rig.ask(world.solo)).json()["id"] for _ in range(sent)]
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


async def test_a_burst_of_requests_waits(rig: Rig) -> None:
    for _ in range(router_requests.REQUESTS_BURST):
        assert (await rig.ask(rig.world.solo)).status_code == 200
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
    assert list(await rig.sessions.still_asked(opened.json()["session_id"], picks)) == []

    await rig.sessions.end(opened.json()["session_id"])
    await rig.ask(world.twin)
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


async def test_approve_from_the_message_and_its_refusals(rig: Rig, tmp_path: Path) -> None:
    world, admin = rig.world, rig.actors.admin
    asked = (await rig.ask(world.solo)).json()["id"]
    tunnels = _Tunnels()
    approve, decline = answers(
        lambda: rig.requests, lambda: cast(Any, tunnels), lambda _user: _MASTER
    )

    with pytest.raises(Exception, match="You don't have a tunnel yet") as none:
        await approve(admin, asked)
    assert getattr(none.value, "status_code", None) == 409

    tunnels.views = [_View("untried", None), _View("hosts", True)]
    refusing = requests.SwapRequests(
        rig.database, _sessions(rig.database, tmp_path / "refusing", hoster=_Refusing())
    )
    _approve, _ = answers(lambda: refusing, lambda: cast(Any, tunnels), lambda _user: _MASTER)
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
    with pytest.raises(Exception, match="any more"):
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
        f"You declined a swap of this file that guest {guest_name(guest)} asked for"
    ]
    assert await said_to(guest) == []


async def test_undo_of_a_decline_is_refused_when_the_request_cannot_wait_again(rig: Rig) -> None:
    world, guest, admin = rig.world, rig.actors.guest, rig.actors.admin
    now = 1_000_000
    service = requests.SwapRequests(rig.database, rig.sessions, clock=lambda: now)
    older = await service.ask(guest, [world.solo, world.twin])
    apart = await service.ask(guest, [world.twin])
    now += 5
    await service.decline(admin, older)
    await service.decline(admin, apart)
    now += 5
    await service.ask(guest, [world.solo])

    with pytest.raises(requests.RequestRefused, match="asked for the same files again"):
        await service.put_back(admin, older)
    ((left,), _) = await service.every(rig.access, admin, only=older)
    assert left.request.state == "declined"
    assert not [one for one in await _acts(rig) if one[0] == "swap_put_back"]

    # A newer request for other files is no answer to this one.
    await rig.database.execute("UPDATE users SET disabled = 1 WHERE id = ?", (guest.id,))
    with pytest.raises(requests.RequestRefused, match="Sign-in is turned off"):
        await service.put_back(admin, apart)
    await rig.database.execute("UPDATE users SET disabled = 0 WHERE id = ?", (guest.id,))
    now += requests.WAITS_SECONDS
    with pytest.raises(requests.RequestRefused, match="14 days for an answer are over"):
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
        99,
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
