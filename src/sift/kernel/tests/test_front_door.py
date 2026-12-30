# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the guard lets in from outside: which address, how far, and how fast."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import APIRouter, FastAPI, Request, Response, WebSocket
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from sift.kernel import body_cap, front_door
from sift.kernel.body_cap import BodyCap
from sift.kernel.front_door import FRONT_DOOR, FrontDoor, Guard, Pace, Reach, host_from, reach_of
from sift.kernel.wiring import SETTINGS, Part, provide

HOST = "sift.example.com"
CALLER = "203.0.113.9"


def outside(caller: str = CALLER, **more: str) -> dict[str, str]:
    """The headers a tunnel adds for a caller on the internet."""
    return {
        "host": HOST,
        "x-forwarded-for": caller,
        "cf-connecting-ip": caller,
        "x-forwarded-proto": "https",
        **more,
    }


@pytest.fixture
def app() -> FastAPI:
    made = FastAPI()

    @made.get("/_app/immutable/app.js")
    async def kept_forever() -> Response:
        kept = {"cache-control": "public, max-age=31536000", "cdn-cache-control": "max-age=60"}
        return Response("", headers=kept)

    @made.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def echo(path: str, request: Request) -> dict[str, Any]:
        return {"path": path, "bytes": len(await request.body())}

    @made.websocket("/api/live/stream")
    async def stream(socket: WebSocket) -> None:
        await socket.accept()
        await socket.send_text("in")
        await socket.close()

    made.add_middleware(BodyCap)
    made.add_middleware(Guard)
    # As the server runs it: the caller's own address takes the place of the proxy's.
    made.add_middleware(ProxyHeadersMiddleware)
    return made


@pytest.fixture
def door(app: FastAPI) -> FrontDoor:
    made = FrontDoor(host=HOST)
    provide(app, FRONT_DOOR, made)
    return made


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as made:
        yield made


def _stored_by_proxies(answer: httpx.Response) -> list[list[str]]:
    names = ("cdn-cache-control", "cloudflare-cdn-cache-control")
    return [answer.headers.get_list(name) for name in names]


@pytest.mark.parametrize(
    ("path", "more"),
    [
        ("/_app/immutable/app.js", {}),
        ("/api/settings/backup", {}),
        ("/", {"x-forwarded-proto": "http"}),
        ("/", {"host": "other.example.com"}),
    ],
)
def test_no_proxy_is_let_keep_any_answer_sent_outside(
    client: TestClient, door: FrontDoor, path: str, more: dict[str, str]
) -> None:
    answer = client.get(path, headers=outside() | more, follow_redirects=False)
    assert _stored_by_proxies(answer) == [["no-store"], ["no-store"]]


def test_a_browser_outside_still_keeps_the_programs_files(
    client: TestClient, door: FrontDoor
) -> None:
    answer = client.get("/_app/immutable/app.js", headers=outside())
    assert answer.headers["cache-control"] == "public, max-age=31536000"


@pytest.mark.parametrize(
    ("caller", "headers", "expected"),
    [
        ("127.0.0.1", {"host": "localhost"}, True),
        ("::1", {"host": "localhost"}, True),
        ("192.168.1.20", {"host": "sift.lan"}, False),
        ("127.0.0.1", {"host": "localhost", "x-forwarded-for": "192.168.1.20"}, False),
        # A tunnel on this device that names nobody still names the public address.
        ("127.0.0.1", {"host": HOST}, False),
    ],
)
def test_only_a_caller_with_nothing_in_between_is_on_sifts_own_device(
    app: FastAPI, door: FrontDoor, caller: str, headers: dict[str, str], expected: bool
) -> None:
    scope = {
        "type": "http",
        "app": app,
        "client": (caller, 50000),
        "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
    }
    assert front_door.on_sifts_own_device(Request(scope)) is expected


# --- which address ---------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["", "other.example.com"])
def test_nothing_is_answered_from_outside_but_the_address_an_admin_named(
    app: FastAPI, client: TestClient, host: str
) -> None:
    provide(app, FRONT_DOOR, FrontDoor(host=host))
    assert client.get("/", headers=outside()).status_code == 404
    assert client.get("/").status_code == 200


def test_before_the_door_is_built_outside_is_shut(client: TestClient) -> None:
    assert client.get("/", headers=outside()).status_code == 404


