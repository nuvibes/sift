# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import aiohttp

from sift.kernel.log import get_logger
from sift.kernel.public_net import UrlRejected
from sift.kernel.sizes import size_said

log = get_logger(__name__)

SCHEMES = frozenset({"https"})

MOST_BYTES = 200_000_000

MOST_SECONDS = 600.0

MOST_HOPS = 5

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_CHUNK = 256 * 1024

NOT_HTTPS = "Enter an address that starts with https://."
PRIVATE = "Sift doesn't connect to addresses on a private or local network."
NO_HOST = "That isn't a valid web address."
TOO_LARGE = f"Sift didn't import the file because it's larger than {size_said(MOST_BYTES)}."
TOO_SLOW = "The address took too long to respond."
TOO_MANY_HOPS = "That address redirects too many times."
UNREACHED = "Sift couldn't connect to that address."
NO_ROUTE = "The tunnel for downloads isn't connected. Turn it on in Settings > Sites and Tunnels."


def answered(status: int) -> str:
    return f"The address returned an error ({status}). Nothing was changed."


class Refused(Exception):
    def __init__(self, said: str, *, reason: str, read: int = 0) -> None:
        super().__init__(said)
        self.reason = reason
        self.read = read


@dataclass(frozen=True, slots=True)
class Fetched:
    raw: bytes
    etag: str | None
    modified: str | None


Opener = Callable[[str], AbstractAsyncContextManager[tuple[aiohttp.ClientSession, str | None]]]

Vet = Callable[[str, bool], Awaitable[object]]


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def refusal_of_address(url: str) -> str | None:
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return NO_HOST
    if parts.scheme.lower() not in SCHEMES:
        return NOT_HTTPS
    if not parts.hostname:
        return NO_HOST
    return None


async def fetch(
    url: str, *, etag: str | None, modified: str | None, opener: Opener, vet: Vet
) -> Fetched | None:
    try:
        async with asyncio.timeout(MOST_SECONDS):
            return await _fetch(url, etag=etag, modified=modified, opener=opener, vet=vet)
    except TimeoutError:
        raise Refused(TOO_SLOW, reason="too_slow") from None


async def _fetch(
    url: str, *, etag: str | None, modified: str | None, opener: Opener, vet: Vet
) -> Fetched | None:
    headers: dict[str, str] = {}
    if etag:
        headers["If-None-Match"] = etag
    if modified:
        headers["If-Modified-Since"] = modified
    async with _opened(url, opener) as (session, proxy):
        current = url
        for _ in range(MOST_HOPS + 1):
            await _vetted(current, vet, here=proxy is None)
            try:
                async with session.get(
                    current, headers=headers, proxy=proxy, allow_redirects=False
                ) as answer:
                    if answer.status in _REDIRECTS:
                        location = answer.headers.get("Location")
                        if not location:
                            raise Refused(answered(answer.status), reason="status")
                        current = urljoin(current, location)
                        continue
                    if answer.status == 304:
                        return None
                    if answer.status != 200:
                        raise Refused(answered(answer.status), reason="status")
                    raw = await _capped(answer)
                    return Fetched(
                        raw=raw,
                        etag=answer.headers.get("ETag"),
                        modified=answer.headers.get("Last-Modified"),
                    )
            except UrlRejected:
                raise Refused(PRIVATE, reason="private_address") from None
            except (aiohttp.ClientError, OSError):
                raise Refused(UNREACHED, reason="unreached") from None
        raise Refused(TOO_MANY_HOPS, reason="too_many_redirects")


@asynccontextmanager
async def _opened(
    url: str, opener: Opener
) -> AsyncIterator[tuple[aiohttp.ClientSession, str | None]]:
    async with AsyncExitStack() as stack:
        try:
            opened = await stack.enter_async_context(opener(url))
        except Exception as error:
            log.info("faces.subscription.route_unavailable", reason=type(error).__name__)
            raise Refused(NO_ROUTE, reason="no_route") from error
        yield opened


async def _vetted(url: str, vet: Vet, *, here: bool) -> None:
    problem = refusal_of_address(url)
    if problem is not None:
        raise Refused(problem, reason="scheme")
    try:
        await vet(url, here)
    except UrlRejected as rejected:
        if rejected.reason != "private_address":
            raise Refused(UNREACHED, reason="unreached") from None
        raise Refused(PRIVATE, reason="private_address") from None
    except OSError:
        raise Refused(UNREACHED, reason="unreached") from None


async def _capped(answer: aiohttp.ClientResponse) -> bytes:
    declared = answer.content_length
    if declared is not None and declared > MOST_BYTES:
        raise Refused(TOO_LARGE, reason="too_large")
    body = bytearray()
    async for chunk in answer.content.iter_chunked(_CHUNK):
        body.extend(chunk)
        if len(body) > MOST_BYTES:
            raise Refused(TOO_LARGE, reason="too_large", read=len(body))
    return bytes(body)
