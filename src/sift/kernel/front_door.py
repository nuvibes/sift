# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who may come in from the internet, and how far, decided before any route runs.

A request is from outside when it came in on the listener kept for a tunnel or proxy, carries a
proxy's header, or has an address that is not this network's.
From outside nothing is answered until an admin has named Sift's public address; then only that
host, over HTTPS, at a bounded rate, and never the acts that reach the computer itself. An admin
whose session is stolen away from home can therefore change the library and not the machine.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sift.kernel.http import (
    FORWARDING_HEADERS,
    is_https,
    is_local_request,
    origin_is_allowed,
    reached_over_the_local_network,
)
from sift.kernel.log import security_event
from sift.kernel.told_outside import answering
from sift.kernel.wiring import SETTINGS, Part, hold, part_or_none

PUBLIC_ADDRESS_KEY = "network.public_address"

#: A host name with at least one dot, as a certificate names one; no scheme, port or path.
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def host_from(said: str) -> str | None:
    """The host name in what an admin typed, an address with its scheme included, or None."""
    host = re.sub(r"^https?://", "", said.strip().casefold()).split("/", 1)[0].rstrip(".")
    return host if _HOST.fullmatch(host) else None


def _header(headers: Mapping[str, str], name: str) -> str:
    return headers.get(name, "")


def _host_of(headers: Mapping[str, str]) -> str:
    """The host a request names, without its port."""
    return re.sub(r":\d+$", "", _header(headers, "host").strip().casefold())


def _hosts_named(headers: Mapping[str, str]) -> set[str]:
    """The host a request names, and the hosts of the page its browser says it came from."""
    named = {_host_of(headers)}
    for name in ("origin", "referer"):
        try:
            said = urlsplit(_header(headers, name)).hostname
        except ValueError:
            continue
        if said:
            named.add(said.casefold())
    return named


def _is_an_address(host: str | None) -> bool:
    try:
        ipaddress.ip_address(host or "")
    except ValueError:
        return False
    return True


#: Carrier-grade NAT's range, which private overlay networks between one's own devices use.
_OVERLAY = ipaddress.ip_network("100.64.0.0/10")


def _on_an_overlay(client: str) -> bool:
    return ipaddress.ip_address(client) in _OVERLAY


def _on_the_outside_listener(connection: HTTPConnection) -> bool:
    """Whether this request came in on the port kept for a tunnel or proxy: the socket's own
    answer, which nothing written on the request changes."""
    settings = part_or_none(connection, SETTINGS)
    server = connection.scope.get("server")
    if settings is None or not server:
        return False
    return bool(server[1] == settings.outside_listener_port)


def came_from_outside(connection: HTTPConnection) -> bool:
    """Whether this request reached Sift through a proxy or tunnel, or from off this network."""
    if _on_the_outside_listener(connection):
        return True
    client = connection.client.host if connection.client is not None else None
    names = connection.headers.keys()
    if any(name.lower() in FORWARDING_HEADERS for name in names):
        return True
    door = part_or_none(connection, FRONT_DOOR)
    if door is not None and door.host and door.host in _hosts_named(connection.headers):
        # A proxy that says nothing about itself is still the public address, and a browser
        # names the page it is on even where such a proxy rewrote the Host.
        return True
    # The server always has an address for a caller over TCP; a test's client has a word.
    if client is None or not _is_an_address(client):
        return False
    return not (reached_over_the_local_network(client, names) or _on_an_overlay(client))


def on_sifts_own_device(connection: HTTPConnection) -> bool:
    """Whether the caller is on the device running Sift, with nothing in between."""
    client = connection.client.host if connection.client is not None else None
    return not came_from_outside(connection) and is_local_request(client, connection.headers.keys())


#: Endings no public name has, and so names a home network may give a computer.
_LOCAL_ENDINGS = (".local", ".lan", ".home", ".internal", ".localdomain", ".localhost", ".test")


def answers_to(host: str, public: str) -> bool:
    """Whether a request at home may name this host. A public name that is not Sift's own is a
    page elsewhere pointing its name at this computer, to be read as if it were Sift."""
    bare = host.strip("[]")
    return (
        host == public
        or "." not in host
        or _is_an_address(bare)
        or host.endswith((*_LOCAL_ENDINGS, ".home.arpa", ".ts.net"))
    )


