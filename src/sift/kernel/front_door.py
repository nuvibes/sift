# SPDX-License-Identifier: AGPL-3.0-or-later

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

_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def host_from(said: str) -> str | None:
    host = re.sub(r"^https?://", "", said.strip().casefold()).split("/", 1)[0].rstrip(".")
    return host if _HOST.fullmatch(host) else None


def _header(headers: Mapping[str, str], name: str) -> str:
    return headers.get(name, "")


def _host_of(headers: Mapping[str, str]) -> str:
    return re.sub(r":\d+$", "", _header(headers, "host").strip().casefold())


def _hosts_named(headers: Mapping[str, str]) -> set[str]:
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


_OVERLAY = ipaddress.ip_network("100.64.0.0/10")


def _on_an_overlay(client: str) -> bool:
    return ipaddress.ip_address(client) in _OVERLAY


def _on_the_outside_listener(connection: HTTPConnection) -> bool:
    settings = part_or_none(connection, SETTINGS)
    server = connection.scope.get("server")
    if settings is None or not server:
        return False
    return bool(server[1] == settings.outside_listener_port)


def came_from_outside(connection: HTTPConnection) -> bool:
    if _on_the_outside_listener(connection):
        return True
    client = connection.client.host if connection.client is not None else None
    names = connection.headers.keys()
    if any(name.lower() in FORWARDING_HEADERS for name in names):
        return True
    door = part_or_none(connection, FRONT_DOOR)
    if door is not None and door.host and door.host in _hosts_named(connection.headers):
        return True
    if client is None or not _is_an_address(client):
        return False
    return not (reached_over_the_local_network(client, names) or _on_an_overlay(client))


def on_sifts_own_device(connection: HTTPConnection) -> bool:
    client = connection.client.host if connection.client is not None else None
    return not came_from_outside(connection) and is_local_request(client, connection.headers.keys())


_LOCAL_ENDINGS = (".local", ".lan", ".home", ".internal", ".localdomain", ".localhost", ".test")


def answers_to(host: str, public: str) -> bool:
    bare = host.strip("[]")
    return (
        host == public
        or "." not in host
        or _is_an_address(bare)
        or host.endswith((*_LOCAL_ENDINGS, ".home.arpa", ".ts.net"))
    )


class Reach(StrEnum):
    OPEN = "open"
    ASKS = "asks"
    HOME = "home"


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

_OPEN_WRITES = (
    "/api/artists",
    "/api/assets",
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

_ASKS_SHAPES = re.compile(
    r"/api/(assets/[^/]+ DELETE|assets/[^/]+/rename POST|folders/[^/]+ DELETE"
    r"|ledger/[^/]+/undo-all POST|ledger/[^/]+/undo-run POST)"
)

_ASKS_WRITES = (
    "/api/assets/delete",
    "/api/assets/move",
    "/api/auth/users",
    "/api/dedup/groups/confirm",
    "/api/organize/rename",
)


_OPEN_SHAPES = re.compile(r"/api/swap/requests(/[^/]+/withdraw)? POST")


def _under(path: str, roots: Iterable[str]) -> bool:
    return any(path == root or path.startswith(f"{root}/") for root in roots)


def reach_of(method: str, path: str) -> Reach:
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
    asked = dict(scope)
    routes = connection.app.router.routes
    return any(route.matches(asked)[0] is Match.FULL for route in routes)


def address_outside(connection: HTTPConnection) -> str:
    said = connection.client.host if connection.client is not None else ""
    if reached_over_the_local_network(said, ()):
        added = _header(connection.headers, "x-forwarded-for").rpartition(",")[2].strip()
        if _is_an_address(added):
            return added
    return said


@dataclass(slots=True)
class _Bucket:
    tokens: float
    at: float


class Pace:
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
        now = self._clock()
        bucket = self._by_caller.pop(caller, None) or _Bucket(float(self._burst), now)
        bucket.tokens = min(self._burst, bucket.tokens + (now - bucket.at) * self._rate)
        bucket.at = now
        waits = 0.0 if bucket.tokens >= 1 else (1 - bucket.tokens) / self._rate
        if waits == 0.0:
            bucket.tokens -= 1
        self._by_caller[caller] = bucket
        while len(self._by_caller) > self._max:
            del self._by_caller[next(iter(self._by_caller))]
        return waits


def pace_of(connection: HTTPConnection, part: Part[Pace], *, per_second: float, burst: int) -> Pace:
    pace = part_or_none(connection, part)
    if pace is None:
        pace = Pace(per_second=per_second, burst=burst)
        hold(connection, part, pace)
    return pace


def too_fast(pace: Pace, who: str) -> HTTPException | None:
    waits = pace.wait(who)
    if waits == 0:
        return None
    return HTTPException(429, TOO_FAST, headers={"retry-after": str(max(1, round(waits)))})


SIGN_IN_PER_SECOND, SIGN_IN_BURST = 0.2, 12
SIGN_IN_ALL_PER_SECOND, SIGN_IN_ALL_BURST = 2.0, 60
CALLER_PER_SECOND, CALLER_BURST = 60.0, 1_200
WRITES_PER_SECOND, WRITES_BURST = 5.0, 300
CALLER_OPEN = 96

_SIGN_IN = ("/api/auth/login", "/api/auth/invite", "/api/auth/password/check")

_CHECKS = ("/api/auth", "/api/vault/unlock")


@dataclass
class FrontDoor:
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
    _salt: bytes = field(default_factory=lambda: secrets.token_bytes(16))

    def caller(self, connection: HTTPConnection) -> str:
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

SHELL_ORIGIN = "sift-shell://app"


def sent_by_another_site(connection: HTTPConnection, scope: Scope) -> bool:
    # quirk: An app with no page of its own sends Origin null and no fetch headers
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


_KEEP_NOTHING = (
    (b"cdn-cache-control", b"no-store"),
    (b"cloudflare-cdn-cache-control", b"no-store"),
)


def _kept_by_no_proxy(send: Send) -> Send:

    async def told(message: Message) -> None:
        if message["type"] == "http.response.start":
            names = {name for name, _ in _KEEP_NOTHING}
            said = [pair for pair in message.get("headers", ()) if pair[0].lower() not in names]
            message = {**message, "headers": [*said, *_KEEP_NOTHING]}
        await send(message)

    return told


class Guard:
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
        # quirk: Starlette's route pattern also matches its path with a line break after it
        if any(character < " " for character in path) or (
            method not in SAFE_METHODS and not _a_route_takes(connection, scope)
        ):
            security_event("door.no_route", caller=caller)
            return _plain(403, NOT_OPEN)
        return None


def _wait(door: FrontDoor, caller: str, method: str, path: str) -> float:
    if _under(path, _SIGN_IN):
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
        await receive()
        await send({"type": "websocket.close", "code": 1008})
        return
    await answer(scope, receive, send)
