# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from sift.kernel.http import (
    SECURE_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    chunk_bytes,
    is_https,
    is_local_request,
    origin_is_allowed,
    reached_over_the_local_network,
    read_capped,
    session_token_in,
)

pytestmark = [pytest.mark.unit, pytest.mark.anyio]


@pytest.mark.parametrize(
    ("scheme", "forwarded", "expected"),
    [
        ("https", "", True),
        ("http", "", False),
        ("http", "https", True),
        ("http", "http", False),
        ("http", "https,http", True),
        ("http", " HTTPS ", True),
        ("http", "http,https", False),
    ],
)
def test_is_https(scheme: str, forwarded: str, expected: bool) -> None:
    assert is_https(scheme, forwarded) is expected


@pytest.mark.parametrize(
    ("cookies", "token"),
    [
        ({SESSION_COOKIE_NAME: "home"}, "home"),
        ({SECURE_SESSION_COOKIE_NAME: "outside"}, "outside"),
        ({SESSION_COOKIE_NAME: "planted", SECURE_SESSION_COOKIE_NAME: "outside"}, "outside"),
        ({SESSION_COOKIE_NAME: ""}, None),
        ({"theme": "dark"}, None),
    ],
)
def test_a_planted_cookie_never_stands_in_for_the_https_session(
    cookies: dict[str, str], token: str | None
) -> None:
    assert session_token_in(cookies) == token


class _Body:
    def __init__(self, *chunks: bytes) -> None:
        self._chunks = chunks
        self.taken = 0

    async def iter_chunked(self, size: int) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.taken += 1
            yield chunk


async def test_a_body_longer_than_one_read_comes_back_whole() -> None:
    body = _Body(b"first", b"second", b"third")

    assert await read_capped(body, 100) == b"firstsecondthird"


async def test_reading_stops_at_the_cap_rather_than_at_whatever_arrives() -> None:
    body = _Body(b"a" * 10, b"b" * 10, b"c" * 10)

    assert await read_capped(body, 15) == b"a" * 10 + b"b" * 5


async def test_reading_stops_taking_chunks_once_the_cap_is_reached() -> None:
    body = _Body(b"a" * 10, b"b" * 10, b"c" * 10)

    await read_capped(body, 15)

    assert body.taken == 2


async def test_a_body_that_ends_early_is_what_there_was() -> None:
    body = _Body(b"short")

    assert await read_capped(body, 1000) == b"short"


async def test_a_body_with_nothing_in_it_is_nothing_rather_than_an_error() -> None:
    assert await read_capped(_Body(), 1000) == b""


async def test_exactly_the_cap_and_one_over_it_are_told_apart() -> None:
    at_the_cap = await read_capped(_Body(b"a" * 10), 11)
    over_it = await read_capped(_Body(b"a" * 11), 11)

    assert len(at_the_cap) == 10
    assert len(over_it) == 11


def test_how_much_one_read_takes_is_readable_without_reaching_for_a_private_name() -> None:
    assert chunk_bytes() > 0


@pytest.mark.parametrize(
    ("client_host", "headers", "expected"),
    [
        pytest.param("127.0.0.1", [], True, id="loopback_v4"),
        pytest.param("::1", ["host"], True, id="loopback_v6"),
        pytest.param("localhost", [], True, id="by_name"),
        pytest.param("192.168.1.41", [], False, id="another_machine"),
        pytest.param(None, [], False, id="no_client_at_all"),
        pytest.param("127.0.0.1", ["X-Forwarded-For"], False, id="loopback_behind_a_proxy"),
        pytest.param("127.0.0.1", ["cf-connecting-ip"], False, id="loopback_behind_a_tunnel"),
    ],
)
def test_whether_a_caller_is_on_this_machine(
    client_host: str | None, headers: list[str], expected: bool
) -> None:
    assert is_local_request(client_host, headers) is expected


@pytest.mark.parametrize(
    ("client_host", "headers", "expected"),
    [
        pytest.param("127.0.0.1", (), True, id="this_machine"),
        pytest.param("::1", (), True, id="this_machine_v6"),
        pytest.param("192.168.1.41", ("host", "cookie"), True, id="the_household_network"),
        pytest.param("10.0.0.8", (), True, id="a_private_range"),
        pytest.param("fe80::1", (), True, id="link_local_v6"),
        pytest.param("fd12:3456::9", (), True, id="a_private_v6_range"),
        pytest.param("::ffff:192.168.1.41", (), True, id="mapped_v4"),
        pytest.param("203.0.113.7", (), False, id="a_public_address"),
        pytest.param("100.64.3.2", (), False, id="an_overlay_vpn_address"),
        pytest.param("198.18.0.1", (), False, id="a_benchmark_range_is_not_a_home"),
        pytest.param("0.0.0.0", (), False, id="unspecified"),  # noqa: S104
        pytest.param("2606:4700::1", (), False, id="a_public_v6_address"),
        pytest.param(None, (), False, id="no_client_at_all"),
        pytest.param("testclient", (), False, id="not_an_address"),
        pytest.param("127.0.0.1", ("X-Forwarded-For",), False, id="through_a_tunnel"),
        pytest.param("192.168.1.41", ("cf-connecting-ip",), False, id="through_a_hosted_tunnel"),
        pytest.param("10.0.0.8", ("forwarded",), False, id="through_a_proxy"),
        pytest.param("10.0.0.8", ("via",), False, id="through_a_relay"),
    ],
)
def test_whether_a_caller_reached_sift_over_the_local_network(
    client_host: str | None, headers: tuple[str, ...], expected: bool
) -> None:
    assert reached_over_the_local_network(client_host, headers) is expected


def test_the_origin_rule() -> None:
    allowed = ("https://sift.example",)

    assert origin_is_allowed("http://sift.lan:5171", "sift.lan:5171", ())
    assert origin_is_allowed("https://sift.example", "sift.lan", allowed)
    assert not origin_is_allowed("https://not-sift.example", "sift.lan", allowed)
    assert not origin_is_allowed("https://sift.lan.not-sift.example", "sift.lan", ())
    assert not origin_is_allowed("http://sift.example", "sift.lan", allowed)


def test_a_caller_with_no_origin_is_not_the_threat() -> None:
    assert origin_is_allowed(None, "sift.lan", ())
