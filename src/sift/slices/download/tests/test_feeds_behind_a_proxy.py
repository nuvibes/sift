# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sift's own two feeds, the update check and the download tools' release list, behind the
system's proxy: they go through it, the guard trusts that one proxy and no other address, the
address behind it is still held to public, and every other caller still refuses the proxy.

Everything answers on loopback: a stand-in proxy, and `feed.example` standing for a public host."""

from __future__ import annotations

import asyncio
import base64
import json
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from functools import partial
from typing import Any

import aiohttp
import pytest
from structlog.testing import capture_logs

from sift.kernel import public_net, system_proxy
from sift.kernel.public_net import ToolProxy, address_is_public, refusal_of
from sift.slices.download import tools, url_guard
from sift.slices.download.sources import net
from sift.slices.download.sources.net import GuardedResolver, feed_session, guarded_session
from sift.slices.download.url_guard import UrlRejected, check_url
from sift.slices.update_notify.service import UNREAD, UpdateService, fetch_release

FEED = "http://feed.example/latest"
PUBLISHED = json.dumps({"tag_name": "2026.12.01", "body": "Notes."}).encode()

#: Names as this machine's resolver answers them in these tests.
_NAMES = {
    "proxy.example": "127.0.0.1",
    "feed.example": "127.0.0.2",
    "inner.example": "127.0.0.1",
    "box.lan": "192.168.1.20",
}

_PROXY_NAMES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY", "REQUEST_METHOD")


def _answer(status: str, body: bytes = b"", extra: str = "") -> bytes:
    return (
        f"HTTP/1.1 {status}\r\n{extra}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode() + body


@dataclass
class StandIn:
    """A proxy on loopback: keeps every request line and header, answers what it is told."""

    port: int = 0
    seen: list[str] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    answer: bytes = _answer("200 OK", PUBLISHED, "Content-Type: application/json\r\n")

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        first, *lines = head.split("\r\n")
        self.seen.append(first)
        self.headers.append(
            {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines)}
        )
        writer.write(self.answer)
        await writer.drain()
        writer.close()


@dataclass
class FakeWindows:
    script: str | LookupError | None = field(default_factory=LookupError)
    by_hand: str | None = None

    def from_script(self, url: str) -> str | None:
        if isinstance(self.script, LookupError):
            raise self.script
        return self.script

    def set_by_hand(self, url: str) -> str | None:
        return self.by_hand


@pytest.fixture
def names(monkeypatch: pytest.MonkeyPatch) -> None:
    """This machine's resolver, for the names above; 127.0.0.2 stands for a public address."""

    def is_public(address: str) -> bool:
        return address == "127.0.0.2" or address_is_public(address)

    monkeypatch.setattr(net, "address_is_public", is_public)
    monkeypatch.setattr(public_net, "address_is_public", is_public)

    def resolve(host: str) -> list[str]:
        return [_NAMES.get(host, host)]

    monkeypatch.setattr(url_guard, "_resolve", resolve)
    real = socket.getaddrinfo

    async def getaddrinfo(_loop: object, host: str, port: int, **kwargs: Any) -> Any:
        return await asyncio.to_thread(real, _NAMES.get(host, host), port, **kwargs)

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)
    for name in _PROXY_NAMES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setattr(system_proxy, "WINDOWS", FakeWindows())


@pytest.fixture
async def proxy(names: None) -> AsyncIterator[StandIn]:
    stand_in = StandIn()
    server = await asyncio.start_server(stand_in.serve, "127.0.0.1", 0)
    stand_in.port = server.sockets[0].getsockname()[1]
    try:
        yield stand_in
    finally:
        server.close()


def _configure(monkeypatch: pytest.MonkeyPatch, source: str, address: str) -> None:
    """Set the system's proxy in one of the three places it can be set."""
    if source == "environment":
        monkeypatch.setenv("HTTP_PROXY", f"http://{address}")
    elif source == "script":
        monkeypatch.setattr(system_proxy, "WINDOWS", FakeWindows(script=address))
    else:
        monkeypatch.setattr(system_proxy, "WINDOWS", FakeWindows(by_hand=address))