# --- what outside may not do -----------------------------------------------------------------


class Reach(StrEnum):
    """How far an act may be taken from outside the local network."""

    #: Anyone the route itself allows.
    OPEN = "open"
    #: An admin who has given their password in the last few minutes.
    ASKS = "asks"
    #: Nobody: it reaches the computer, its disks, its keys, or how Sift is reached.
    HOME = "home"


#: Reads refused from outside as well as writes: what they answer names the disk, the logs, a key.
_HOME_READS = (
    "/api/backup",
    "/api/desktop",
    "/api/libraries/duplicate",
    "/api/library/browse",
    "/api/library/grants",
    "/api/library/roots/change-location",
    "/api/logs",
    "/api/save-log",
    "/api/stash-migration",
)

#: Writes refused from outside.
_HOME_WRITES = (
    "/api/auth/master-key",
    "/api/auth/setup",
    "/api/backup",
    "/api/capture/import",
    "/api/desktop",
    "/api/download-routes",
    "/api/download-tools",
    "/api/faces/packs",
    "/api/faces/references/folder",
    "/api/faces/weights",
    "/api/importing/folders",
    "/api/libraries",
    "/api/library/repair",
    "/api/library/roots",
    "/api/music/lookup/key",
    "/api/performance",
    "/api/semantic/models",
    "/api/site-connections",
    "/api/site-options",
    "/api/stash-boxes",
    "/api/stash-migration",
    "/api/swap",
    "/api/tunnels",
    "/api/update",
    "/api/watermarks/models",
)

#: An admin's ordinary work in the library, which a session is enough for. A write on no list here
#: asks for the password, so a new route is the careful kind until somebody says otherwise.
_OPEN_WRITES = (
    "/api/artists",
    "/api/assets",
    # Sign-in's own acts, one by one, so a new act there asks until it is named here.
    "/api/auth/again",
    "/api/auth/codes",
    "/api/auth/invite",
    "/api/auth/lock",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/password",
    "/api/auth/pin",
    "/api/auth/sessions",
    "/api/auth/unlock",
    "/api/auth/unlock-secrets",
    "/api/collections",
    "/api/dedup",
    "/api/downloads",
    "/api/faces",
    "/api/folders",
    "/api/insights",
    "/api/jobs",
    "/api/ledger",
    "/api/live",
    "/api/loops",
    "/api/organize",
    "/api/people",
    "/api/photo-sets",
    "/api/remote",
    "/api/search",
    # Its route asks for itself, as only a setting of the whole Sift needs it.
    "/api/settings",
    "/api/sites",
    "/api/songs",
    "/api/suggestions",
    "/api/tags",
    "/api/tasks",
    "/api/theater",
    "/api/usernames",
    "/api/vault",
    "/api/workbench",
)

#: The same, where the part that says so comes after an id.
_ASKS_SHAPES = re.compile(
    r"/api/(assets/[^/]+ DELETE|assets/[^/]+/rename POST|folders/[^/]+ DELETE"
    r"|ledger/[^/]+/undo-all POST|ledger/[^/]+/undo-run POST)"
)

#: Asked even though a wider line above opens them: who may come in, what they see, and removal.
_ASKS_WRITES = (
    "/api/assets/delete",
    "/api/assets/move",
    "/api/auth/users",
    "/api/dedup/groups/confirm",
    "/api/organize/rename",
)


#: A guest's own asking under a root kept at home, each named whole: it leaves a line for an admin
#: to answer and starts nothing.
_OPEN_SHAPES = re.compile(r"/api/swap/requests(/[^/]+/withdraw)? POST")


def _under(path: str, roots: Iterable[str]) -> bool:
    return any(path == root or path.startswith(f"{root}/") for root in roots)


