# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asking an address for a facial fingerprints file: https only, public only, every redirect looked
at, the answer capped in bytes and in time, and nothing about this library in the request.

The stand-in publisher is 127.0.0.2, treated as public here as the download tests treat it; every
other loopback address stays private. It speaks plain http, so the tests that reach it widen the
schemes; the test of http itself does not.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import aiohttp
import pytest

from sift.kernel import public_net
from sift.kernel.public_net import UrlRejected, address_is_public
from sift.slices.download.sources import net
from sift.slices.download.sources.net import DEFAULT_USER_AGENT, guarded_session
from sift.slices.download.url_guard import vet_url
from sift.slices.faces import subscription_fetch
from sift.slices.faces.subscription_fetch import Fetched, Refused, fetch

PUBLIC = "127.0.0.2"

Serve = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


@pytest.fixture
def stand_in_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    def is_public(address: str) -> bool:
        return address == PUBLIC or address_is_public(address)

    monkeypatch.setattr(net, "address_is_public", is_public)
    monkeypatch.setattr(public_net, "address_is_public", is_public)
    monkeypatch.setattr(subscription_fetch, "SCHEMES", frozenset({"http", "https"}))


@asynccontextmanager
async def _direct(url: str) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
    async with guarded_session() as session:
        yield session, None


async def _vet(url: str, here: bool) -> None:
    await vet_url(url, here=here)


async def _ask(url: str, *, etag: str | None = None, modified: str | None = None) -> Fetched | None:
    return await fetch(url, etag=etag, modified=modified, opener=_direct, vet=_vet)


