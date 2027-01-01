# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ipaddress
from collections.abc import Iterable, Mapping
from urllib.parse import urlsplit

SESSION_COOKIE_NAME = "sift_session"

SECURE_SESSION_COOKIE_NAME = "__Host-" + SESSION_COOKIE_NAME


def session_token_in(cookies: Mapping[str, str]) -> str | None:
    return cookies.get(SECURE_SESSION_COOKIE_NAME) or cookies.get(SESSION_COOKIE_NAME) or None


CSRF_HEADER_NAME = "x-csrf-token"

SAID_HEADER_NAME = "Sift-Said"

IN_WORDS = {SAID_HEADER_NAME: "words"}


def origin_is_allowed(origin: str | None, host: str | None, allowed: tuple[str, ...]) -> bool:
    if origin is None:
        return True
    if origin in allowed:
        return True
    return bool(host) and urlsplit(origin).netloc == host


def is_https(scheme: str, forwarded_proto: str) -> bool:
    if scheme == "https":
        return True
    return forwarded_proto.split(",")[0].strip().lower() == "https"


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


FORWARDING_HEADERS = frozenset(
    {
        "forwarded",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-real-ip",
        "cf-connecting-ip",
        "true-client-ip",
        "via",
    }
)


def is_local_request(client_host: str | None, header_names: Iterable[str]) -> bool:
    if any(name.lower() in FORWARDING_HEADERS for name in header_names):
        return False
    return client_host in _LOOPBACK_HOSTS


_LOCAL_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)


def reached_over_the_local_network(client_host: str | None, header_names: Iterable[str]) -> bool:
    if any(name.lower() in FORWARDING_HEADERS for name in header_names):
        return False
    if client_host is None:
        return False
    try:
        ip = ipaddress.ip_address(client_host)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return any(ip in network for network in _LOCAL_NETWORKS)


_CHUNK_BYTES = 64 * 1024


async def read_capped(stream: object, limit: int) -> bytes:
    buffer = bytearray()
    async for chunk in stream.iter_chunked(_CHUNK_BYTES):  # type: ignore[attr-defined]
        buffer.extend(chunk)
        if len(buffer) >= limit:
            break
    return bytes(buffer[:limit])


def chunk_bytes() -> int:
    return _CHUNK_BYTES