def reach_of(method: str, path: str) -> Reach:
    """How far this act may be taken from outside, by its path and whether it changes anything."""
    if not path.startswith("/api/"):
        return Reach.OPEN
    if method in SAFE_METHODS:
        return Reach.HOME if _under(path, _HOME_READS) else Reach.OPEN
    if _OPEN_SHAPES.fullmatch(f"{path} {method}"):
        return Reach.OPEN
    if _under(path, _HOME_WRITES):
        return Reach.HOME
    if _under(path, _ASKS_WRITES) or _ASKS_SHAPES.fullmatch(f"{path} {method}"):
        return Reach.ASKS
    return Reach.OPEN if _under(path, _OPEN_WRITES) else Reach.ASKS


def _a_route_takes(connection: HTTPConnection, scope: Scope) -> bool:
    """Whether a route answers this method at exactly this path, by the application's own routes
    as they stand. The path is compared as it was sent: a spelling no route has is unknown."""
    asked = dict(scope)  # Matching leaves notes in what it is handed.
    routes = connection.app.router.routes
    return any(route.matches(asked)[0] is Match.FULL for route in routes)


def address_outside(connection: HTTPConnection) -> str:
    """Who is asking, where a proxy on another machine of this network carries the request: the
    address the proxy itself added, last in the list, as anything before it is the caller's word.
    The server reads a proxy on this computer by itself. Only ever tells callers apart: it opens
    nothing."""
    said = connection.client.host if connection.client is not None else ""
    if reached_over_the_local_network(said, ()):
        added = _header(connection.headers, "x-forwarded-for").rpartition(",")[2].strip()
        if _is_an_address(added):
            return added
    return said


# --- how fast --------------------------------------------------------------------------------


@dataclass(slots=True)
class _Bucket:
    tokens: float
    at: float


class Pace:
    """So many requests a second from one caller, with a burst: a token bucket per caller."""

    def __init__(
        self,
        *,
        per_second: float,
        burst: int,
        max_callers: int = 4096,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._rate = per_second
        self._burst = burst
        self._max = max_callers
        self._clock = clock
        self._by_caller: dict[str, _Bucket] = {}

    def wait(self, caller: str) -> float:
        """0 when this request may go, else the seconds until one may. Taking one spends one."""
        now = self._clock()
        bucket = self._by_caller.pop(caller, None) or _Bucket(float(self._burst), now)
        bucket.tokens = min(self._burst, bucket.tokens + (now - bucket.at) * self._rate)
        bucket.at = now
        waits = 0.0 if bucket.tokens >= 1 else (1 - bucket.tokens) / self._rate
        if waits == 0.0:
            bucket.tokens -= 1
        # Put back last, so the first in the map is always the longest unseen.
        self._by_caller[caller] = bucket
        while len(self._by_caller) > self._max:
            del self._by_caller[next(iter(self._by_caller))]
        return waits


def pace_of(connection: HTTPConnection, part: Part[Pace], *, per_second: float, burst: int) -> Pace:
    """The pace one kind of write is held to per User, made the first time it is asked for."""
    pace = part_or_none(connection, part)
    if pace is None:
        pace = Pace(per_second=per_second, burst=burst)
        hold(connection, part, pace)
    return pace


def too_fast(pace: Pace, who: str) -> HTTPException | None:
    """The refusal of one more such write from `who` now, or None when it may go."""
    waits = pace.wait(who)
    if waits == 0:
        return None
    return HTTPException(429, TOO_FAST, headers={"retry-after": str(max(1, round(waits)))})


#: Signing in, invites and everything else asked before a session exists. All callers together are
#: bounded too, as an attacker can have many addresses and one library has few people.
SIGN_IN_PER_SECOND, SIGN_IN_BURST = 0.2, 12
SIGN_IN_ALL_PER_SECOND, SIGN_IN_ALL_BURST = 2.0, 60
#: A wall of pictures is a few hundred requests in a second or two.
CALLER_PER_SECOND, CALLER_BURST = 60.0, 1_200
#: Writes: several players reporting where they are, and a person's own presses, with room. Each can
#: keep a row for good, so nobody outside may write as fast as a wall reads.
WRITES_PER_SECOND, WRITES_BURST = 5.0, 300
#: Requests one caller may have open together: streams, walls and sockets of a few windows.
CALLER_OPEN = 96

_SIGN_IN = ("/api/auth/login", "/api/auth/invite", "/api/auth/password/check")

#: Where a password, PIN or code is checked on a session: each check is slow on purpose.
_CHECKS = ("/api/auth", "/api/vault/unlock")


@dataclass
class FrontDoor:
    """What is known about the outside: Sift's public host, and who has been knocking."""

    #: The host Sift answers to from outside; empty while it answers to none.
    host: str = ""
    sign_in: Pace = field(
        default_factory=lambda: Pace(per_second=SIGN_IN_PER_SECOND, burst=SIGN_IN_BURST)
    )
    sign_in_all: Pace = field(
        default_factory=lambda: Pace(per_second=SIGN_IN_ALL_PER_SECOND, burst=SIGN_IN_ALL_BURST)
    )
    checks: Pace = field(
        default_factory=lambda: Pace(per_second=SIGN_IN_PER_SECOND, burst=SIGN_IN_BURST)
    )
    everything: Pace = field(
        default_factory=lambda: Pace(per_second=CALLER_PER_SECOND, burst=CALLER_BURST)
    )
    writes: Pace = field(
        default_factory=lambda: Pace(per_second=WRITES_PER_SECOND, burst=WRITES_BURST)
    )
    open_now: dict[str, int] = field(default_factory=dict)
    #: For this run only, so what is kept about a caller cannot be turned back into an address.
    _salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))

    def caller(self, connection: HTTPConnection) -> str:
        """A caller as this run knows them: a digest, never the address. An IPv6 caller is their
        /64, which is what one home is given."""
        said = address_outside(connection)
        if _is_an_address(said):
            ip = ipaddress.ip_address(said)
            if ip.version == 6 and ip.ipv4_mapped is None:
                said = str(ipaddress.ip_network(f"{said}/64", strict=False))
        return hashlib.blake2b(said.encode(), key=self._salt, digest_size=12).hexdigest()