@pytest.mark.parametrize(
    "header", ["forwarded", "x-forwarded-for", "x-real-ip", "cf-connecting-ip", "via"]
)
def test_any_one_proxy_header_is_enough_to_be_outside(
    client: TestClient, door: FrontDoor, header: str
) -> None:
    assert client.get("/", headers={header: "x"}).status_code == 404


def test_the_public_address_is_outside_even_from_a_proxy_that_says_nothing(
    client: TestClient, door: FrontDoor
) -> None:
    sent = client.get("/x", headers={"host": HOST}, follow_redirects=False)
    assert sent.status_code == 308
    assert client.post("/api/backup/export", headers={"host": HOST}).status_code == 403


def test_a_plain_address_is_sent_to_https_and_never_written_to(
    client: TestClient, door: FrontDoor
) -> None:
    plain = outside(**{"x-forwarded-proto": "http"})
    sent = client.get("/browse", headers=plain, follow_redirects=False)
    assert (sent.status_code, sent.headers["location"]) == (308, f"https://{HOST}/browse")
    assert client.post("/api/auth/login", headers=plain).status_code == 403


@pytest.mark.parametrize(
    ("caller", "outside_"),
    [
        ("192.168.1.20", False),
        ("100.64.102.103", False),
        ("203.0.113.9", True),
        ("2001:db8::1", True),
        ("::ffff:192.168.1.20", False),
    ],
)
def test_a_direct_caller_is_judged_by_their_own_address(
    app: FastAPI, door: FrontDoor, caller: str, outside_: bool
) -> None:
    with TestClient(app, client=(caller, 50000), base_url="http://192.168.1.2") as direct:
        assert (direct.get("/").status_code == 404) is outside_


@pytest.mark.parametrize(
    ("host", "answered"),
    [
        ("localhost:5171", True),
        ("127.0.0.1:5171", True),
        ("[::1]:5171", True),
        ("192.168.1.2:5171", True),
        ("my-computer", True),
        ("nas.local", True),
        ("sift.home.arpa", True),
        ("elsewhere.example.net", False),
        ("127.0.0.1.example.net", False),
    ],
)
def test_at_home_a_public_name_that_is_not_sifts_is_refused(
    client: TestClient, door: FrontDoor, host: str, answered: bool
) -> None:
    assert (client.get("/", headers={"host": host}).status_code == 200) is answered


@pytest.mark.parametrize(
    ("typed", "host"),
    [
        ("sift.example.com", HOST),
        (" https://Sift.Example.com/browse ", HOST),
        ("localhost", None),
        ("10.0.0.1", None),
        ("a b.com", None),
        ("", None),
    ],
)
def test_the_address_an_admin_types_is_read_as_a_host(typed: str, host: str | None) -> None:
    assert host_from(typed) == host


# --- where from ------------------------------------------------------------------------------


def test_another_sites_page_may_not_write_or_open_a_socket(
    client: TestClient, door: FrontDoor
) -> None:
    ours, theirs = f"https://{HOST}", "https://elsewhere.example.net"
    assert client.post("/api/auth/login", headers=outside(origin=ours)).status_code == 200
    assert client.post("/api/auth/login", headers=outside(origin=theirs)).status_code == 403
    with client.websocket_connect("/api/live/stream", headers=outside(origin=ours)) as socket:
        assert socket.receive_text() == "in"
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/api/live/stream", headers=outside(origin=theirs)),
    ):
        pass


@pytest.mark.parametrize(
    ("headers", "refused"),
    [
        ({}, False),
        ({"origin": "http://localhost"}, False),
        ({"origin": "http://localhost", "sec-fetch-site": "same-origin"}, False),
        ({"origin": "null"}, False),
        ({"origin": front_door.SHELL_ORIGIN, "sec-fetch-site": "cross-site"}, False),
        ({"origin": "https://elsewhere.example.net"}, True),
        ({"origin": "http://localhost:5173"}, True),
        ({"origin": "null", "sec-fetch-site": "cross-site"}, True),
        ({"sec-fetch-site": "cross-site"}, True),
    ],
)
def test_at_home_a_write_another_site_sent_is_refused(
    client: TestClient, door: FrontDoor, headers: dict[str, str], refused: bool
) -> None:
    answer = client.post("/api/loops", headers=headers)
    assert (answer.status_code == 403) is refused
    if refused:
        assert answer.json()["detail"] == front_door.OTHER_SITE
    # A read is a link anybody may follow.
    assert client.get("/api/loops", headers=headers).status_code == 200