async def _update_check(url: str = FEED) -> Any:
    return await fetch_release(partial(feed_session, "update_check", url), url)


async def _tools_feed(monkeypatch: pytest.MonkeyPatch, url: str = FEED) -> str | None:
    monkeypatch.setattr(tools, "YTDLP_RELEASE_FEED", url)
    return await tools.fetch_latest_ytdlp()


SOURCES = ["environment", "script", "windows"]


# --- (a) through the proxy, for each place it can be set ---------------------------------------


@pytest.mark.parametrize("source", SOURCES)
async def test_the_update_check_goes_through_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, source: str
) -> None:
    _configure(monkeypatch, source, f"proxy.example:{proxy.port}")
    found = await _update_check()
    assert found is not None and found.version == "2026.12.01"
    assert proxy.seen == [f"GET {FEED} HTTP/1.1"]


@pytest.mark.parametrize("source", SOURCES)
async def test_the_tools_feed_goes_through_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, source: str
) -> None:
    _configure(monkeypatch, source, f"proxy.example:{proxy.port}")
    assert await _tools_feed(monkeypatch) == "2026.12.01"
    assert proxy.seen == [f"GET {FEED} HTTP/1.1"]


# --- (b) the one proxy is trusted, no other private address -------------------------------------


@pytest.mark.parametrize("source", SOURCES)
async def test_a_private_address_behind_the_proxy_is_still_refused(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, source: str
) -> None:
    _configure(monkeypatch, source, f"proxy.example:{proxy.port}")
    inner = "http://inner.example/latest"
    assert await _update_check(inner) is None
    assert await _tools_feed(monkeypatch, inner) is None
    assert await _tools_feed(monkeypatch, "http://10.0.0.5/latest") is None
    assert proxy.seen == []


async def test_the_trusted_proxy_is_the_only_private_host_the_resolver_lets_through(
    names: None,
) -> None:
    trusting = GuardedResolver(trusted_proxy="proxy.example")
    assert (await trusting.resolve("proxy.example", 80))[0]["host"] == "127.0.0.1"
    for other in ("inner.example", "box.lan"):
        with pytest.raises(UrlRejected):
            await trusting.resolve(other, 80)
    with pytest.raises(UrlRejected):
        await GuardedResolver().resolve("proxy.example", 80)


# --- (c) every other caller of the guard refuses the configured proxy ----------------------------


async def _plain_session(target: str) -> int:
    async with guarded_session() as session, session.get(target) as answer:
        return answer.status


async def _tunnel_session(target: str, tunnel: str) -> None:
    async with guarded_session(proxy=tunnel) as session, session.get(target):
        pass


#: Every caller of the guard but the two feeds, by what it calls (see each module).
OTHER_CALLERS = [
    "site download (attempt.py)",
    "the downloader's own fetch (sources/downloader.py)",
    "a Site's page (sources/sites)",
    "a cover (art.py)",
    "the cookies Check (router_connections.py)",
    "a stash-box lookup (wiring/downloads.py)",
    "an AcoustID lookup (wiring/products.py)",
]


@pytest.mark.parametrize("caller", OTHER_CALLERS)
@pytest.mark.parametrize("source", SOURCES)
async def test_every_session_but_the_feeds_still_refuses_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, source: str, caller: str
) -> None:
    """Each of these opens `guarded_session` with no route or a tunnel's: never the system's."""
    _configure(monkeypatch, source, f"proxy.example:{proxy.port}")
    for target in (f"http://proxy.example:{proxy.port}/", f"http://127.0.0.1:{proxy.port}/"):
        with pytest.raises(UrlRejected):
            await _plain_session(target)
    # Not routed through it either: a public address goes direct, and the proxy hears nothing.
    direct = StandIn()
    server = await asyncio.start_server(direct.serve, "127.0.0.2", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        assert await _plain_session(f"http://feed.example:{port}/latest") == 200
    finally:
        server.close()
    assert direct.seen == ["GET /latest HTTP/1.1"]
    assert proxy.seen == [], caller


@pytest.mark.parametrize(
    "caller",
    ["the link check on submission (jobs.py)", "curl (sources/curl.py)", "the fetcher's hops"],
)
@pytest.mark.parametrize("source", SOURCES)
def test_every_address_check_still_refuses_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, names: None, source: str, caller: str
) -> None:
    _configure(monkeypatch, source, "proxy.example:3128")
    for here in (True, False):
        with pytest.raises(UrlRejected):
            check_url("http://127.0.0.1:3128/", here=here)
    with pytest.raises(UrlRejected):
        check_url("http://proxy.example:3128/", here=True)


