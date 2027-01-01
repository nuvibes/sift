# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

import pytest

from sift.slices.update_notify.service import (
    MAX_FEED_BYTES,
    NoReleaseList,
    Release,
    fetch_release,
)

NOTES = "Fixes a crash when a folder disappears mid-scan."

FEED = "https://releases.example/sift/latest"


class Recorded:
    def __init__(self) -> None:
        self.url: str = ""
        self.kwargs: dict[str, Any] = {}
        self.session_kwargs: dict[str, Any] = {}
        self.answer: dict[str, Any] = {}
        self.open: Any = None


class FakeResponse:
    PIECE = 3

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.content = self
        self._body = body

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        for at in range(0, len(self._body), self.PIECE):
            yield self._body[at : at + self.PIECE]

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class FakeSession:
    def __init__(self, recorded: Recorded, response: FakeResponse | Exception) -> None:
        self._recorded = recorded
        self._response = response

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self._recorded.url = url
        self._recorded.kwargs = kwargs
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recorded]:
    recorded = Recorded()
    holder: dict[str, FakeResponse | Exception] = {
        "response": FakeResponse(200, json.dumps({"tag_name": "v1.5.0", "body": NOTES}).encode())
    }

    @asynccontextmanager
    async def fake_session(**kwargs: Any) -> AsyncIterator[FakeSession]:
        recorded.session_kwargs = kwargs
        yield FakeSession(recorded, holder["response"])

    recorded.answer = holder
    recorded.open = fake_session
    yield recorded


async def test_a_published_release_is_read(wire: Recorded) -> None:
    assert await fetch_release(wire.open, FEED) == Release(version="v1.5.0", notes=NOTES)


async def test_the_release_page_is_kept_only_when_it_is_https(wire: Recorded) -> None:
    page = "https://releases.example/sift/tag/v1.5.0"
    for offered, kept in (
        (page, page),
        ("http://releases.example/sift/tag/v1.5.0", ""),
        ("javascript:alert(1)", ""),
        ("https://someone:secret@example.com/x", ""),
        ("https://" + "x" * 3000, ""),
        (42, ""),
    ):
        body = {"tag_name": "v1.5.0", "body": NOTES, "html_url": offered}
        wire.answer["response"] = FakeResponse(200, json.dumps(body).encode())
        found = await fetch_release(wire.open, FEED)
        assert found is not None
        assert found.page == kept, offered


async def test_no_feed_means_no_request_at_all(wire: Recorded) -> None:
    for nothing in (None, ""):
        with pytest.raises(NoReleaseList):
            await fetch_release(wire.open, nothing)
    assert wire.url == ""


def _never(**_: Any) -> Any:
    raise AssertionError("the wrong session was opened for this feed")


async def test_a_feed_given_as_a_literal_address_is_read_as_given_with_no_redirects(
    wire: Recorded,
) -> None:
    for feed in (
        "http://127.0.0.1:8123/latest",
        "http://[::1]:8123/latest",
        "http://192.168.1.20/latest",
    ):
        found = await fetch_release(_never, feed, open_direct=wire.open)
        assert found is not None and found.version == "v1.5.0", feed
        assert wire.url == feed
        assert wire.kwargs["allow_redirects"] is False


async def test_a_feed_given_by_name_goes_through_the_guard(wire: Recorded) -> None:
    found = await fetch_release(wire.open, FEED, open_direct=_never)
    assert found is not None and found.version == "v1.5.0"
    assert wire.kwargs["allow_redirects"] is True


async def test_the_request_carries_nothing_about_this_installation(wire: Recorded) -> None:
    await fetch_release(wire.open, FEED)

    parts = urlsplit(wire.url)
    assert wire.url == FEED
    assert parts.scheme == "https"
    assert parts.query == ""
    assert parts.fragment == ""

    assert "data" not in wire.kwargs
    assert "json" not in wire.kwargs
    assert "params" not in wire.kwargs

    sent = " ".join(f"{name}: {value}" for name, value in wire.kwargs["headers"].items()).lower()
    for leak in ("sift", "version", "install", "id", "assets", "library", "count"):
        assert leak not in sent


async def test_no_more_than_the_cap_is_read(wire: Recorded) -> None:
    huge = json.dumps({"tag_name": "v1.5.0", "body": "x" * (MAX_FEED_BYTES * 2)}).encode()
    wire.answer["response"] = FakeResponse(200, huge)

    assert await fetch_release(wire.open, FEED) is None


@pytest.mark.parametrize("status", [301, 400, 403, 404, 429, 500, 503])
async def test_a_reply_that_is_not_a_release_is_silence(wire: Recorded, status: int) -> None:
    wire.answer["response"] = FakeResponse(status, b"")

    assert await fetch_release(wire.open, FEED) is None


@pytest.mark.parametrize(
    "failure",
    [
        OSError("no route to host"),
        TimeoutError(),
        ValueError("something unexpected"),
        RuntimeError("something worse"),
    ],
)
async def test_any_failure_at_all_is_silence(wire: Recorded, failure: Exception) -> None:
    wire.answer["response"] = failure

    assert await fetch_release(wire.open, FEED) is None


async def test_the_request_goes_through_the_guard_that_refuses_private_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.download.sources import net
    from sift.slices.download.url_guard import address_is_public

    asked: list[str] = []
    real = address_is_public

    def spy(address: str) -> bool:
        asked.append(address)
        return real(address)

    monkeypatch.setattr(net, "address_is_public", spy)

    assert await fetch_release(net.guarded_session, "http://localhost:9/releases") is None
    # quirk: Windows resolves localhost to ::1 first, and Linux to 127.0.0.1 first
    assert {"127.0.0.1", "::1"} & set(asked), asked


async def test_a_literal_feed_is_read_through_a_plain_session_by_default() -> None:
    from aiohttp import web

    async def latest(_request: web.Request) -> web.Response:
        return web.json_response({"tag_name": "v1.5.0", "body": NOTES})

    app = web.Application()
    app.router.add_get("/latest", latest)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        port = runner.addresses[0][1]
        found = await fetch_release(_never, f"http://127.0.0.1:{port}/latest")
    finally:
        await runner.cleanup()

    assert found == Release(version="v1.5.0", notes=NOTES)
