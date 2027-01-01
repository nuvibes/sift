# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import ssl
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from sift.kernel.log import get_logger
from sift.kernel.threads import waits_on_storage

if TYPE_CHECKING:
    import aiohttp

log = get_logger(__name__)

CHUNK = 1 << 20

CONNECT_TIMEOUT = 30.0
READ_TIMEOUT = 120.0

Progress = Callable[[int, int], bool]

SessionFactory = Callable[[], Any]


class FetchFailed(Exception):
    def __init__(self, sentence: str, words: str = "") -> None:
        super().__init__(f"{sentence} {words}" if words else sentence)
        self.sentence = sentence
        self.words = words


class Untrusted(FetchFailed):
    pass


@waits_on_storage
def trust() -> ssl.SSLContext:
    # quirk: Windows fetches some root certificates only when a browser needs them
    import certifi

    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


async def outbound_session(*, resolver: Any = None, **options: Any) -> aiohttp.ClientSession:
    import aiohttp

    context = await asyncio.to_thread(trust)
    connector = aiohttp.TCPConnector(ssl=context, resolver=resolver, use_dns_cache=resolver is None)
    return aiohttp.ClientSession(connector=connector, **options)


ANSWERED = "{host} returned an error ({status}). Try again later."
REFUSED = "{host} refused the connection. A firewall, proxy or your network may be blocking it."
NOT_FOUND = (
    "Sift couldn't find {host}. Check your internet connection and whether your"
    " network blocks {host}."
)
NO_ANSWER = "{host} didn't respond. Check your internet connection, then try again."
UNTRUSTED = "Sift couldn't connect to {host} securely{because}"
SAYS_NO_MORE = "."
UNKNOWN_ISSUER = ", because Sift doesn't trust its security certificate."
OUT_OF_DATE = (
    ", because its security certificate isn't valid for the date and time on the"
    " computer running Sift. Check the computer's clock."
)
WRONG_NAME = ", because its security certificate is for a different address."
WITHDRAWN = ", because its security certificate was revoked."
_CHECKS = {
    2: UNKNOWN_ISSUER,
    18: UNKNOWN_ISSUER,
    19: UNKNOWN_ISSUER,
    20: UNKNOWN_ISSUER,
    21: UNKNOWN_ISSUER,
    9: OUT_OF_DATE,
    10: OUT_OF_DATE,
    23: WITHDRAWN,
    62: WRONG_NAME,
}
PROXY = "The proxy blocked the connection. Check the proxy settings on the computer running Sift."
UNREACHED = (
    "Sift couldn't connect to {host}. Check your internet connection and whether a"
    " firewall blocks {host}."
)
DROPPED = "Sift lost its connection to {host}. Check your internet connection, then try again."
KEPT = " When you start again, the download continues from where it stopped."
SENT_ON = " {asked} redirected the download to {host}."


async def fetch_resumable(
    url: str,
    partial: Path,
    *,
    what: str = "file",
    progress: Progress | None = None,
    session_factory: SessionFactory | None = None,
) -> bool:
    import aiohttp

    await asyncio.to_thread(partial.parent.mkdir, parents=True, exist_ok=True)
    have = await asyncio.to_thread(size_of, partial)
    headers = {"Range": f"bytes={have}-"} if have else {}
    asked = urlsplit(url).hostname or url
    final = asked

    try:
        client = (
            session_factory()
            if session_factory is not None
            else await outbound_session(
                timeout=aiohttp.ClientTimeout(connect=CONNECT_TIMEOUT, sock_read=READ_TIMEOUT),
                trust_env=True,
            )
        )
        async with client, client.get(url, headers=headers) as response:
            final = _host_of(getattr(response, "url", None)) or asked
            if response.status == 416:
                return True
            if response.status not in (200, 206):
                log.warning("fetch.failed", host=final, asked=asked, status=response.status)
                why = ANSWERED.format(host=final, status=response.status)
                raise FetchFailed(await _failed(what, why + _sent_on(asked, final), partial))
            if response.status == 200:
                have = 0
            total = have + int(response.headers.get("Content-Length") or 0)
            return await _stream(response, partial, have=have, total=total, progress=progress)
    except (aiohttp.ClientError, TimeoutError) as exc:
        if not isinstance(exc, aiohttp.ClientProxyConnectionError):
            final = str(getattr(exc, "host", None) or final)
        log.warning("fetch.failed", host=final, asked=asked, error=repr(exc))
        sentence = await _failed(what, _why(exc, final) + _sent_on(asked, final), partial)
        words = f"{type(exc).__name__}: {exc}"
        refused = isinstance(exc, aiohttp.ClientSSLError | aiohttp.ServerFingerprintMismatch)
        raise (Untrusted if refused else FetchFailed)(sentence, words) from exc


def _host_of(url: object) -> str | None:
    host = getattr(url, "host", None)
    return host if isinstance(host, str) and host else None


def _sent_on(asked: str, host: str) -> str:
    return "" if host == asked else SENT_ON.format(asked=asked, host=host)


def _why(exc: BaseException, host: str) -> str:
    import aiohttp

    if isinstance(exc, aiohttp.ClientConnectorCertificateError):
        code = getattr(exc.certificate_error, "verify_code", None)
        because = _CHECKS.get(code, SAYS_NO_MORE) if isinstance(code, int) else SAYS_NO_MORE
        return UNTRUSTED.format(host=host, because=because)
    if isinstance(exc, aiohttp.ClientSSLError | aiohttp.ServerFingerprintMismatch):
        return UNTRUSTED.format(host=host, because=SAYS_NO_MORE)
    if isinstance(exc, aiohttp.ClientProxyConnectionError | aiohttp.ClientHttpProxyError):
        return PROXY
    if isinstance(exc, aiohttp.ClientConnectorDNSError):
        return NOT_FOUND.format(host=host)
    if isinstance(exc, TimeoutError):
        return NO_ANSWER.format(host=host)
    if isinstance(exc, aiohttp.ClientConnectorError):
        refused = isinstance(exc.os_error, ConnectionRefusedError)
        return (REFUSED if refused else UNREACHED).format(host=host)
    return DROPPED.format(host=host)


async def _failed(what: str, why: str, partial: Path) -> str:
    kept = KEPT if await asyncio.to_thread(size_of, partial) else ""
    return f"Sift couldn't download the {what}. {why}{kept}"


async def _stream(
    response: Any, partial: Path, *, have: int, total: int, progress: Progress | None
) -> bool:
    written = have
    mode = "ab" if have else "wb"
    with await asyncio.to_thread(partial.open, mode) as out:
        async for chunk in response.content.iter_chunked(CHUNK):
            await asyncio.to_thread(out.write, chunk)
            written += len(chunk)
            if progress is not None and not progress(written, total):
                log.info("fetch.cancelled", bytes_written=written)
                return False
    return True


def size_of(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0
