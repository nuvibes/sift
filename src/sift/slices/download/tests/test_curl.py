# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from typing import Any

import pytest
from curl_cffi import CurlOpt

from sift.kernel import public_net
from sift.slices.download.sources import curl
from sift.slices.download.sources.curl import Fetched, guarded_get, guarded_post
from sift.slices.download.sources.errors import DownloadError
from sift.slices.download.url_guard import UrlRejected


class _FakeResponse:
    def __init__(self, status_code: int, headers: dict[str, str], text: str) -> None:
        self.status_code = status_code
        self.headers = headers
        self._body = text.encode("utf-8")

    async def aiter_content(self) -> AsyncIterator[bytes]:
        half = len(self._body) // 2
        yield self._body[:half]
        yield self._body[half:]


class _FakeSession:
    def __init__(
        self,
        response: _FakeResponse,
        calls: list[dict[str, Any]],
        session_kwargs: dict[str, Any],
    ) -> None:
        self._response = response
        self._calls = calls
        self._session_kwargs = session_kwargs

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self._calls.append({"url": url, **kwargs})
        return self._response

    async def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self._calls.append({"url": url, "method": "POST", **kwargs})
        return self._response


def _fake_session_factory(
    response: _FakeResponse, calls: list[dict[str, Any]], session_kwargs: list[dict[str, Any]]
) -> Any:
    def factory(**kwargs: Any) -> _FakeSession:
        session_kwargs.append(kwargs)
        return _FakeSession(response, calls, kwargs)

    return factory


async def test_it_vets_then_requests_as_an_impersonated_browser_without_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    calls: list[dict[str, Any]] = []
    session_kwargs: list[dict[str, Any]] = []
    response = _FakeResponse(200, {"Content-Type": "application/json"}, '{"ok":1}')
    monkeypatch.setattr(
        curl, "AsyncSession", _fake_session_factory(response, calls, session_kwargs)
    )

    fetched = await guarded_get(
        "https://api.example/x", params={"a": "b"}, headers={"Accept": "application/json"}
    )

    assert isinstance(fetched, Fetched)
    assert (fetched.status_code, fetched.text) == (200, '{"ok":1}')
    assert fetched.headers == {"Content-Type": "application/json"}
    call = calls[0]
    assert call["url"] == "https://api.example/x"
    assert call["params"] == {"a": "b"}
    assert call["impersonate"] == "chrome"
    assert call["allow_redirects"] is False
    assert call["headers"]["Accept"] == "application/json"
    assert "User-Agent" in call["headers"]
    assert session_kwargs[0]["cookies"] is None


async def test_it_can_omit_the_user_agent_for_apis_that_reject_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        curl, "AsyncSession", _fake_session_factory(_FakeResponse(200, {}, "{}"), calls, [])
    )

    await guarded_get("https://api.example/x", user_agent=None)

    assert "User-Agent" not in calls[0]["headers"]


async def test_it_can_carry_a_saved_login_and_never_follows_a_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    calls: list[dict[str, Any]] = []
    session_kwargs: list[dict[str, Any]] = []
    monkeypatch.setattr(
        curl,
        "AsyncSession",
        _fake_session_factory(_FakeResponse(200, {}, "{}"), calls, session_kwargs),
    )

    await guarded_get("https://www.reddit.com/r/x.json", cookies={"session": "TOKEN"})

    assert session_kwargs[0]["cookies"] == {"session": "TOKEN"}
    assert calls[0]["allow_redirects"] is False


async def test_it_posts_a_form_body_after_vetting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        curl, "AsyncSession", _fake_session_factory(_FakeResponse(200, {}, "ok"), calls, [])
    )

    fetched = await guarded_post(
        "https://api.example/media",
        data={"url": "https://post"},
        headers={"Origin": "https://api.example"},
    )

    assert fetched.text == "ok"
    call = calls[0]
    assert call["method"] == "POST"
    assert call["data"] == {"url": "https://post"}
    assert call["impersonate"] == "chrome"
    assert call["allow_redirects"] is False
    assert call["headers"]["Origin"] == "https://api.example"


async def test_it_refuses_a_private_address_before_building_a_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs: Any) -> _FakeSession:
        raise AssertionError("a session must not be built for a refused address")

    monkeypatch.setattr(curl, "AsyncSession", _fail)

    with pytest.raises(UrlRejected):
        await guarded_get("http://127.0.0.1/x")


async def test_post_refuses_a_private_address_before_building_a_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _fail(**_kwargs: Any) -> _FakeSession:
        raise AssertionError("a session must not be built for a refused address")

    monkeypatch.setattr(curl, "AsyncSession", _fail)

    with pytest.raises(UrlRejected):
        await guarded_post("http://169.254.169.254/latest", data={"x": "y"})


