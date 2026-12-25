# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asking one address for its facial fingerprints file.

https only, on the public internet only, every redirect looked at here before it is followed, the
answer capped in bytes and in time, and nothing about this library in the request: the address as
it was given, the session's own headers, and the two that ask whether the file changed.

The session and its route come from outside (`Opener`): the guarded session on the way out the
installation's downloads take, so a tunnel that is down refuses rather than going out directly.
"""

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

#: The only scheme asked. A test's stand-in on loopback speaks plain http and widens this.
SCHEMES = frozenset({"https"})

#: The most one file may be. A person in a file is about 2 kB a face of numbers, so this holds
#: tens of thousands of people with pictures; a bigger answer is not a facial fingerprints file.
MOST_BYTES = 200_000_000

#: The longest one check may take, connecting, redirects and the whole body together.
MOST_SECONDS = 600.0

#: The most redirects followed before giving up.
MOST_HOPS = 5

_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_CHUNK = 256 * 1024

NOT_HTTPS = "Use an address that starts with https://. Sift doesn't ask plain http addresses."
PRIVATE = "That address is on a private or local network, so Sift didn't ask it."
NO_HOST = "That doesn't look like a web address."
TOO_LARGE = f"The file is larger than {size_said(MOST_BYTES)}, so Sift didn't import it."
TOO_SLOW = "The address took too long to answer, so Sift stopped asking."
TOO_MANY_HOPS = "That address redirects too many times, so Sift stopped asking."
UNREACHED = "Sift couldn't reach that address."
NO_ROUTE = (
    "Downloads are set to use a tunnel that isn't running, so Sift didn't ask the address. Turn "
    "the tunnel on in Settings > Sites and Tunnels."
)


def answered(status: int) -> str:
    """What a check that got an error back says."""
    return f"The address answered with error {status}, so nothing changed."


class Refused(Exception):
    """A check that took nothing in, with the one sentence that says why. `read` is how many
    bytes of the answer were read before it was refused."""

    def __init__(self, said: str, *, reason: str, read: int = 0) -> None:
        super().__init__(said)
        self.reason = reason
        self.read = read


@dataclass(frozen=True, slots=True)
class Fetched:
    """A newer file, and what the address said about it for the next check."""

    raw: bytes
    etag: str | None
    modified: str | None


#: Holds the way out for an address and yields a guarded session on it, with its proxy (None for
#: direct). Raises where the way out cannot be taken.
Opener = Callable[[str], AbstractAsyncContextManager[tuple[aiohttp.ClientSession, str | None]]]

#: Refuses an address that is not public (`UrlRejected`), or raises `OSError` where the name
#: cannot be looked up now; `here` is False through a proxy, which resolves names itself.
Vet = Callable[[str, bool], Awaitable[object]]


def host_of(url: str) -> str:
    """The host alone, the one part of an address ever shown or logged."""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def refusal_of_address(url: str) -> str | None:
    """Why an address can never be subscribed to, before anything is asked, or None."""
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
    """The file at `url` if it changed since `etag` / `modified`, None if it did not. Raises
    `Refused` with the sentence to show."""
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
    """The session on its way out; only the opening is caught, so a refusal inside stays its own."""
    async with AsyncExitStack() as stack:
        try:
            opened = await stack.enter_async_context(opener(url))
        except Exception as error:
            log.info("faces.subscription.route_unavailable", reason=type(error).__name__)
            raise Refused(NO_ROUTE, reason="no_route") from error
        yield opened


async def _vetted(url: str, vet: Vet, *, here: bool) -> None:
    """Every hop is https and public before it is asked."""
    problem = refusal_of_address(url)
    if problem is not None:
        raise Refused(problem, reason="scheme")
    try:
        await vet(url, here)
    except UrlRejected as rejected:
        if rejected.reason != "private_address":
            # A name that does not exist is on no network at all.
            raise Refused(UNREACHED, reason="unreached") from None
        raise Refused(PRIVATE, reason="private_address") from None
    except OSError:
        raise Refused(UNREACHED, reason="unreached") from None


async def _capped(answer: aiohttp.ClientResponse) -> bytes:
    """The body, refused the moment it passes `MOST_BYTES`, never read whole first."""
    declared = answer.content_length
    if declared is not None and declared > MOST_BYTES:
        raise Refused(TOO_LARGE, reason="too_large")
    body = bytearray()
    async for chunk in answer.content.iter_chunked(_CHUNK):
        body.extend(chunk)
        if len(body) > MOST_BYTES:
            raise Refused(TOO_LARGE, reason="too_large", read=len(body))
    return bytes(body)