FRONT_DOOR: Part[FrontDoor] = Part("front_door")


NOT_OPEN = "There's nothing at this address."
HOME_ONLY = "You can only do this on the same network as the computer running Sift."
TOO_FAST = "Too many requests. Try again in a moment."
WRONG_NAME = (
    "Sift doesn't recognize this address. Open Sift using the name or IP address of"
    " the computer running Sift, then add this address in Settings > Privacy and"
    " Security > Public address."
)


OTHER_SITE = "Sift blocked this change because it came from another website."

#: The desktop app's own screen, served under its own scheme.
SHELL_ORIGIN = "sift-shell://app"


def sent_by_another_site(connection: HTTPConnection, scope: Scope) -> bool:
    """Whether a write at home was sent by a page of another site, which a browser says in its
    Origin and fetch headers. A tool sends neither, and an app with no page of its own says
    `null` without the fetch headers; both stay allowed."""
    if str(scope.get("method", "GET")) in SAFE_METHODS:
        return False
    headers = connection.headers
    origin = headers.get("origin")
    settings = part_or_none(connection, SETTINGS)
    trusted = (SHELL_ORIGIN, *(settings.cors_origins if settings is not None else ()))
    if origin in trusted:
        return False
    if headers.get("sec-fetch-site", "").casefold() == "cross-site":
        return True
    return origin != "null" and not origin_is_allowed(origin, headers.get("host"), ())


#: What a shared cache in front of Sift obeys before `Cache-Control`, the second Cloudflare alone.
#: A browser reads neither, and keeps what `Cache-Control` lets it.
_KEEP_NOTHING = (
    (b"cdn-cache-control", b"no-store"),
    (b"cloudflare-cdn-cache-control", b"no-store"),
)


def _kept_by_no_proxy(send: Send) -> Send:
    """`send`, with every answer told to be stored by nothing between Sift and the browser."""

    async def told(message: Message) -> None:
        if message["type"] == "http.response.start":
            names = {name for name, _ in _KEEP_NOTHING}
            said = [pair for pair in message.get("headers", ()) if pair[0].lower() not in names]
            message = {**message, "headers": [*said, *_KEEP_NOTHING]}
        await send(message)

    return told


