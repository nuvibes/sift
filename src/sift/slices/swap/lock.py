# SPDX-License-Identifier: AGPL-3.0-or-later
"""The lock on a swap's connection: TLS 1.3 keyed by a shared key, with no certificate.

Two keys, told apart by the identity the guest names. The token's secret (`JOIN`) opens only the
connection the two devices join on, once; every connection after it (the control, each stream,
each rejoin) is locked by the session's own key (`SESSION`), which only the two devices that
joined can work out (`handshake.py`). The guest refuses a host that answers with a certificate
instead of the key: it asks for one with nothing to check it against, and a handshake that did not
use the key is not taken.
"""

from __future__ import annotations

import asyncio
import ssl
import sys
from collections.abc import Callable
from urllib.parse import urlsplit

from sift.kernel.log import get_logger

log = get_logger(__name__)

#: The identities a guest names: the joining connection's, and every connection's after it.
JOIN = "sift-swap-join"
SESSION = "sift-swap-session"

#: A handshake not complete in this long is a failed connection, on the guest's side.
HANDSHAKE_SECONDS = 10.0

#: The host's own patience for a connection to lock. A guest's locks in one round trip through
#: both tunnels; this is the room left for a tunnel answering slowly.
ACCEPT_SECONDS = 3.0

#: How much a connection's reader holds before the transport waits, until it has locked: what a
#: connection without the key can make the host keep, times `UNLOCKED_CAP`.
UNLOCKED_BUFFER = 16 * 1024

#: The same once locked: room for a chunk's frame to arrive without the transport stopping often.
LOCKED_BUFFER = 1 << 20

#: The longest a proxy's answer to CONNECT may be before it is not a proxy's answer.
_PROXY_REPLY_CAP = 8 * 1024


#: PSK callbacks need CPython 3.13 and an OpenSSL with PSK; elsewhere a swap is refused.
PSK_AVAILABLE = sys.version_info >= (3, 13) and hasattr(ssl.SSLContext, "set_psk_server_callback")

NOT_HERE = "This copy of Sift can't lock a swap. Update Sift, then try again."


class LockFailed(ConnectionError):
    """The connection could not be locked: wrong key, no key, no answer, or no handshake in time."""


class ProxyFailed(LockFailed):
    """This device's own tunnel gave no way out: nothing was dialled."""


class KeyRefused(LockFailed):
    """The host answered and the handshake failed on TLS itself, or was dropped half-way: most
    often the key was not one it holds. What any dialler learns from a failed handshake, and
    nothing more; a tunnel that drops in that very moment reads the same."""


def _require_key(secret: bytes) -> bytes:
    if len(secret) != 32:
        raise ValueError("the lock's key is 32 bytes")
    return bytes(secret)


def server_context(key_for: Callable[[str | None], bytes | None]) -> ssl.SSLContext:
    """The host's context, keys alone: a certificate here would let a keyless client in.
    `key_for` answers each identity's key as it stands at that moment, or None."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3

    def answer(identity: str | None) -> bytes:
        # An unknown identity gets an empty key, so the handshake fails rather than falling back.
        key = key_for(identity)
        return _require_key(key) if key is not None else b""

    _server_key(context, answer)
    return context


def keyed(secret: bytes, identity: str = JOIN) -> ssl.SSLContext:
    """A host's context that knows one key, under one identity."""
    key = _require_key(secret)
    return server_context(lambda named: key if named == identity else None)


def client_context(secret: bytes, identity: str = JOIN) -> ssl.SSLContext:
    """The guest's context: the key, and a certificate asked for with nothing to trust, so a host
    that answers with one instead of the key is refused."""
    key = _require_key(secret)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    _client_key(context, lambda _hint: (identity, key))
    return context


def _server_key(context: ssl.SSLContext, answer: Callable[[str | None], bytes]) -> None:
    context.set_psk_server_callback(answer)


def _client_key(
    context: ssl.SSLContext, answer: Callable[[str | None], tuple[str | None, bytes]]
) -> None:
    context.set_psk_client_callback(answer)