def test_at_home_an_origin_an_operator_listed_may_write(app: FastAPI, client: TestClient) -> None:
    listed = "https://elsewhere.example.net"
    provide(app, SETTINGS, SimpleNamespace(cors_origins=(listed,), outside_listener_port=5172))
    assert client.post("/api/loops", headers={"origin": listed}).status_code == 200


def test_a_browser_on_the_public_page_is_outside_whatever_its_proxy_did_to_the_host(
    client: TestClient, door: FrontDoor
) -> None:
    """A proxy that adds no header and sends its own Host leaves only the browser's word."""
    for said in ({"origin": f"https://{HOST}"}, {"referer": f"https://{HOST}/browse"}):
        assert client.post("/api/auth/login", headers=said).status_code == 404


def test_a_page_address_that_is_no_address_names_nobody(
    client: TestClient, door: FrontDoor
) -> None:
    answer = client.get("/", headers={"host": "localhost", "referer": "http://[x"})
    assert answer.status_code == 200


def test_a_caller_cannot_forge_being_at_home(client: TestClient, door: FrontDoor) -> None:
    for forged in ("127.0.0.1", "192.168.1.2"):
        # A proxy appends the address it saw to whatever the caller sent.
        sent = outside(**{"x-forwarded-for": f"{forged}, {CALLER}", "cf-connecting-ip": CALLER})
        assert client.post("/api/backup/restore", headers=sent).status_code == 403


# --- how far ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "reach"),
    [
        ("GET", "/browse", Reach.OPEN),
        ("GET", "/api/assets", Reach.OPEN),
        ("GET", "/api/logs/archive", Reach.HOME),
        ("GET", "/api/library/browse", Reach.HOME),
        ("GET", "/api/library/grants", Reach.HOME),
        ("GET", "/api/library/roots", Reach.OPEN),
        ("POST", "/api/auth/setup", Reach.HOME),
        ("POST", "/api/backup/restore", Reach.HOME),
        ("PUT", "/api/desktop/sharing", Reach.HOME),
        ("POST", "/api/library/roots", Reach.HOME),
        ("POST", "/api/tunnels", Reach.HOME),
        ("PUT", "/api/sharing", Reach.ASKS),
        ("POST", "/api/library/grants", Reach.ASKS),
        ("POST", "/api/auth/users", Reach.ASKS),
        ("POST", "/api/auth/users/x/invite", Reach.ASKS),
        ("POST", "/api/assets/delete", Reach.ASKS),
        ("DELETE", "/api/assets/x", Reach.ASKS),
        ("POST", "/api/ledger/x/undo-all", Reach.ASKS),
        ("POST", "/api/ledger/x/undo", Reach.OPEN),
        ("DELETE", "/api/assets/x/filings/y", Reach.OPEN),
        ("PUT", "/api/assets/x", Reach.OPEN),
        ("POST", "/api/something/new", Reach.ASKS),
        ("POST", "/api/backups-of-mine", Reach.ASKS),
        ("DELETE", "/api/folders/x", Reach.ASKS),
        ("PUT", "/api/folders/x/vault", Reach.OPEN),
        ("POST", "/api/dedup/groups/confirm", Reach.ASKS),
        ("POST", "/api/dedup/groups/dismiss", Reach.OPEN),
        ("POST", "/api/assets/x/rename", Reach.ASKS),
        ("POST", "/api/auth/login", Reach.OPEN),
        ("POST", "/api/auth/again", Reach.OPEN),
        ("DELETE", "/api/auth/sessions/x", Reach.OPEN),
        ("POST", "/api/auth/sign-everyone-out", Reach.ASKS),
        # A guest asks, and takes the ask back, from wherever they are; the swap itself stays home.
        ("POST", "/api/swap/requests", Reach.OPEN),
        ("POST", "/api/swap/requests/x/withdraw", Reach.OPEN),
        ("POST", "/api/swap/requests/", Reach.HOME),
        ("PUT", "/api/swap/requests", Reach.HOME),
        ("POST", "/api/swap/requests/x/approve", Reach.HOME),
        ("POST", "/api/swap/requests/x/decline", Reach.HOME),
        ("POST", "/api/swap/requests/x/withdraw/y", Reach.HOME),
        ("POST", "/api/swap/sessions", Reach.HOME),
        ("GET", "/api/swap/requests/mine", Reach.OPEN),
    ],
)
def test_how_far_each_act_reaches(method: str, path: str, reach: Reach) -> None:
    assert reach_of(method, path) is reach