@asynccontextmanager
async def _server(host: str, serve: Serve) -> AsyncIterator[int]:
    server = await asyncio.start_server(serve, host, 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()


def _answering(answer: bytes, seen: list[bytes]) -> Serve:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        seen.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(answer)
        await writer.drain()
        writer.close()

    return serve


_FILE = b'HTTP/1.1 200 OK\r\nContent-Length: 4\r\nETag: "v2"\r\nLast-Modified: Sun, 20 Dec 2026 10:00:00 GMT\r\n\r\nzip!'


async def test_an_http_address_is_refused_before_anything_is_asked() -> None:
    seen: list[bytes] = []
    async with _server("127.0.0.1", _answering(_FILE, seen)) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://127.0.0.1:{port}/faces.zip")
    assert str(refused.value) == subscription_fetch.NOT_HTTPS
    assert seen == []


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_private_address_is_refused_and_never_asked() -> None:
    seen: list[bytes] = []
    async with _server("127.0.0.1", _answering(_FILE, seen)) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://127.0.0.1:{port}/faces.zip")
    assert str(refused.value) == subscription_fetch.PRIVATE
    assert seen == []


async def test_a_name_that_does_not_exist_is_not_called_private() -> None:
    async def unknown(url: str, here: bool) -> None:
        raise UrlRejected("Sift couldn't find that address.", reason="unresolvable")

    with pytest.raises(Refused) as refused:
        await fetch(
            "https://faces.example/f.zip", etag=None, modified=None, opener=_direct, vet=unknown
        )
    assert (str(refused.value), refused.value.reason) == (subscription_fetch.UNREACHED, "unreached")


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_redirect_to_a_private_address_is_refused_and_never_followed() -> None:
    private_seen: list[bytes] = []
    public_seen: list[bytes] = []
    async with _server("127.0.0.1", _answering(_FILE, private_seen)) as private_port:
        sent = (
            f"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1:{private_port}/x.zip\r\n"
            "Content-Length: 0\r\n\r\n"
        ).encode()
        async with _server(PUBLIC, _answering(sent, public_seen)) as port:
            with pytest.raises(Refused) as refused:
                await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert str(refused.value) == subscription_fetch.PRIVATE
    assert len(public_seen) == 1
    assert private_seen == []


@asynccontextmanager
async def _plain(url: str) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
    """A session with no guard of its own, so what refuses is the vetting of each hop."""
    async with aiohttp.ClientSession() as session:
        yield session, None


@pytest.mark.usefixtures("stand_in_is_public")
async def test_the_plain_session_never_reaches_a_private_address_or_a_redirect_to_one() -> None:
    private_seen: list[bytes] = []
    async with _server("127.0.0.1", _answering(_FILE, private_seen)) as private_port:
        private = f"http://127.0.0.1:{private_port}/x.zip"
        sent = f"HTTP/1.1 302 Found\r\nLocation: {private}\r\nContent-Length: 0\r\n\r\n"
        async with _server(PUBLIC, _answering(sent.encode(), [])) as port:
            for address in (private, f"http://{PUBLIC}:{port}/faces.zip"):
                with pytest.raises(Refused) as refused:
                    await fetch(address, etag=None, modified=None, opener=_plain, vet=_vet)
                assert str(refused.value) == subscription_fetch.PRIVATE
    assert private_seen == []


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_public_redirect_is_followed_and_the_file_read() -> None:
    seen: list[bytes] = []
    async with _server(PUBLIC, _answering(_FILE, seen)) as file_port:
        sent = (
            f"HTTP/1.1 301 Moved\r\nLocation: http://{PUBLIC}:{file_port}/v2.zip\r\n"
            "Content-Length: 0\r\n\r\n"
        ).encode()
        async with _server(PUBLIC, _answering(sent, [])) as port:
            fetched = await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert fetched == Fetched(raw=b"zip!", etag='"v2"', modified="Sun, 20 Dec 2026 10:00:00 GMT")
    assert seen[0].split(b"\r\n", 1)[0] == b"GET /v2.zip HTTP/1.1"


@pytest.mark.usefixtures("stand_in_is_public")
async def test_the_request_carries_the_address_and_the_session_s_headers_and_nothing_else() -> None:
    """The request line is the address as given; the headers are the session's own and the two
    that ask whether the file changed. Nothing is built from this library."""
    seen: list[bytes] = []
    async with _server(PUBLIC, _answering(_FILE, seen)) as port:
        await _ask(
            f"http://{PUBLIC}:{port}/pub/faces.zip",
            etag='"v1"',
            modified="Sat, 19 Dec 2026 10:00:00 GMT",
        )
    lines = seen[0].decode("ascii").split("\r\n")
    assert lines[0] == "GET /pub/faces.zip HTTP/1.1"
    headers = dict(line.split(": ", 1) for line in lines[1:] if line)
    assert set(headers) == {
        "Host",
        "User-Agent",
        "Accept",
        "Accept-Encoding",
        "If-None-Match",
        "If-Modified-Since",
    }
    assert headers["Host"] == f"{PUBLIC}:{port}"
    assert headers["User-Agent"] == DEFAULT_USER_AGENT
    assert headers["Accept"] == "*/*"
    assert headers["If-None-Match"] == '"v1"'
    assert headers["If-Modified-Since"] == "Sat, 19 Dec 2026 10:00:00 GMT"


@pytest.mark.usefixtures("stand_in_is_public")
async def test_an_unchanged_file_is_one_small_answer() -> None:
    seen: list[bytes] = []
    answer = b"HTTP/1.1 304 Not Modified\r\nContent-Length: 0\r\n\r\n"
    async with _server(PUBLIC, _answering(answer, seen)) as port:
        assert await _ask(f"http://{PUBLIC}:{port}/faces.zip", etag='"v1"') is None
    assert len(seen) == 1


@pytest.mark.usefixtures("stand_in_is_public")
async def test_an_error_answer_is_said_with_its_number() -> None:
    answer = b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"
    async with _server(PUBLIC, _answering(answer, [])) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert str(refused.value) == subscription_fetch.answered(404)


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_body_past_the_cap_is_stopped_there_never_read_whole(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No length is declared, and the stand-in would send 64 MB: reading stops one chunk past
    the cap."""
    monkeypatch.setattr(subscription_fetch, "MOST_BYTES", 1024 * 1024)
    sent: list[int] = [0]

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        try:
            for _ in range(256):
                writer.write(b"x" * 256 * 1024)
                await writer.drain()
                sent[0] += 256 * 1024
        except (ConnectionError, OSError):
            pass
        writer.close()

    async with _server(PUBLIC, serve) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert refused.value.reason == "too_large"
    assert 1024 * 1024 < refused.value.read <= 1024 * 1024 + subscription_fetch._CHUNK
    assert sent[0] < 64 * 1024 * 1024


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_declared_length_past_the_cap_reads_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(subscription_fetch, "MOST_BYTES", 10)
    answer = b"HTTP/1.1 200 OK\r\nContent-Length: 11\r\n\r\nxxxxxxxxxxx"
    async with _server(PUBLIC, _answering(answer, [])) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert (refused.value.reason, refused.value.read) == ("too_large", 0)


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_body_slower_than_the_time_cap_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subscription_fetch, "MOST_SECONDS", 0.5)

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\nx")
        await writer.drain()
        await asyncio.sleep(5)
        writer.close()

    async with _server(PUBLIC, serve) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert str(refused.value) == subscription_fetch.TOO_SLOW


async def test_a_way_out_that_cannot_be_taken_refuses_rather_than_going_direct() -> None:
    @asynccontextmanager
    async def tunnel_down(url: str) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
        async with guarded_session(proxy="http://127.0.0.1:9") as session:
            if url:
                raise LookupError("that tunnel is not running")
            yield session, None

    with pytest.raises(Refused) as refused:
        await fetch(
            "https://faces.example/f.zip", etag=None, modified=None, opener=tunnel_down, vet=_vet
        )
    assert str(refused.value) == subscription_fetch.NO_ROUTE


def test_the_address_s_host_is_all_that_is_kept_in_the_clear() -> None:
    assert subscription_fetch.host_of("https://Faces.Example/p/f.zip?token=abc") == "faces.example"
    assert subscription_fetch.refusal_of_address("ftp://faces.example/f.zip") == (
        subscription_fetch.NOT_HTTPS
    )
    assert subscription_fetch.refusal_of_address("https:///f.zip") == subscription_fetch.NO_HOST
    assert subscription_fetch.refusal_of_address("https://faces.example/f.zip") is None


def test_an_address_nothing_can_read_has_no_host_and_is_refused() -> None:
    unreadable = "https://[::1/f.zip"
    assert subscription_fetch.host_of(unreadable) == ""
    assert subscription_fetch.refusal_of_address(unreadable) == subscription_fetch.NO_HOST


@pytest.mark.usefixtures("stand_in_is_public")
async def test_a_redirect_that_names_nowhere_is_said_as_the_error_it_is() -> None:
    answer = b"HTTP/1.1 302 Found\r\nContent-Length: 0\r\n\r\n"
    async with _server(PUBLIC, _answering(answer, [])) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert (str(refused.value), refused.value.reason) == (
        subscription_fetch.answered(302),
        "status",
    )


@pytest.mark.usefixtures("stand_in_is_public")
async def test_an_address_that_only_redirects_is_given_up_after_the_last_hop() -> None:
    seen: list[bytes] = []
    answer = b"HTTP/1.1 302 Found\r\nLocation: /faces.zip\r\nContent-Length: 0\r\n\r\n"
    async with _server(PUBLIC, _answering(answer, seen)) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert (str(refused.value), refused.value.reason) == (
        subscription_fetch.TOO_MANY_HOPS,
        "too_many_redirects",
    )
    assert len(seen) == subscription_fetch.MOST_HOPS + 1


@pytest.mark.usefixtures("stand_in_is_public")
async def test_an_address_that_turned_private_after_the_vetting_is_refused_on_connecting() -> None:
    """A name can answer a public address when it is vetted and a private one when it is asked."""

    async def looked_public(url: str, here: bool) -> None:
        return None

    seen: list[bytes] = []
    async with _server("127.0.0.1", _answering(_FILE, seen)) as port:
        with pytest.raises(Refused) as refused:
            await fetch(
                f"http://127.0.0.1:{port}/faces.zip",
                etag=None,
                modified=None,
                opener=_direct,
                vet=looked_public,
            )
    assert (str(refused.value), refused.value.reason) == (
        subscription_fetch.PRIVATE,
        "private_address",
    )
    assert seen == []


@pytest.mark.usefixtures("stand_in_is_public")
async def test_an_address_nothing_answers_at_is_said_as_not_reached() -> None:
    async def hangs_up(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readuntil(b"\r\n\r\n")
        writer.close()

    async with _server(PUBLIC, hangs_up) as port:
        with pytest.raises(Refused) as refused:
            await _ask(f"http://{PUBLIC}:{port}/faces.zip")
    assert (str(refused.value), refused.value.reason) == (subscription_fetch.UNREACHED, "unreached")


async def test_a_name_that_cannot_be_looked_up_now_is_said_as_not_reached() -> None:
    async def no_network(url: str, here: bool) -> None:
        raise OSError("the resolver is not answering")

    with pytest.raises(Refused) as refused:
        await fetch(
            "https://faces.example/f.zip", etag=None, modified=None, opener=_direct, vet=no_network
        )
    assert (str(refused.value), refused.value.reason) == (subscription_fetch.UNREACHED, "unreached")
