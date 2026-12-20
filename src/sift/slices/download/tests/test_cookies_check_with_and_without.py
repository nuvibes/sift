# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cookies Check against a stand-in Site with a wall: the front page asked with the cookies
and without them, signed in only when the first is let in and the second is not.

The Site answers on 127.0.0.2, which these tests alone count as public; the guard is unchanged."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from aiohttp import web
from fastapi import HTTPException
from structlog.testing import capture_logs

from sift.kernel.public_net import address_is_public
from sift.kernel.tunnels import TunnelError
from sift.slices.download.sources import net
from sift.slices.download.tests.api_support import _Direct, download_api

GOOD = "sessionid=kept-secret"
STALE = "sessionid=stale"
#: Only on the signed-in page, so a log that carried the page would carry it.
PAGE = "Welcome back, Someone Somewhere"

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


@pytest.fixture(autouse=True)
def stand_in_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        net,
        "address_is_public",
        lambda address: address == "127.0.0.2" or address_is_public(address),
    )
    real = socket.getaddrinfo

    async def getaddrinfo(_loop: object, host: str, port: int, **kwargs: Any) -> Any:
        known = host in ("site.example", "www.site.example", "other.example")
        return await asyncio.to_thread(real, "127.0.0.2" if known else host, port, **kwargs)

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", getaddrinfo)


class Site:
    """A stand-in Site on 127.0.0.2: keeps what each request carried."""

    def __init__(self) -> None:
        self.heard: list[tuple[str, str, str]] = []
        self.port = 0

    def record(self, request: web.Request) -> str:
        cookie = request.headers.get("Cookie", "")
        self.heard.append((request.host.split(":")[0], request.path, cookie))
        return cookie

    def address(self, path: str = "/", host: str = "site.example") -> str:
        return f"http://{host}:{self.port}{path}"


@pytest.fixture
async def standing() -> AsyncIterator[Callable[[Handler], Awaitable[Site]]]:
    runners: list[web.AppRunner] = []

    async def stand(handler: Handler) -> Site:
        app = web.Application()
        app.router.add_route("GET", "/{tail:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.2", 0)
        await site.start()
        runners.append(runner)
        return site_of(runner)

    def site_of(runner: web.AppRunner) -> Site:
        found = Site()
        found.port = runner.addresses[0][1]
        return found

    yield stand
    for runner in runners:
        await runner.cleanup()


async def _ask(site: Site, header: str = GOOD, router_: Any = None) -> str | None:
    hosts = ("site.example",)
    said: str | None = await download_api._signed_in(
        router_ or _Direct(), site.address(), header, hosts
    )
    return said


def _walled(site_box: list[Site], refuse: Callable[[Site], web.StreamResponse]) -> Handler:
    """A front page shown only to the good cookies; `refuse` answers everybody else."""

    async def handle(request: web.Request) -> web.StreamResponse:
        site = site_box[0]
        cookie = site.record(request)
        if request.path == "/login":
            return web.Response(text="Sign in")
        return web.Response(text=PAGE) if cookie == GOOD else refuse(site)

    return handle


async def _stand_walled(
    standing: Callable[[Handler], Awaitable[Site]], refuse: Callable[[Site], web.StreamResponse]
) -> Site:
    box: list[Site] = []
    site = await standing(_walled(box, refuse))
    box.append(site)
    return site


def _found(location: str) -> web.StreamResponse:
    return web.Response(status=302, headers={"Location": location})


def _to_sign_in(site: Site) -> web.StreamResponse:
    return _found(site.address("/login"))


def _forbidden(_site: Site) -> web.StreamResponse:
    return web.Response(status=403)


@pytest.mark.parametrize("refuse", [_to_sign_in, _forbidden], ids=["sent-to-sign-in", "403"])
async def test_let_in_with_the_cookies_and_kept_out_without_them_is_signed_in(
    standing: Callable[[Handler], Awaitable[Site]], refuse: Callable[[Site], web.StreamResponse]
) -> None:
    site = await _stand_walled(standing, refuse)
    assert await _ask(site) == "signed_in"
    assert site.heard[0] == ("site.example", "/", GOOD)
    assert site.heard[1] == ("site.example", "/", "")