def test_what_reaches_the_computer_is_refused_from_outside(
    client: TestClient, door: FrontDoor
) -> None:
    refused = client.post("/api/backup/restore", headers=outside())
    assert (refused.status_code, refused.json()["detail"]) == (403, front_door.HOME_ONLY)
    assert client.post("/api/backup/restore").status_code == 200


@pytest.mark.parametrize("path", ["/api//backup/export", "/api/backup/../backup/export"])
def test_a_path_spelled_oddly_never_reaches_further(
    client: TestClient, door: FrontDoor, path: str
) -> None:
    # A spelling no list knows is asked for the password, and no route answers to it.
    assert reach_of("POST", path) is not Reach.OPEN


async def _write(app: FastAPI, path: str, *, method: str = "POST", away: bool = True) -> int:
    """The status of a write to exactly this path, which a client would tidy before sending."""
    headers = outside() if away else {"host": "localhost"}
    said: list[int] = []

    async def nothing() -> Message:
        return {"type": "http.request", "body": b""}

    async def told(message: Message) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "scheme": "http",
        "query_string": b"",
        "client": (CALLER if away else "127.0.0.1", 1),
        "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
    }
    await app(scope, nothing, told)
    return said[0]


@pytest.fixture
def routed() -> FastAPI:
    """An application laid out as Sift's is: routers inside routers, and a page for every read."""
    made, inner, outer = FastAPI(), APIRouter(prefix="/things"), APIRouter()

    @inner.post("/{thing_id}/rate")
    async def rate(thing_id: str) -> str:
        return thing_id

    @made.get("/{path:path}")
    async def page(path: str) -> str:
        return path

    outer.include_router(inner)
    made.include_router(outer, prefix="/api")
    made.router.routes.append(made.router.routes.pop(0))
    made.add_middleware(Guard)
    provide(made, FRONT_DOOR, FrontDoor(host=HOST))
    return made


async def test_a_write_no_route_takes_is_refused_from_outside(routed: FastAPI) -> None:
    assert await _write(routed, "/api/things/x/rate") == 200
    assert await _write(routed, "/api/things/x/rate", method="PUT") == 403
    for path in ("/api/things/x", "/api/Things/x/rate", "/api//things/x/rate", "/nothing"):
        assert await _write(routed, path) == 403
        assert await _write(routed, path, away=False) == 405


async def test_a_route_added_later_is_known(routed: FastAPI) -> None:
    assert await _write(routed, "/api/late") == 403

    @routed.post("/api/late")
    async def late() -> None: ...

    assert await _write(routed, "/api/late") == 200


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_a_line_break_after_a_path_does_not_hide_it_from_the_lists(
    app: FastAPI, door: FrontDoor, method: str
) -> None:
    assert await _write(app, "/api/logs\n", method=method) == 403
    assert await _write(app, "/api/logs\n", method=method, away=False) != 403


# --- how fast --------------------------------------------------------------------------------


def test_sign_ins_side_by_side_from_one_caller_are_limited(
    client: TestClient, door: FrontDoor
) -> None:
    answers = [client.post("/api/auth/login", headers=outside()).status_code for _ in range(20)]
    assert answers.count(200) == front_door.SIGN_IN_BURST
    assert set(answers[front_door.SIGN_IN_BURST :]) == {429}
    # Somebody else, and the same person at home, are not held up.
    assert client.post("/api/auth/login", headers=outside("198.51.100.4")).status_code == 200
    assert client.post("/api/auth/login").status_code == 200


def test_sign_ins_from_many_callers_are_limited_together(
    client: TestClient, door: FrontDoor
) -> None:
    answers = [
        client.post("/api/auth/login", headers=outside(f"198.51.100.{n}")).status_code
        for n in range(80)
    ]
    assert front_door.SIGN_IN_ALL_BURST <= answers.count(200) <= front_door.SIGN_IN_ALL_BURST + 4


def test_one_caller_knocking_without_pause_keeps_nobody_else_out(
    client: TestClient, door: FrontDoor
) -> None:
    """What every caller shares is spent by requests let in, never by the ones refused."""
    for _ in range(front_door.SIGN_IN_ALL_BURST * 3):
        client.post("/api/auth/login", headers=outside())
    assert client.post("/api/auth/login", headers=outside("198.51.100.4")).status_code == 200