class Guard:
    """The middleware: every request and socket from outside is judged before the application."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        door = part_or_none(connection, FRONT_DOOR) or FrontDoor()
        outside = came_from_outside(connection)
        answering(outside=outside)
        if not outside:
            if not answers_to(_host_of(connection.headers), door.host):
                security_event("door.wrong_name")
                await _refuse(_plain(421, WRONG_NAME), scope, receive, send)
                return
            if scope["type"] == "http" and sent_by_another_site(connection, scope):
                security_event("door.other_site")
                await _refuse(_plain(403, OTHER_SITE), scope, receive, send)
                return
            await self.app(scope, receive, send)
            return
        send = _kept_by_no_proxy(send)
        refusal = self._refusal(door, connection, scope)
        if refusal is not None:
            await _refuse(refusal, scope, receive, send)
            return
        caller = door.caller(connection)
        held = door.open_now.get(caller, 0)
        if held >= CALLER_OPEN:
            security_event("door.too_many_open", caller=caller)
            await _refuse(_plain(429, TOO_FAST, retry=1), scope, receive, send)
            return
        door.open_now[caller] = held + 1
        try:
            await self.app(scope, receive, send)
        finally:
            if door.open_now[caller] <= 1:
                del door.open_now[caller]
            else:
                door.open_now[caller] -= 1

    def _refusal(
        self, door: FrontDoor, connection: HTTPConnection, scope: Scope
    ) -> JSONResponse | RedirectResponse | None:
        headers = connection.headers
        path = str(scope["path"])
        method = str(scope.get("method", "GET"))
        caller = door.caller(connection)
        if not door.host or _host_of(headers) != door.host:
            security_event("door.wrong_address", caller=caller, set=bool(door.host))
            return _plain(404, NOT_OPEN)
        secure = is_https(
            connection.url.scheme.replace("ws", "http"), _header(headers, "x-forwarded-proto")
        )
        if not secure:
            if method in SAFE_METHODS and scope["type"] == "http":
                return RedirectResponse(
                    f"https://{door.host}{connection.url.path}", status_code=308
                )
            return _plain(403, NOT_OPEN)
        if method not in SAFE_METHODS or scope["type"] == "websocket":
            # A browser always says where such a request came from, signed in or not yet.
            origin = _header(headers, "origin")
            if origin and origin.casefold() != f"https://{door.host}":
                security_event("door.other_origin", caller=caller)
                return _plain(403, NOT_OPEN)
        waits = _wait(door, caller, method, path)
        if waits > 0:
            security_event("door.too_fast", caller=caller, signing_in=_under(path, _SIGN_IN))
            return _plain(429, TOO_FAST, retry=max(1, round(waits)))
        if reach_of(method, path) is Reach.HOME:
            security_event("door.home_only", caller=caller)
            return _plain(403, HOME_ONLY)
        # A route's pattern also matches its path with a line break after it, which no list knows:
        # no route's path holds a control character, so one is refused for any method.
        if any(character < " " for character in path) or (
            method not in SAFE_METHODS and not _a_route_takes(connection, scope)
        ):
            security_event("door.no_route", caller=caller)
            return _plain(403, NOT_OPEN)
        return None


def _wait(door: FrontDoor, caller: str, method: str, path: str) -> float:
    """How long this caller must hold off before such a request; nothing when it may go on."""
    if _under(path, _SIGN_IN):
        # One caller's first: a request already refused must not spend what everybody shares, or
        # one caller asking without pause would keep the rest from signing in.
        return door.sign_in.wait(caller) or door.sign_in_all.wait("all")
    if method in SAFE_METHODS:
        return door.everything.wait(caller)
    if _under(path, _CHECKS):
        return door.checks.wait(caller)
    return door.everything.wait(caller) or door.writes.wait(caller)


def _plain(status: int, words: str, *, retry: int | None = None) -> JSONResponse:
    headers = {"cache-control": "no-store", "x-content-type-options": "nosniff"}
    if retry is not None:
        headers["retry-after"] = str(retry)
    return JSONResponse({"detail": words}, status_code=status, headers=headers)


async def _refuse(
    answer: JSONResponse | RedirectResponse, scope: Scope, receive: Receive, send: Send
) -> None:
    if scope["type"] == "websocket":
        # Closed before it is accepted, which the server answers as a plain 403.
        await receive()
        await send({"type": "websocket.close", "code": 1008})
        return
    await answer(scope, receive, send)