async def test_an_oversized_response_body_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    monkeypatch.setattr(curl, "_MAX_BODY_BYTES", 4)
    monkeypatch.setattr(
        curl,
        "AsyncSession",
        _fake_session_factory(_FakeResponse(200, {}, "a body well past four bytes"), [], []),
    )

    with pytest.raises(DownloadError, match="too large for Sift to read"):
        await guarded_get("https://api.example/x")


class _NoAnswerThenOk:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.asks = 0
        self.timeouts: list[float] = []

    def __call__(self, **_kwargs: Any) -> Any:
        outer = self

        class _Session:
            async def __aenter__(self) -> _Session:
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

            async def get(self, _url: str, **kwargs: Any) -> _FakeResponse:
                outer.asks += 1
                outer.timeouts.append(kwargs["timeout"])
                if outer.asks <= outer.failures:
                    from curl_cffi.requests.exceptions import ConnectionError as NoConnection

                    raise NoConnection("no route")
                return _FakeResponse(200, {}, "{}")

        return _Session()


def _policy(*, retries: int, timeout: float) -> Any:
    from dataclasses import replace

    from sift.slices.download.sources.tuning import PACING, POLICY

    return replace(
        POLICY,
        pacing=replace(
            PACING, retries=retries, timeout_seconds=timeout, seconds_between_requests=0
        ),
    )


async def test_a_downloads_lookup_is_asked_again_when_nothing_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    sessions = _NoAnswerThenOk(failures=2)
    monkeypatch.setattr(curl, "AsyncSession", sessions)

    fetched = await guarded_get("https://api.example/x", policy=_policy(retries=2, timeout=90))

    assert fetched.status_code == 200
    assert sessions.asks == 3
    assert sessions.timeouts == [90, 90, 90]
    assert curl.budget(30.0, _policy(retries=0, timeout=5)) == 30.0


async def test_a_lookup_with_no_retries_left_or_no_policy_is_asked_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from curl_cffi.requests.exceptions import ConnectionError as NoConnection

    monkeypatch.setattr(curl, "check_url", lambda _url, **_k: None)
    for policy in (None, _policy(retries=1, timeout=30)):
        sessions = _NoAnswerThenOk(failures=5)
        monkeypatch.setattr(curl, "AsyncSession", sessions)
        with pytest.raises(NoConnection):
            await guarded_get("https://api.example/x", policy=policy)
        assert sessions.asks == (1 if policy is None else 2)


async def _counting_server(host: str, port: int) -> tuple[asyncio.Server, list[str]]:
    seen: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head.split(b"\r\n", 1)[0].decode())
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    return await asyncio.start_server(serve, host, port), seen


async def test_a_name_that_answers_differently_the_second_time_reaches_only_the_checked_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private, private_seen = await _counting_server("127.0.0.1", 0)
    port = private.sockets[0].getsockname()[1]
    checked, checked_seen = await _counting_server("127.0.0.2", port)
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_a, **_k: [(socket.AF_INET, 0, 0, "", ("127.0.0.2", 0))]
    )
    monkeypatch.setattr(public_net, "address_is_public", lambda address: address == "127.0.0.2")
    try:
        fetched = await guarded_get(f"http://localhost:{port}/x", time_limit=10.0)
    finally:
        private.close()
        checked.close()

    assert fetched.status_code == 200
    assert private_seen == []
    assert checked_seen == ["GET /x HTTP/1.1"]


def test_the_pin_names_the_host_its_port_and_every_checked_address() -> None:
    assert curl.pinned("https://media.example/x", ("93.184.216.34", "2606:2800:220:1::1")) == {
        CurlOpt.RESOLVE: ["media.example:443:93.184.216.34,[2606:2800:220:1::1]"]
    }
    assert curl.pinned("http://media.example:8080/x", ("93.184.216.34",)) == {
        CurlOpt.RESOLVE: ["media.example:8080:93.184.216.34"]
    }
    assert curl.pinned("https://media.example/x", ()) == {}
    assert curl.pinned("https://93.184.216.34/x", ("93.184.216.34",)) == {}


async def test_a_get_and_a_post_both_hold_curl_to_what_was_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_a, **_k: [(socket.AF_INET, 0, 0, "", ("93.184.216.34", 0))]
    )
    session_kwargs: list[dict[str, Any]] = []
    monkeypatch.setattr(
        curl,
        "AsyncSession",
        _fake_session_factory(_FakeResponse(200, {}, "ok"), [], session_kwargs),
    )

    await guarded_get("https://api.example/x")
    await guarded_post("https://api.example/x", data={"a": "b"})
    await guarded_get("https://api.example/x", proxy="http://127.0.0.1:9")

    held = {CurlOpt.RESOLVE: ["api.example:443:93.184.216.34"]}
    assert [kwargs["curl_options"] for kwargs in session_kwargs] == [held, held, {}]