@pytest.mark.parametrize("source", SOURCES)
def test_a_stash_box_endpoint_on_the_systems_proxy_is_refused(
    monkeypatch: pytest.MonkeyPatch, names: None, source: str
) -> None:
    _configure(monkeypatch, source, "127.0.0.1:3128")
    assert refusal_of("http://127.0.0.1:3128/graphql") == "private_address"


@pytest.mark.parametrize("source", SOURCES)
async def test_the_download_tools_proxy_refuses_the_systems_proxy(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, source: str
) -> None:
    _configure(monkeypatch, source, f"proxy.example:{proxy.port}")

    async def resolve(host: str, _port: int) -> list[str]:
        return [_NAMES.get(host, host)]

    gate = ToolProxy(resolve=resolve)
    try:
        address = gate.address_for()
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"http://proxy.example:{proxy.port}/", proxy=address) as answer,
        ):
            assert answer.status == 403
    finally:
        await asyncio.to_thread(gate.close)
    assert proxy.seen == []


# --- (d) the proxy's answer cannot send the feed somewhere private ------------------------------


@pytest.mark.parametrize(
    "location",
    ["http://127.0.0.1:{port}/latest", "http://10.0.0.5/latest", "http://inner.example/x"],
)
async def test_a_redirect_through_the_proxy_to_a_private_address_is_refused(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, location: str
) -> None:
    _configure(monkeypatch, "environment", f"proxy.example:{proxy.port}")
    proxy.answer = _answer("302 Found", extra=f"Location: {location.format(port=proxy.port)}\r\n")
    assert await _update_check() is None
    assert await _tools_feed(monkeypatch) is None
    assert proxy.seen == [f"GET {FEED} HTTP/1.1"] * 2


async def test_a_redirect_with_nowhere_to_go_is_no_answer(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn
) -> None:
    _configure(monkeypatch, "environment", f"proxy.example:{proxy.port}")
    proxy.answer = _answer("302 Found")
    assert await _update_check() is None
    assert proxy.seen == [f"GET {FEED} HTTP/1.1"]


# --- (e) a proxy that needs a sign-in ------------------------------------------------------------


async def test_a_proxy_that_wants_a_sign_in_is_named_and_the_password_is_never_logged(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn
) -> None:
    proxy.answer = _answer(
        "407 Proxy Authentication Required", extra='Proxy-Authenticate: Basic realm="x"\r\n'
    )
    _configure(monkeypatch, "environment", f"proxy.example:{proxy.port}")
    service = UpdateService(_NoSettings(), partial(_update_check))
    said = await service.check()
    assert said.startswith(
        f"{UNREAD}: the proxy the computer running Sift is set to use asks for a sign-in."
    )
    monkeypatch.setattr(tools, "YTDLP_RELEASE_FEED", FEED)
    with pytest.raises(system_proxy.ProxyTrouble) as raised:
        await tools.fetch_latest_ytdlp()
    assert raised.value.reason == "proxy_sign_in"

    # With the name and password in the address, as for the model downloads, they are sent.
    proxy.answer = StandIn.answer
    monkeypatch.setenv("HTTP_PROXY", f"http://{'someone:hidden-word'}@proxy.example:{proxy.port}")
    with capture_logs() as written:
        found = await _update_check()
        proxy.answer = _answer("407 Proxy Authentication Required")
        assert await service.check() != ""
    assert found is not None
    sent = base64.b64encode(b"someone:hidden-word").decode()
    assert proxy.headers[-2]["proxy-authorization"] == f"Basic {sent}"
    assert written and "hidden-word" not in repr(written)
    assert sent not in repr(written)


