# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import socket
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import NoReturn
from urllib.parse import urljoin

import aiohttp

from sift.kernel.log import get_logger, hashed, security_event
from sift.kernel.paths import PathEscape, confine
from sift.kernel.public_net import (
    SAFE_SCHEMES,
    UrlRejected,
    address_is_public,
    named_here,
    refusal_of,
)

log = get_logger(__name__)

MAX_REDIRECT_HOPS = 10

_REDIRECT_TIMEOUT = aiohttp.ClientTimeout(total=10.0)

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

Follower = Callable[[str], Awaitable[str | None]]


class LookupFailedForNow(Exception):
    pass


LOOKUP_FAILED_FOR_NOW = (
    "Sift couldn't look up that address. Your network may be down, so Sift tries again shortly."
)

_FOR_NOW = frozenset(
    code
    for code in (
        getattr(socket, "EAI_AGAIN", None),
        getattr(socket, "EAI_FAIL", None),
        11002,
        11003,
    )
    if code is not None
)

_NO_ONE = (("192.0.2.1", socket.AF_INET), ("2001:db8::1", socket.AF_INET6))


def _has_a_route() -> bool:
    for address, family in _NO_ONE:
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect((address, 9))
        except OSError:
            continue
        return True
    return False


def _resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        if exc.errno in _FOR_NOW or not _has_a_route():
            raise LookupFailedForNow(LOOKUP_FAILED_FOR_NOW) from exc
        raise UrlRejected(
            "Sift couldn't find that address. Check it and try again.",
            reason="unresolvable",
        ) from exc
    return [str(info[4][0]) for info in infos]


_REFUSED = {
    "scheme": "Sift only downloads http and https links.",
    "no_host": "That isn't a valid link.",
    "private_address": "That link points to a private or local address, which Sift can't download.",
}


def _check_address(url: str, *, here: bool = True) -> tuple[str, ...]:
    passed: list[str] = []

    def offered(host: str) -> list[str]:
        passed.extend(_resolve(host))
        return passed

    reason = refusal_of(url, offered if here else named_here)
    if reason is not None:
        _refuse(url, reason, _REFUSED[reason])
    return tuple(dict.fromkeys(passed))


def _refuse(url: str, reason: str, message: str) -> NoReturn:
    security_event("ssrf_blocked", reason=reason, host=hashed(url))
    raise UrlRejected(message, reason=reason)


async def next_hop(session: aiohttp.ClientSession, url: str) -> str | None:
    try:
        async with session.head(url, allow_redirects=False, timeout=_REDIRECT_TIMEOUT) as answer:
            if answer.status not in _REDIRECT_STATUSES:
                return None
            location = answer.headers.get("Location") or answer.headers.get("URI")
    except (aiohttp.ClientError, OSError):
        return None
    return urljoin(url, location) if location else None


async def guard_url(
    url: str, *, follow: Follower, here: bool = True, max_hops: int = MAX_REDIRECT_HOPS
) -> None:
    await vet_url(url, here=here)

    current = url
    for _ in range(max_hops):
        nxt = await follow(current)
        if nxt is None:
            return
        await vet_url(nxt, here=here)
        current = nxt

    _refuse(url, "too_many_redirects", "That link redirects too many times.")


def check_url(url: str, *, here: bool = True) -> tuple[str, ...]:
    return _check_address(url, here=here)


async def vet_url(url: str, *, here: bool = True) -> tuple[str, ...]:
    if here:
        return await asyncio.to_thread(_check_address, url, here=here)
    return _check_address(url, here=here)


def confine_to(root: Path, candidate: Path) -> Path:
    try:
        return confine(root, candidate)
    except PathEscape:
        security_event("path_escape_blocked", reason="outside_dest", handle=hashed(str(candidate)))
        raise UrlRejected(
            "Sift blocked a downloaded file that tried to save outside its folder.",
            reason="path_escape",
        ) from None


__all__ = [
    "LOOKUP_FAILED_FOR_NOW",
    "MAX_REDIRECT_HOPS",
    "SAFE_SCHEMES",
    "Follower",
    "LookupFailedForNow",
    "UrlRejected",
    "address_is_public",
    "check_url",
    "confine_to",
    "guard_url",
    "next_hop",
    "vet_url",
]
