# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI, WebSocket, status
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect
from starlette.testclient import WebSocketTestSession

from sift.kernel.access import Role, Viewer
from sift.kernel.audience import EVERY_ADMIN, Audience
from sift.kernel.changes import (
    About,
    AssetOpinion,
    ChangeBus,
    RemoteAction,
    RemoteCommand,
    announce,
    announce_arrival,
    telling,
    whoever_sees,
)
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs.glance import Importing, QueueGlance
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.main import create_app
from sift.slices.live import MAX_CONNECTIONS_PER_USER, tuning
from sift.slices.live.router import LiveState, _rest, _send, stream_changes
from sift.slices.live.tuning import BEAT_SECONDS, FULL_AGAIN_SECONDS
from sift.testing.auth import establish_session
from sift.testing.eventually import until_here
from sift.testing.jobs import set_disabled

pytestmark = [pytest.mark.integration]

STREAM = "/api/live/stream"
STATE = "/api/live"

A_TAG = "01HX0000000000000000000T01"

QUIET_SECONDS = BEAT_SECONDS * 2.5


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    get_settings.cache_clear()
    yield create_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def sign_in(client: TestClient, role: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"live-{role}", password="Live-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def bus_of(client: TestClient) -> ChangeBus:
    return client.app.state.changes  # type: ignore[attr-defined,no-any-return]


def only(user_id: str) -> Audience:
    return Audience(frozenset({user_id}))


def messages_waiting(socket: object) -> int:
    waiting: int = socket._send_rx.statistics().current_buffer_used  # type: ignore[attr-defined]
    return waiting


def nothing_more_of_the_start(socket: WebSocketTestSession) -> None:
    time.sleep(QUIET_SECONDS)
    while waiting := messages_waiting(socket):
        for _ in range(waiting):
            socket.receive_json()
        time.sleep(QUIET_SECONDS)


def a_tag_there_to_share(client: TestClient) -> str:
    database = client.app.state.database  # type: ignore[attr-defined]
    portal = client.portal
    assert portal is not None, "the client is used inside its context, where its portal is open"
    portal.call(
        database.execute,
        "INSERT OR IGNORE INTO tags (id, name, created_at) VALUES (?, 'Shared', 0)",
        (A_TAG,),
    )
    return A_TAG


def share_a_tag_with(client: TestClient, guest_id: str) -> int:
    a_tag_there_to_share(client)
    answer = client.put(
        "/api/sharing",
        json={
            "object_type": "tag",
            "object_id": A_TAG,
            "subject_user_id": guest_id,
            "effect": "share",
        },
    )
    code: int = answer.status_code
    return code


def test_sharing_something_tells_the_account_it_was_shared_with(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    waiting = bus_of(client).subscribe(guest_id)

    assert share_a_tag_with(client, guest_id) == 200

    assert waiting.take(as_admin=True).about == (About.LIBRARY, About.MESSAGES)


def test_taking_a_share_back_tells_them_too(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    sign_in(client, "admin")
    assert share_a_tag_with(client, guest_id) == 200
    waiting = bus_of(client).subscribe(guest_id)

    taken_back = client.post(
        "/api/sharing/revoke",
        json={
            "object_type": "tag",
            "object_id": A_TAG,
            "subject_user_id": guest_id,
            "effect": "share",
        },
    )

    assert taken_back.status_code == 200, taken_back.text
    assert waiting.take(as_admin=True).about == (About.LIBRARY, About.MESSAGES, About.TAKEN)


def test_a_share_with_somebody_else_says_nothing_to_a_bystander(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    admin_id = sign_in(client, "admin")
    bystander = bus_of(client).subscribe(admin_id)

    assert share_a_tag_with(client, guest_id) == 200

    assert bystander.take(as_admin=True).about == ()


def test_the_plain_read_says_where_this_account_stands(client: TestClient) -> None:
    sign_in(client, "guest")

    answer = client.get(STATE)

    assert answer.status_code == 200
    assert answer.json()["about"] == []
    assert answer.json()["marker"]


def test_the_mark_moves_when_something_of_theirs_does(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    before = client.get(STATE).json()["marker"]

    sign_in(client, "admin")
    assert share_a_tag_with(client, guest_id) == 200
    sign_in(client, "guest")

    assert client.get(STATE).json()["marker"] != before


def test_the_mark_moves_when_a_preference_changes(client: TestClient) -> None:
    sign_in(client, "guest")
    before = client.get(STATE).json()["marker"]

    saved = client.put("/api/settings", json={"values": {"appearance.theme_base": "graphite"}})

    assert saved.status_code == 204
    assert client.get(STATE).json()["marker"] != before


def test_two_runs_of_the_application_never_share_a_mark(app: FastAPI) -> None:
    first = ChangeBus()
    second = ChangeBus()

    assert first.mark != second.mark, "two runs of the application agreed about where they stood"


def test_nobody_signed_in_is_told_nothing(client: TestClient) -> None:
    assert client.get(STATE).status_code == 401


def test_a_guest_is_told_when_something_of_theirs_moves(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")

    with client.websocket_connect(STREAM) as socket:
        bus_of(client).publish(only(guest_id), About.LIBRARY)
        message = socket.receive_json()

    assert message["about"] == ["library"]
    assert message["marker"]


def _socket_of(client: TestClient, role: str, name: str) -> tuple[str, dict[str, str]]:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, _ = establish_session(
        db_path, role=role, username=name, password="Live-Test-Passw0rd!"
    )
    return user_id, {"cookie": f"{SESSION_COOKIE_NAME}={token}"}


async def _a_tagged_file(database: Database, tag_id: str) -> None:
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, title, added_at)"
            " VALUES ('01HX0000000000000000000F01', 'digest-f01', 'video', '', 0)"
        )
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('01HX0000000000000000000R01', 'root', '/library', 0)"
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES ('01HX0000000000000000000L01',"
            " '01HX0000000000000000000F01', '01HX0000000000000000000R01', NULL, 'f', 'f.mp4', 0, 0)"
        )
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES ('01HX0000000000000000000F01', ?)",
            (tag_id,),
        )


async def _rename_the_tag(database: Database, tag_id: str) -> None:
    async with telling(database, whoever_sees("tag", tag_id), About.LIBRARY) as connection:
        await connection.execute("UPDATE tags SET name = 'Told' WHERE id = ?", (tag_id,))


async def _a_file_nobody_was_given(database: Database) -> None:
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, title, added_at)"
            " VALUES ('01HX0000000000000000000F02', 'digest-f02', 'video', '', 0)"
        )
        announce_arrival()
        announce(EVERY_ADMIN, About.JOBS)


def _told(socket: Any) -> list[str]:
    until_here(lambda: messages_waiting(socket), "something told")
    return sorted(socket.receive_json()["about"])


def _told_nothing(socket: Any) -> bool:
    time.sleep(QUIET_SECONDS)
    return messages_waiting(socket) == 0


def test_each_socket_is_sent_only_what_was_resolved_to_its_user(client: TestClient) -> None:
    database = client.app.state.database  # type: ignore[attr-defined]
    portal = client.portal
    assert portal is not None
    shown_id, shown = _socket_of(client, "guest", "live-shown")
    _, other = _socket_of(client, "guest", "live-other")
    sign_in(client, "admin")
    tag = a_tag_there_to_share(client)
    portal.call(_a_tagged_file, database, tag)
    assert share_a_tag_with(client, shown_id) == 200
    client.cookies.clear()

    with (
        client.websocket_connect(STREAM, headers=shown) as to_shown,
        client.websocket_connect(STREAM, headers=other) as to_other,
    ):
        sign_in(client, "admin")
        with client.websocket_connect(STREAM) as to_admin:
            portal.call(_rename_the_tag, database, tag)
            assert _told(to_admin) == ["library"]
            assert _told(to_shown) == ["library"]
            assert _told_nothing(to_other)

            portal.call(_a_file_nobody_was_given, database)
            assert _told(to_admin) == ["arrivals", "jobs"]
            assert _told_nothing(to_shown) and _told_nothing(to_other)


def test_an_admin_is_told_too(client: TestClient) -> None:
    admin_id = sign_in(client, "admin")

    with client.websocket_connect(STREAM) as socket:
        bus_of(client).publish(only(admin_id), About.LIBRARY)
        assert socket.receive_json()["about"] == ["library"]


def test_a_socket_with_no_session_is_refused(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(STREAM):
        pass


def test_the_socket_closes_when_the_account_is_disabled(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")

    with pytest.raises(WebSocketDisconnect), client.websocket_connect(STREAM) as socket:
        bus_of(client).publish(only(guest_id), About.LIBRARY)
        socket.receive_json()
        set_disabled(client.app.state.database.path, guest_id)  # type: ignore[attr-defined]
        for _ in range(5):
            bus_of(client).publish(only(guest_id), About.LIBRARY)
            socket.receive_json()


def test_a_socket_from_another_site_is_refused(client: TestClient) -> None:
    sign_in(client, "guest")

    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(STREAM, headers={"origin": "https://not-sift.example"}),
    ):
        pass


def test_a_socket_from_sifts_own_page_is_allowed(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")

    with client.websocket_connect(STREAM, headers={"origin": "http://testserver"}) as socket:
        bus_of(client).publish(only(guest_id), About.LIBRARY)
        assert socket.receive_json()["about"] == ["library"]


def test_a_browser_that_missed_something_is_told_to_re_read(client: TestClient) -> None:
    sign_in(client, "guest")

    with client.websocket_connect(f"{STREAM}?since=never-this") as socket:
        until_here(lambda: messages_waiting(socket), "a browser that missed something told")
        assert socket.receive_json()["about"], "it was told to re-read nothing at all"


def test_the_repair_covers_everything_a_screen_can_ask_about(client: TestClient) -> None:
    sign_in(client, "guest")

    with client.websocket_connect(f"{STREAM}?since=never-this") as socket:
        told = set(socket.receive_json()["about"])

    assert told == {about.value for about in About} - {About.OPINIONS.value, About.REMOTE.value}


def test_a_browser_is_repaired_once_and_not_on_every_beat(client: TestClient) -> None:
    sign_in(client, "guest")
    stranger = "01HX000000000000000000STRA"

    with client.websocket_connect(f"{STREAM}?since=never-this") as socket:
        socket.receive_json()
        bus_of(client).publish(only(stranger), About.LIBRARY)
        time.sleep(QUIET_SECONDS)
        sent = messages_waiting(socket)

    assert sent == 0, "the connection was repaired again on a later beat"


def test_an_idle_connection_that_missed_nothing_is_sent_nothing(client: TestClient) -> None:
    sign_in(client, "guest")
    marker = client.get(STATE).json()["marker"]

    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        sent = messages_waiting(socket)

    assert sent == 0


def test_a_first_connection_is_told_nothing_until_something_happens(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")

    with client.websocket_connect(STREAM) as socket:
        nothing_more_of_the_start(socket)
        assert messages_waiting(socket) == 0, "a browser that had just loaded was told to re-read"
        bus_of(client).publish(only(guest_id), About.LIBRARY)
        assert socket.receive_json()["about"] == ["library"]


def test_a_guest_on_a_live_connection_is_not_told_what_only_an_admin_may_hear(
    client: TestClient,
) -> None:
    sign_in(client, "guest")
    marker = client.get(STATE).json()["marker"]

    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        bus_of(client).publish(EVERY_ADMIN, About.JOBS)
        time.sleep(QUIET_SECONDS)
        heard = messages_waiting(socket)

    assert heard == 0


def test_an_admin_on_a_live_connection_is_told_it(client: TestClient) -> None:
    sign_in(client, "admin")
    marker = client.get(STATE).json()["marker"]

    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        bus_of(client).publish(EVERY_ADMIN, About.JOBS)

        heard = socket.receive_json()

    assert heard["about"] == ["jobs"]
    assert heard["queue"] == client.get("/api/jobs/glance").json(), "the page has to ask for it"


def test_an_old_count_told_with_the_last_word_is_put_right(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    left = [40, 40, 0]
    asked: list[int] = []

    async def counted(_viewer: Viewer) -> QueueGlance:
        asked.append(left[min(len(asked), 2)])
        return QueueGlance(importing=Importing(files=asked[-1]))

    client.app.state.queue_glance = counted  # type: ignore[attr-defined]
    sign_in(client, "admin")
    marker = client.get(STATE).json()["marker"]
    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        bus_of(client).publish(EVERY_ADMIN, About.JOBS)
        time.sleep(2 * QUIET_SECONDS)
        heard = [socket.receive_json() for _ in range(messages_waiting(socket))]

    told = [one["queue"]["importing"]["files"] for one in heard if one["queue"] is not None]
    assert (told[0], told[-1]) == (40, 0)
    assert "jobs" in heard[-1]["about"]
    assert asked[:3] == [40, 40, 0]


def test_a_guest_is_brought_nothing_of_the_queue(client: TestClient) -> None:
    sign_in(client, "guest")

    with client.websocket_connect(f"{STREAM}?since=never-this") as socket:
        heard = socket.receive_json()

    assert "jobs" in heard["about"]
    assert heard["queue"] is None


@pytest.mark.parametrize("fails", ["raises", "never answers"])
def test_a_queue_that_cannot_be_read_holds_no_message_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    monkeypatch.setattr(tuning, "GLANCE_DEADLINE_SECONDS", 0.05)

    async def unread(_viewer: Viewer) -> None:
        if fails == "raises":
            raise RuntimeError("database is locked")
        await asyncio.sleep(60)

    client.app.state.queue_glance = unread  # type: ignore[attr-defined]
    sign_in(client, "admin")
    marker = client.get(STATE).json()["marker"]
    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        bus_of(client).publish(EVERY_ADMIN, About.JOBS)
        heard = socket.receive_json()

    assert "jobs" in heard["about"] and heard["queue"] is None


def test_a_command_from_a_phone_does_not_wait_for_the_count(client: TestClient) -> None:
    asked: list[str] = []

    async def counted(viewer: Viewer) -> None:
        asked.append(viewer.id)

    client.app.state.queue_glance = counted  # type: ignore[attr-defined]
    admin = sign_in(client, "admin")
    marker = client.get(STATE).json()["marker"]
    press = RemoteCommand(id="c1", screen="s1", action=RemoteAction.MUTE, value=1)
    with client.websocket_connect(f"{STREAM}?since={marker}") as socket:
        nothing_more_of_the_start(socket)
        asked.clear()
        (open_now,) = bus_of(client)._by_user[admin]

        def both_in_one_step() -> None:
            open_now.note(About.JOBS, admins_only=True)
            open_now.note_command(press, expires_at=time.monotonic() + 60)

        portal = client.portal
        assert portal is not None
        portal.call(both_in_one_step)
        heard = socket.receive_json()

    assert {"jobs", "remote"} <= set(heard["about"])
    assert asked == []


def test_too_many_connections_for_one_account_is_refused(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    bus = bus_of(client)
    for _ in range(MAX_CONNECTIONS_PER_USER):
        bus.subscribe(guest_id)

    with pytest.raises(WebSocketDisconnect), client.websocket_connect(STREAM):
        pass


def test_one_under_the_limit_is_still_let_in(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    bus = bus_of(client)
    for _ in range(MAX_CONNECTIONS_PER_USER - 1):
        bus.subscribe(guest_id)

    with client.websocket_connect(STREAM) as socket:
        bus.publish(only(guest_id), About.LIBRARY)
        assert socket.receive_json()["about"] == ["library"]


def test_the_plain_read_says_so_at_the_cap(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    bus = bus_of(client)
    for _ in range(MAX_CONNECTIONS_PER_USER):
        bus.subscribe(guest_id)

    refused = client.get(STATE)

    assert refused.status_code == 429
    assert refused.headers["retry-after"] == str(FULL_AGAIN_SECONDS)


def test_the_plain_read_is_answered_one_under_the_cap(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")
    bus = bus_of(client)
    for _ in range(MAX_CONNECTIONS_PER_USER - 1):
        bus.subscribe(guest_id)

    assert client.get(STATE).status_code == 200


def test_a_closed_connection_gives_its_place_back(client: TestClient) -> None:
    guest_id = sign_in(client, "guest")

    with client.websocket_connect(STREAM):
        assert bus_of(client).open_for(guest_id) == 1

    assert bus_of(client).open_for(guest_id) == 0


class _StuckReader:
    def __init__(self) -> None:
        self.closed_with: int | None = None

    async def send_json(self, payload: object) -> None:
        await asyncio.sleep(3600)

    async def close(self, code: int) -> None:
        self.closed_with = code


async def test_a_reader_that_cannot_keep_up_is_let_go() -> None:
    stuck = _StuckReader()

    kept_going = await _send(cast("WebSocket", stuck), LiveState(about=[], marker="1"))

    assert kept_going is False
    assert stuck.closed_with == 1013


class _VanishingReader:
    def __init__(self, failure: BaseException) -> None:
        self._failure = failure
        self.sends = 0
        self.closed_with: int | None = None

    async def send_json(self, payload: object) -> None:
        self.sends += 1
        raise self._failure

    async def close(self, code: int) -> None:
        self.closed_with = code


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("operation on a closed transport"),
        WebSocketDisconnect(1001),
    ],
    ids=["a torn-down transport", "a close frame"],
)
async def test_a_client_that_vanishes_mid_send_ends_quietly(failure: BaseException) -> None:
    gone = _VanishingReader(failure)

    kept_going = await _send(cast("WebSocket", gone), LiveState(about=[], marker="1"))

    assert kept_going is False
    assert gone.sends == 1, "it should have tried exactly once and then given up"
    assert gone.closed_with is None, "there was nobody left to send a close code to"


def test_a_locked_session_is_refused(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sign_in(client, "admin")

    async def locked(_socket: object) -> object:
        return SimpleNamespace(locked=True, viewer=Viewer(id="somebody", role=Role.ADMIN))

    monkeypatch.setattr(sys.modules["sift.slices.live.router"], "viewer_on", locked)

    with (
        pytest.raises(WebSocketDisconnect) as refused,
        client.websocket_connect("/api/live/stream"),
    ):
        pass

    assert refused.value.code == status.WS_1008_POLICY_VIOLATION


def test_a_session_locked_while_the_connection_is_open_is_let_go_on_the_next_beat(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    router = sys.modules["sift.slices.live.router"]
    answer_truthfully = router.viewer_on
    asked = 0

    async def locked_after_the_handshake(socket: object) -> object:
        nonlocal asked
        found = await answer_truthfully(socket)
        asked += 1
        if asked == 1:
            return found
        return SimpleNamespace(locked=True, viewer=found.viewer)

    monkeypatch.setattr(router, "viewer_on", locked_after_the_handshake)

    with pytest.raises(WebSocketDisconnect) as ended, client.websocket_connect(STREAM) as socket:
        for _ in range(5):
            bus_of(client).publish(EVERY_ADMIN, About.LIBRARY)
            socket.receive_json()

    assert ended.value.code == status.WS_1008_POLICY_VIOLATION
    assert asked > 1, "the lock was never re-asked, so this proved only the check at the door"


class _OneBeatSocket:
    def __init__(self, bus: ChangeBus, *, dies_on_close: BaseException | None = None) -> None:
        self.app = SimpleNamespace(
            state=SimpleNamespace(settings=SimpleNamespace(cors_origins=()), changes=bus)
        )
        self.headers = {"origin": "http://testserver", "host": "testserver"}
        self.query_params: dict[str, str] = {"since": "not where this account stands"}
        self._dies_on_close = dies_on_close
        self.accepted = False
        self.sends = 0
        self.closed_with: int | None = None

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, _payload: object) -> None:
        self.sends += 1
        raise WebSocketDisconnect(1001)

    async def close(self, code: int = 1000) -> None:
        self.closed_with = code
        if self._dies_on_close is not None:
            raise self._dies_on_close


async def _run_until_it_stops(socket: _OneBeatSocket, *, allowed: bool) -> None:
    async def found(_socket: object) -> object:
        return SimpleNamespace(
            locked=not allowed,
            viewer=Viewer(id="somebody", role=Role.ADMIN),
        )

    module = sys.modules["sift.slices.live.router"]
    original = getattr(module, "viewer_on")  # noqa: B009
    setattr(module, "viewer_on", found)  # noqa: B010
    try:
        await stream_changes(cast("WebSocket", socket))
    finally:
        setattr(module, "viewer_on", original)  # noqa: B010


async def test_a_connection_that_cannot_be_sent_to_is_let_go() -> None:
    bus = ChangeBus()
    socket = _OneBeatSocket(bus)

    await _run_until_it_stops(socket, allowed=True)

    assert socket.accepted
    assert socket.sends == 1, "it should have tried exactly once and then given up"
    assert bus.open_connections() == 0, "the connection was never given back to the bus"


@pytest.mark.parametrize(
    "how",
    [WebSocketDisconnect(1001), RuntimeError("operation on a closed transport")],
    ids=["a close frame", "a torn-down transport"],
)
async def test_a_client_already_gone_when_it_is_closed_on_is_not_an_error(
    how: BaseException,
) -> None:
    socket = _OneBeatSocket(ChangeBus(), dies_on_close=how)

    await _run_until_it_stops(socket, allowed=False)

    assert socket.closed_with == status.WS_1008_POLICY_VIOLATION


class _ClosedTabSocket(_OneBeatSocket):
    def __init__(self, bus: ChangeBus) -> None:
        super().__init__(bus)
        self.query_params = {}
        self.receives = 0

    async def receive(self) -> dict[str, object]:
        self.receives += 1
        await asyncio.sleep(0)
        return {"type": "websocket.disconnect", "code": 1001}


async def test_a_tab_closed_on_a_quiet_connection_gives_its_place_back() -> None:
    bus = ChangeBus()
    socket = _ClosedTabSocket(bus)

    try:
        async with asyncio.timeout(BEAT_SECONDS * 5):
            await _run_until_it_stops(socket, allowed=True)
    except TimeoutError:
        pytest.fail("the beat went round again on a connection whose browser had gone")

    assert socket.sends == 0, "there was nothing to send, which is the whole point of this one"
    assert socket.receives == 1
    assert bus.open_connections() == 0, "the connection was never given back to the bus"


class _SilentReader:
    def __init__(self) -> None:
        self.receives = 0

    async def receive(self) -> dict[str, object]:
        self.receives += 1
        await asyncio.sleep(3600)
        raise AssertionError("unreachable")


class _TalkingReader:
    def __init__(self) -> None:
        self.receives = 0

    async def receive(self) -> dict[str, object]:
        self.receives += 1
        await asyncio.sleep(0)
        return {"type": "websocket.receive", "text": "hello"}


async def test_a_beat_with_nobody_saying_anything_waits_and_keeps_the_connection() -> None:
    quiet = _SilentReader()

    still_there = await _rest(cast("WebSocket", quiet), asyncio.Event())

    assert still_there is True
    assert quiet.receives == 1


async def test_a_client_that_sends_anything_at_all_is_finished() -> None:
    chatty = _TalkingReader()

    still_there = await _rest(cast("WebSocket", chatty), asyncio.Event())

    assert still_there is False
    assert chatty.receives == 1, "it should have stopped on the first frame"


def as_user(client: TestClient, role: str, name: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=name, password="Live-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def mark(client: TestClient) -> str:
    found: str = client.get(STATE).json()["marker"]
    return found


def test_a_guests_mark_stays_while_others_are_told_things(client: TestClient) -> None:
    other = as_user(client, "guest", "live-guest-b")
    as_user(client, "admin", "live-admin")
    guest = as_user(client, "guest", "live-guest-a")
    before = mark(client)

    bus = bus_of(client)
    bus.publish(only(other), About.LIBRARY)
    bus.publish(EVERY_ADMIN, About.JOBS)
    bus.publish_opinion(
        other,
        AssetOpinion(
            asset_id="01HX0000000000000000000A01",
            favorite=True,
            rating=None,
            views=0,
            pinned=False,
            o_count=0,
        ),
    )

    assert mark(client) == before, "a guest's mark moved for what somebody else was told"
    bus.publish(only(guest), About.LIBRARY)
    assert mark(client) != before


def test_an_admins_mark_moves_for_what_every_admin_is_told(client: TestClient) -> None:
    other = as_user(client, "guest", "live-guest-b")
    as_user(client, "admin", "live-admin")
    before = mark(client)

    bus_of(client).publish(only(other), About.LIBRARY)
    assert mark(client) == before
    bus_of(client).publish(EVERY_ADMIN, About.JOBS)
    assert mark(client) != before


def test_a_guest_back_after_others_acted_is_not_told_to_read_again(client: TestClient) -> None:
    other = as_user(client, "guest", "live-guest-b")
    guest = as_user(client, "guest", "live-guest-a")
    since = mark(client)
    bus_of(client).publish(only(other), About.LIBRARY)
    bus_of(client).publish(EVERY_ADMIN, About.JOBS)

    with client.websocket_connect(f"{STREAM}?since={since}") as socket:
        nothing_more_of_the_start(socket)
        assert messages_waiting(socket) == 0, "a guest was repaired for what others were told"

    bus_of(client).publish(only(guest), About.LIBRARY)
    with client.websocket_connect(f"{STREAM}?since={since}") as socket:
        message = socket.receive_json()
    assert "library" in message["about"]
    assert message["marker"] == mark(client)