async def test_a_proxy_that_does_not_answer_is_named(
    monkeypatch: pytest.MonkeyPatch, names: None
) -> None:
    _configure(monkeypatch, "windows", "proxy.example:9")
    service = UpdateService(_NoSettings(), partial(_update_check))
    assert await service.check() == (
        f"{UNREAD}: the proxy the computer running Sift is set to use didn't answer. "
        "Check the proxy settings on the computer running Sift."
    )


@pytest.mark.parametrize(("status", "reason"), [("407", "proxy_sign_in"), ("403", "proxy_refused")])
async def test_a_secure_feed_the_proxy_will_not_tunnel_to_is_named(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn, status: str, reason: str
) -> None:
    _configure(monkeypatch, "script", f"proxy.example:{proxy.port}")
    proxy.answer = _answer(f"{status} No")
    monkeypatch.setattr(url_guard, "_resolve", lambda host: ["127.0.0.2"])
    with pytest.raises(system_proxy.ProxyTrouble) as raised:
        await _tools_feed(monkeypatch, "https://feed.example/latest")
    assert raised.value.reason == reason
    assert proxy.seen == ["CONNECT feed.example:443 HTTP/1.1"]


# --- (f) with no proxy set, exactly as before ----------------------------------------------------


async def test_with_no_proxy_set_the_feeds_open_exactly_the_guarded_session(
    monkeypatch: pytest.MonkeyPatch, names: None
) -> None:
    opened: list[dict[str, Any]] = []
    real = net.guarded_session

    def counted(**kwargs: Any) -> Any:
        opened.append(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(net, "guarded_session", counted)
    async with feed_session("tools_feed", FEED) as session:
        assert isinstance(session.connector._resolver, GuardedResolver)  # type: ignore[union-attr]
        assert session.connector._resolver._trusted is None  # type: ignore[union-attr]
        assert session._default_proxy is None
        assert session.trust_env is False
    assert opened == [{"proxy": None}]


class _NoSettings:
    async def get_app(self, key: str) -> Any:
        return ""

    async def apply(self, viewer: Any, updates: dict[str, Any]) -> None:
        return None


# --- who may ask for the system's proxy ----------------------------------------------------------


async def test_the_update_check_is_wired_to_its_feed_session(
    monkeypatch: pytest.MonkeyPatch, proxy: StandIn
) -> None:
    from types import SimpleNamespace
    from typing import cast

    from fastapi import FastAPI

    from sift.kernel.wiring import part_of_app
    from sift.slices import update_notify
    from sift.wiring import preferences
    from sift.wiring.built import Storage

    app = FastAPI()
    preferences.build_preferences(app, cast(Storage, SimpleNamespace(database=None)), FEED)
    _configure(monkeypatch, "windows", f"proxy.example:{proxy.port}")
    service = part_of_app(app, update_notify.SERVICE)
    assert await service._fetch() is not None
    assert proxy.seen == [f"GET {FEED} HTTP/1.1"]


def test_only_the_two_feeds_ask_for_the_systems_proxy() -> None:
    """The trust is granted in one place and reached from exactly two callers."""
    from pathlib import Path

    import sift

    root = Path(sift.__file__).parent
    asks: dict[str, list[str]] = {}
    for needle in ("feed_session", "system_proxy_for", "trusted_proxy="):
        asks[needle] = sorted(
            path.relative_to(root).as_posix()
            for path in root.rglob("*.py")
            if "tests" not in path.parts and needle in path.read_text(encoding="utf-8")
        )
    assert asks == {
        "feed_session": [
            "slices/download/sources/net.py",
            "slices/download/tools.py",
            "wiring/preferences.py",
        ],
        "system_proxy_for": ["kernel/system_proxy.py", "slices/download/sources/net.py"],
        "trusted_proxy=": ["slices/download/sources/net.py"],
    }