def _close(writer: asyncio.StreamWriter) -> None:
    try:
        writer.close()
    except Exception:  # pragma: no cover (already gone)
        log.debug("swap.lock_close_failed")


async def accept(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    context: ssl.SSLContext,
    *,
    seconds: float = ACCEPT_SECONDS,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Lock an accepted connection as the host, with the session's one context. Raises
    `LockFailed`; the connection is closed."""
    try:
        await asyncio.wait_for(writer.start_tls(context, ssl_handshake_timeout=seconds), seconds)
    except (TimeoutError, OSError, ssl.SSLError, ConnectionError) as error:
        _close(writer)
        raise LockFailed("the connection couldn't be locked") from error
    # The reader's limit is read wherever it buffers; there is no other way to change it once
    # the listener has made the reader.
    setattr(reader, "_limit", LOCKED_BUFFER)  # noqa: B010
    return reader, writer


def by_key(writer: asyncio.StreamWriter) -> bool:
    """Whether a locked connection's handshake used a key: a TLS 1.3 session resumed from one.
    A handshake on a certificate is a new session."""
    obj = writer.get_extra_info("ssl_object")
    return obj is not None and obj.version() == "TLSv1.3" and bool(obj.session_reused)


async def _through_proxy(
    proxy: str, address: str, port: int, seconds: float
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A plain connection to `address:port` through an HTTP CONNECT proxy on this device."""
    parts = urlsplit(proxy)
    if parts.scheme != "http" or not parts.hostname or parts.port is None:
        raise ProxyFailed("the tunnel's proxy isn't an address Sift can use")
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(parts.hostname, parts.port), seconds
        )
    except (TimeoutError, OSError) as error:
        raise ProxyFailed("the tunnel's proxy didn't answer") from error
    target = f"{address}:{port}"
    writer.write(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode("ascii"))
    try:
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), seconds)
    except (TimeoutError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
        _close(writer)
        raise LockFailed("the tunnel didn't carry the connection") from error
    status = head.split(b"\r\n", 1)[0].split()
    if len(head) > _PROXY_REPLY_CAP or len(status) < 2 or status[1] != b"200":
        _close(writer)
        raise LockFailed("the tunnel didn't carry the connection")
    return reader, writer


async def open_through(
    proxy: str | None, address: str, port: int, seconds: float
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A plain connection to `address:port`, through the proxy when there is one. Raises
    `LockFailed`."""
    if proxy is not None:
        return await _through_proxy(proxy, address, port, seconds)
    try:
        return await asyncio.wait_for(asyncio.open_connection(address, port), seconds)
    except (TimeoutError, OSError) as error:
        raise LockFailed("the host couldn't be reached") from error


async def dial(
    address: str,
    port: int,
    proxy: str | None,
    context: ssl.SSLContext,
    *,
    seconds: float = HANDSHAKE_SECONDS,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Dial the host as the guest and lock the connection with `context` (`client_context`).
    Raises `LockFailed`."""
    try:
        if proxy is None:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(address, port), seconds)
        else:
            reader, writer = await _through_proxy(proxy, address, port, seconds)
    except LockFailed:
        raise
    except (TimeoutError, OSError) as error:
        raise LockFailed("the host couldn't be reached") from error
    try:
        await asyncio.wait_for(
            writer.start_tls(context, server_hostname="", ssl_handshake_timeout=seconds), seconds
        )
    except (ssl.SSLError, ConnectionResetError) as error:
        # The host answered and dropped the handshake: what a listener holding another key does.
        _close(writer)
        raise KeyRefused("the connection couldn't be locked") from error
    except (TimeoutError, OSError, ConnectionError) as error:
        _close(writer)
        raise LockFailed("the connection couldn't be locked") from error
    if not by_key(writer):
        _close(writer)
        raise LockFailed("the connection couldn't be locked")
    return reader, writer


def negotiated(writer: asyncio.StreamWriter) -> str | None:
    """The TLS version a locked connection agreed, for a test to prove it is 1.3."""
    obj = writer.get_extra_info("ssl_object")
    return None if obj is None else obj.version()