async def test_what_the_site_sets_on_the_first_visit_is_not_carried_into_the_second(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    """A Site that renews its sign-in on every visit: carried over, the visit without the cookies
    would be signed in too, and real cookies would read as proving nothing."""

    async def renews(request: web.Request) -> web.StreamResponse:
        cookie = site.record(request)
        if GOOD not in cookie:
            return web.Response(status=403)
        answer = web.Response(text=PAGE)
        answer.headers["Set-Cookie"] = f"{GOOD}; Path=/"
        return answer

    site = await standing(renews)
    assert await _ask(site) == "signed_in"
    assert site.heard[1] == ("site.example", "/", "")


async def test_a_page_open_to_everyone_cannot_tell(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    """A Site whose wall is on a post, not its front page: both visits are let in."""

    async def open_to_all(request: web.Request) -> web.StreamResponse:
        site.record(request)
        return web.Response(text="Front page")

    site = await standing(open_to_all)
    assert await _ask(site) == "same"


async def test_cookies_that_do_not_let_sift_in_are_refused(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    site = await _stand_walled(standing, _forbidden)
    assert await _ask(site, STALE) == "refused"
    assert [cookie for _host, _path, cookie in site.heard] == [STALE, ""]


async def test_both_sent_to_one_other_page_cannot_tell(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    """A wall that redirects and a page that moved for everyone look alike: no verdict."""
    site = await _stand_walled(standing, _to_sign_in)
    assert await _ask(site, STALE) == "same"


async def test_a_site_that_cannot_be_reached_is_no_verdict() -> None:
    gone = Site()
    gone.port = 9
    assert await _ask(gone) is None


async def test_any_other_answer_is_unclear(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    async def failing(request: web.Request) -> web.StreamResponse:
        site.record(request)
        return web.Response(status=503)

    site = await standing(failing)
    assert await _ask(site) == "unclear"


async def test_the_cookies_go_to_the_sites_own_hosts_and_never_on_to_another(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    async def sends_on(request: web.Request) -> web.StreamResponse:
        site.record(request)
        if request.host.startswith("site.example"):
            return _found(site.address("/", host="www.site.example"))
        if request.host.startswith("www.site.example"):
            return _found(site.address("/elsewhere", host="other.example"))
        return web.Response(text="Another host")

    site = await standing(sends_on)
    assert await _ask(site) == "same"
    assert site.heard[:3] == [
        ("site.example", "/", GOOD),
        ("www.site.example", "/", GOOD),
        ("other.example", "/elsewhere", ""),
    ]


async def test_nothing_of_the_cookies_or_the_page_is_written_to_the_log(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    site = await _stand_walled(standing, _to_sign_in)
    with capture_logs() as written:
        assert await _ask(site) == "signed_in"
        gone = Site()
        gone.port = 9
        assert await _ask(gone) is None
    said = repr(written)
    assert written, "the unreachable visit is logged"
    for secret in ("kept-secret", "sessionid", PAGE, "site.example"):
        assert secret not in said


async def test_a_check_through_a_tunnel_that_is_down_is_refused_by_the_tunnels_name(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    """Asking the Site directly instead would be the leak the route exists to prevent."""

    class _DownTunnel(_Direct):
        async def __aenter__(self) -> str | None:
            raise TunnelError("Sweden is not connected.")

    site = await _stand_walled(standing, _forbidden)
    with pytest.raises(HTTPException) as refused:
        await _ask(site, router_=_DownTunnel())
    assert refused.value.status_code == 400
    assert refused.value.detail == "Sweden is not connected."
    assert site.heard == []


async def test_a_redirect_that_never_ends_is_unclear(
    standing: Callable[[Handler], Awaitable[Site]],
) -> None:
    async def round_and_round(request: web.Request) -> web.StreamResponse:
        site.record(request)
        return _found(site.address(f"/again{len(site.heard)}"))

    site = await standing(round_and_round)
    assert await _ask(site) == "unclear"
