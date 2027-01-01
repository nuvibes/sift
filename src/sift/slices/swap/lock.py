# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import ssl
import sys
from collections.abc import Callable
from urllib.parse import urlsplit

from sift.kernel.log import get_logger
from sift.kernel.refused import Answered

log = get_logger(__name__)

JOIN = "sift-swap-join"
SESSION = "sift-swap-session"

HANDSHAKE_SECONDS = 10.0

ACCEPT_SECONDS = 3.0

UNLOCKED_BUFFER = 16 * 1024

LOCKED_BUFFER = 1 << 20

_PROXY_REPLY_CAP = 8 * 1024


PSK_AVAILABLE = sys.version_info >= (3, 13) and hasattr(ssl.SSLContext, "set_psk_server_callback")

NOT_HERE = "This copy of Sift can't lock a Swap. Update Sift, then try again."


class LockFailed(Answered, ConnectionError):
    status = 409


class ProxyFailed(LockFailed):
    pass


class KeyRefused(LockFailed):
    pass


def _require_key(secret: bytes) -> bytes:
    if len(secret) != 32:
        raise ValueError("the lock's key is 32 bytes")
    return bytes(secret)


def server_context(key_for: Callable[[str | None], bytes | None]) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3

    def answer(identity: str | None) -> bytes:
        key = key_for(identity)
        return _require_key(key) if key is not None else b""

    _server_key(context, answer)
    return context


def keyed(secret: bytes, identity: str = JOIN) -> ssl.SSLContext:
    key = _require_key(secret)
    return server_context(lambda named: key if named == identity else None)


def client_context(secret: bytes, identity: str = JOIN) -> ssl.SSLContext:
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
    except Exception:  # pragma: no cover
        log.debug("swap.lock_close_failed")


async def accept(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    context: ssl.SSLContext,
    *,
    seconds: float = ACCEPT_SECONDS,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    try:
        await asyncio.wait_for(writer.start_tls(context, ssl_handshake_timeout=seconds), seconds)
    except (TimeoutError, OSError, ssl.SSLError, ConnectionError) as error:
        _close(writer)
        raise LockFailed("the connection couldn't be locked") from error
    setattr(reader, "_limit", LOCKED_BUFFER)  # noqa: B010
    return reader, writer


def by_key(writer: asyncio.StreamWriter) -> bool:
    # quirk: OpenSSL reports a TLS 1.3 handshake on a shared key as a resumed session
    obj = writer.get_extra_info("ssl_object")
    return obj is not None and obj.version() == "TLSv1.3" and bool(obj.session_reused)


async def open_through(
    proxy: str, address: str, port: int, seconds: float
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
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


async def dial(
    address: str,
    port: int,
    proxy: str | None,
    context: ssl.SSLContext,
    *,
    seconds: float = HANDSHAKE_SECONDS,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    try:
        if proxy is None:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(address, port), seconds)
        else:
            reader, writer = await open_through(proxy, address, port, seconds)
    except LockFailed:
        raise
    except (TimeoutError, OSError) as error:
        raise LockFailed("the host couldn't be reached") from error
    try:
        await asyncio.wait_for(
            writer.start_tls(context, server_hostname="", ssl_handshake_timeout=seconds), seconds
        )
    except (ssl.SSLError, ConnectionResetError) as error:
        # quirk: A TLS listener that holds another key drops the handshake, which can arrive as a connection reset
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
    obj = writer.get_extra_info("ssl_object")
    return None if obj is None else obj.version()