def test_writes_from_outside_are_limited_below_reads(client: TestClient, door: FrontDoor) -> None:
    answers = [
        client.put("/api/assets/x/rating", headers=outside()).status_code
        for _ in range(front_door.WRITES_BURST + 40)
    ]
    assert answers.count(200) < front_door.WRITES_BURST + 30
    assert answers[-1] == 429
    assert client.get("/api/assets", headers=outside()).status_code == 200


def test_callers_through_a_proxy_on_another_machine_are_told_apart() -> None:
    """The proxy's own last word, as anything before it is what the caller wrote."""

    def asking(peer: str, said: str) -> str:
        headers = [(b"x-forwarded-for", said.encode())]
        return front_door.address_outside(
            Request({"type": "http", "headers": headers, "client": (peer, 1)})
        )

    assert asking("192.168.1.20", "203.0.113.9") == "203.0.113.9"
    assert asking("192.168.1.20", "198.51.100.7, 203.0.113.9") == "203.0.113.9"
    assert asking("192.168.1.20", "junk") == "192.168.1.20"
    # A caller with an address of their own is never taken at their word.
    assert asking("203.0.113.9", "198.51.100.7") == "203.0.113.9"


def test_password_checks_on_a_session_are_limited_apart_from_the_rest(
    client: TestClient, door: FrontDoor
) -> None:
    for path in ("/api/auth/again", "/api/vault/unlock"):
        answers = [client.post(path, headers=outside()).status_code for _ in range(20)]
        assert answers.count(429) >= 20 - front_door.SIGN_IN_BURST - 1
    assert client.get("/api/auth/me", headers=outside()).status_code == 200


def test_one_kind_of_write_is_paced_per_user() -> None:
    part: Part[Pace] = Part("test_pace")
    app = FastAPI()
    connection = Request({"type": "http", "app": app, "headers": []})
    pace = front_door.pace_of(connection, part, per_second=0.1, burst=2)
    assert front_door.pace_of(connection, part, per_second=9, burst=9) is pace
    assert [front_door.too_fast(pace, "u1") for _ in range(2)] == [None, None]
    refused = front_door.too_fast(pace, "u1")
    assert refused is not None
    assert refused.status_code == 429
    assert refused.headers is not None and int(refused.headers["retry-after"]) >= 1
    assert front_door.too_fast(pace, "u2") is None


def test_a_bucket_refills_and_forgets_the_longest_unseen() -> None:
    now = [0.0]
    pace = Pace(per_second=2, burst=2, max_callers=2, clock=lambda: now[0])
    assert [pace.wait("a") for _ in range(3)] == [0.0, 0.0, 0.5]
    now[0] = 0.5
    assert pace.wait("a") == 0.0
    assert pace.wait("a") == 0.5
    pace.wait("b")
    pace.wait("c")
    assert pace.wait("a") == 0.0


def test_a_caller_is_kept_as_a_digest_and_an_ipv6_home_is_one_caller(app: FastAPI) -> None:
    door = FrontDoor(host=HOST)

    def named(address: str) -> str:
        return door.caller(Request({"type": "http", "headers": [], "client": (address, 1)}))

    assert named("203.0.113.9") != named("203.0.113.10")
    assert "203" not in named("203.0.113.9")
    assert named("2001:db8:1:2::1") == named("2001:db8:1:2:ffff::9")
    assert named("2001:db8:1:2::1") != named("2001:db8:1:3::1")
    assert FrontDoor().caller(
        Request({"type": "http", "headers": [], "client": ("203.0.113.9", 1)})
    ) != named("203.0.113.9")


async def test_one_caller_holds_only_so_many_requests_open(app: FastAPI, door: FrontDoor) -> None:
    """A slow stream is one request for a long time, so the count in a second says nothing of it."""
    let_go = asyncio.Event()
    started = 0

    async def slow(scope: Any, receive: Any, send: Any) -> None:
        nonlocal started
        started += 1
        await let_go.wait()

    guard = Guard(slow)
    answers: list[int] = []

    async def told(message: Any) -> None:
        if message["type"] == "http.response.start":
            answers.append(message["status"])

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/assets/x/stream",
        "scheme": "https",
        "query_string": b"",
        "client": (CALLER, 1),
        "app": app,
        "headers": [(b"host", HOST.encode()), (b"via", b"x")],
    }

    async def nothing() -> Any:
        return {"type": "http.request", "body": b""}

    held = [
        asyncio.create_task(guard(dict(scope), nothing, told))
        for _ in range(front_door.CALLER_OPEN)
    ]
    await asyncio.sleep(0)
    assert started == front_door.CALLER_OPEN
    await guard(dict(scope), nothing, told)
    assert answers == [429]
    let_go.set()
    await asyncio.gather(*held)
    assert door.open_now == {}


# --- how large -------------------------------------------------------------------------------


def _in_pieces(size: int) -> Iterator[bytes]:
    for _ in range(size // 1024):
        yield b"x" * 1024


def test_a_body_is_capped_as_it_arrives_not_as_it_was_declared(client: TestClient) -> None:
    over = body_cap.MAX_BODY_BYTES + 4096
    assert client.post("/api/auth/login", content=b"x" * over).status_code == 413
    assert client.post("/api/auth/login", content=_in_pieces(over)).status_code == 413
    assert client.post("/api/auth/login", content=_in_pieces(8192)).json()["bytes"] == 8192


async def test_a_route_that_hides_the_stop_still_answers_too_large() -> None:
    """A route that catches everything would answer as if the body had been whole."""
    said: list[int] = []

    async def hides(scope: Scope, receive: Receive, send: Send) -> None:
        try:
            while (await receive()).get("more_body"):
                pass
        except Exception:
            await send({"type": "http.response.start", "status": 200, "headers": []})

    async def arriving() -> Message:
        return {"type": "http.request", "body": b"x" * body_cap.MAX_BODY_BYTES, "more_body": True}

    async def sent(message: Message) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    scope = {"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}
    await BodyCap(hides)(scope, arriving, sent)
    assert said == [413]


async def test_a_route_that_fails_on_its_own_is_not_called_too_large() -> None:
    async def fails(scope: Scope, receive: Receive, send: Send) -> None:
        raise RuntimeError("its own")

    async def nothing() -> Message:
        return {"type": "http.request", "body": b""}

    async def sent(message: Message) -> None:
        raise AssertionError(message)

    scope = {"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}
    with pytest.raises(RuntimeError, match="its own"):
        await BodyCap(fails)(scope, nothing, sent)


# --- the listener kept for a tunnel or proxy -------------------------------------------------

OUTSIDE_PORT = 5172


class _ArrivedOn:
    """Sets the port a request came in on, as the server does from the socket."""

    def __init__(self, app: Any, port: int) -> None:
        self.app, self.port = app, port

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app({**scope, "server": ("127.0.0.1", self.port)}, receive, send)


def _arriving_on(app: FastAPI, port: int) -> TestClient:
    provide(app, SETTINGS, SimpleNamespace(cors_origins=(), outside_listener_port=OUTSIDE_PORT))
    return TestClient(
        _ArrivedOn(app, port), client=("127.0.0.1", 50000), base_url="http://localhost"
    )


def test_a_request_on_the_outside_listener_is_from_outside_whatever_it_says_of_itself(
    app: FastAPI, door: FrontDoor
) -> None:
    """A proxy that adds no header and names no public host is still judged as the outside."""
    silent = {"host": "localhost"}
    with _arriving_on(app, OUTSIDE_PORT) as client:
        assert client.get("/api/library", headers=silent).status_code == 404
        named = client.get("/api/library", headers={"host": HOST, "x-forwarded-proto": "https"})
        assert named.status_code == 200
        assert _stored_by_proxies(named) == [["no-store"], ["no-store"]]
        refused = client.get("/api/logs", headers={"host": HOST, "x-forwarded-proto": "https"})
        assert (refused.status_code, refused.json()["detail"]) == (403, front_door.HOME_ONLY)
    with _arriving_on(app, 5171) as client:
        assert client.get("/api/logs", headers=silent).status_code == 200


@pytest.mark.parametrize("path", ["/api/logs\t", "/api/\x00logs", "/api/tags\r", "/\x1fapi/tags"])
async def test_a_control_character_in_a_path_is_refused_from_outside(
    app: FastAPI, door: FrontDoor, path: str
) -> None:
    assert await _write(app, path, method="GET") == 403
    assert await _write(app, path, method="GET", away=False) != 403
