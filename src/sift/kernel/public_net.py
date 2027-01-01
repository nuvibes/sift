# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import contextvars
import ipaddress
import re
import secrets
import socket
import threading
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import cast
from urllib.parse import urlsplit

from sift.kernel.log import get_logger, security_event

log = get_logger(__name__)

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

HEAD_LIMIT = 64 * 1024

HEAD_TIMEOUT_SECONDS = 30.0

CONNECT_TIMEOUT_SECONDS = 30.0

RELAY_CHUNK = 64 * 1024

REMEMBERED_RUNS = 256

REFUSED_STATUS = "403 Blocked by Sift: not a public address"

# quirk: A server may answer Expect with a 100 Continue head of its own before the real one
_REQUEST_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-connection",
        "proxy-authorization",
        "te",
        "upgrade",
        "expect",
    }
)

_RESPONSE_HOP_BY_HOP = frozenset({"connection", "keep-alive", "proxy-connection"})

# quirk: The C library reads 2130706433, 0x7f.1 and 127.1 as IPv4 addresses without asking DNS
_NUMERIC_IPV4 = re.compile(r"^(0x[0-9a-f]+|[0-9]+)(\.(0x[0-9a-f]+|[0-9]+)){0,3}$", re.IGNORECASE)

Resolver = Callable[[str, int], Awaitable[list[str]]]

Dialer = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


def _blocked(ip: IPAddress) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or getattr(ip, "is_site_local", False)
    )


def address_is_public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not _blocked(ip)


def literal_address(host: str) -> IPAddress | None:
    bare = host.strip("[]").rstrip(".")
    try:
        return ipaddress.ip_address(bare)
    except ValueError:
        pass
    if not _NUMERIC_IPV4.match(bare):
        return None
    try:
        return ipaddress.IPv4Address(socket.inet_aton(bare))
    except OSError:
        return None


def _names_this_machine(host: str) -> bool:
    name = host.rstrip(".").lower()
    return name == "localhost" or name.endswith(".localhost")


SAFE_SCHEMES = frozenset({"http", "https"})


class UrlRejected(Exception):
    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


def named_here(host: str) -> list[str]:
    literal = literal_address(host)
    if literal is not None:
        return [str(literal)]
    return ["127.0.0.1"] if _names_this_machine(host) else []


def refusal_of(url: str, addresses: Callable[[str], list[str]] = named_here) -> str | None:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return "no_host"
    if parts.scheme.lower() not in SAFE_SCHEMES:
        return "scheme"
    if not host:
        return "no_host"
    if not all(address_is_public(address) for address in addresses(host)):
        return "private_address"
    return None


@dataclass(frozen=True, slots=True)
class Refusal:
    destination: str
    reason: str


@dataclass(frozen=True, slots=True)
class Traffic:
    connections: int = 0
    sent: int = 0
    received: int = 0
    refused: tuple[Refusal, ...] = ()


@dataclass(slots=True)
class _Tally:
    sent: int = 0
    received: int = 0


class _Answer(Exception):
    def __init__(self, status: str, text: str, refusal: Refusal | None = None) -> None:
        super().__init__(status)
        self.status = status
        self.text = text
        self.refusal = refusal

    def reply(self) -> bytes:
        body = (self.text + "\n").encode("utf-8")
        head = (
            f"HTTP/1.1 {self.status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        )
        return head.encode("latin-1") + body


def _bad(text: str) -> _Answer:
    return _Answer("400 Bad Request", text)


@dataclass(frozen=True, slots=True)
class _Request:
    method: str
    target: str
    version: str
    headers: tuple[tuple[str, str], ...]
    host: str
    port: int
    run: str | None

    @property
    def tunnels(self) -> bool:
        return self.method == "CONNECT"

    @property
    def destination(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    def header(self, name: str) -> str | None:
        for key, value in self.headers:
            if key.lower() == name:
                return value
        return None


def _run_of(headers: tuple[tuple[str, str], ...]) -> str | None:
    for key, value in headers:
        if key.lower() != "proxy-authorization":
            continue
        scheme, _, encoded = value.partition(" ")
        if scheme.lower() != "basic":
            return None
        try:
            decoded = base64.b64decode(encoded.strip(), validate=True).decode("latin-1")
        except (binascii.Error, ValueError):
            return None
        return decoded.partition(":")[2] or None
    return None


def _parse(head: bytes) -> _Request:
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        raise _bad("That isn't an HTTP request.")
    method, target, version = parts
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if not line:
            continue
        name, colon, value = line.partition(":")
        if not colon or not name or name != name.strip():
            raise _bad("A request header couldn't be read.")
        headers.append((name, value.strip()))
    if method == "CONNECT":
        where = urlsplit("//" + target)
    elif target[:7].lower() == "http://":
        where = urlsplit(target)
    else:
        raise _bad("Only CONNECT and plain http:// requests are proxied.")
    try:
        port = where.port
    except ValueError:
        raise _bad("That port isn't a port.") from None
    host = where.hostname
    if not host or (method == "CONNECT" and port is None):
        raise _bad("That request names no destination.")
    pairs = tuple(headers)
    return _Request(method, target, version, pairs, host, port or 80, _run_of(pairs))


def _without(
    headers: tuple[tuple[str, str], ...], hop_by_hop: frozenset[str]
) -> list[tuple[str, str]]:
    named = {
        token.strip().lower()
        for key, value in headers
        if key.lower() == "connection"
        for token in value.split(",")
    }
    return [(k, v) for k, v in headers if k.lower() not in hop_by_hop and k.lower() not in named]


def _head(first: str, headers: list[tuple[str, str]]) -> bytes:
    lines = [first, *(f"{key}: {value}" for key, value in headers), "Connection: close", "", ""]
    return "\r\n".join(lines).encode("latin-1")


def _forward_head(request: _Request, *, absolute: bool) -> bytes:
    if absolute:
        target = request.target
    else:
        parts = urlsplit(request.target)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    headers = _without(request.headers, _REQUEST_HOP_BY_HOP)
    if request.header("host") is None:
        headers.insert(0, ("Host", request.destination))
    return _head(f"{request.method} {target} {request.version}", headers)


def _response_head(head: bytes) -> bytes:
    lines = head.decode("latin-1").split("\r\n")
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        name, colon, value = line.partition(":")
        if colon:
            headers.append((name, value.strip()))
    return _head(lines[0], _without(tuple(headers), _RESPONSE_HOP_BY_HOP))


def _body_length(request: _Request) -> int:
    if request.header("transfer-encoding") is not None:
        raise _Answer("501 Not Implemented", "A chunked request body isn't proxied.")
    declared = request.header("content-length")
    if declared is None:
        return 0
    if not declared.isdecimal():
        raise _bad("That request's length isn't a number.")
    return int(declared)


async def _pump(
    source: asyncio.StreamReader, sink: asyncio.StreamWriter, count: Callable[[int], None]
) -> None:
    while chunk := await source.read(RELAY_CHUNK):
        sink.write(chunk)
        count(len(chunk))
        await sink.drain()


async def _first_of(*work: Awaitable[None]) -> None:
    tasks = [asyncio.ensure_future(item) for item in work]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _discard(source: asyncio.StreamReader) -> None:
    while await source.read(RELAY_CHUNK):
        pass


async def _default_resolve(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def _default_dial(
    address: str, port: int
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.open_connection(address, port, limit=HEAD_LIMIT)


async def _closed(writer: asyncio.StreamWriter) -> None:
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()


@dataclass(frozen=True, slots=True)
class _Upstream:
    url: str
    host: str
    port: int


def _upstream_of(url: str | None) -> _Upstream | None:
    if url is None:
        return None
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        port = None
    if parts.scheme != "http" or not parts.hostname or port is None or parts.username is not None:
        raise ValueError("The download tools can only be chained to a plain HTTP proxy.")
    return _Upstream(url, parts.hostname, port)


@dataclass(frozen=True, slots=True)
class _Listener:
    server: asyncio.Server
    upstream: _Upstream | None
    port: int


@dataclass(slots=True)
class _Run:
    connections: int = 0
    sent: int = 0
    received: int = 0
    refused: list[Refusal] = field(default_factory=list)


class ToolProxy:
    def __init__(self, *, resolve: Resolver | None = None, dial: Dialer | None = None) -> None:
        self._resolve = resolve if resolve is not None else _default_resolve
        self._dial = dial if dial is not None else _default_dial
        self._starting = threading.Lock()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._listeners: dict[_Upstream | None, _Listener] = {}
        self._runs: OrderedDict[str, _Run] = OrderedDict()
        self._handlers: set[asyncio.Task[object]] = set()

    def address_for(self, upstream: str | None = None) -> str:
        chained = _upstream_of(upstream)
        run = secrets.token_hex(8)
        with self._starting:
            listener = self._listeners.get(chained)
            if listener is None:
                listener = self._listen(chained)
        with self._lock:
            self._runs[run] = _Run()
            while len(self._runs) > REMEMBERED_RUNS:
                self._runs.popitem(last=False)
        return f"http://sift:{run}@127.0.0.1:{listener.port}"

    def traffic_of(self, address: str) -> Traffic | None:
        run = urlsplit(address).password
        with self._lock:
            found = self._runs.get(run) if run is not None else None
            if found is None:
                return None
            return Traffic(found.connections, found.sent, found.received, tuple(found.refused))

    def chained_to(self, address: str) -> str | None:
        port = urlsplit(address).port
        with self._starting:
            for listener in self._listeners.values():
                if listener.port == port:
                    return listener.upstream.url if listener.upstream is not None else None
        raise LookupError("That address isn't one this proxy handed out.")

    def close(self) -> None:
        with self._starting:
            loop, thread = self._loop, self._thread
            listeners = list(self._listeners.values())
            self._loop = self._thread = None
            self._listeners.clear()
        if loop is None or thread is None:
            return
        done = asyncio.run_coroutine_threadsafe(self._shut(listeners), loop)
        with contextlib.suppress(Exception):
            done.result(timeout=5)
        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5)
        with contextlib.suppress(RuntimeError):
            loop.close()

    def _listen(self, chained: _Upstream | None) -> _Listener:
        loop = self._running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # quirk: Windows lets another program bind a port already in use through SO_REUSEADDR
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            sock.setblocking(False)
            port = int(sock.getsockname()[1])
            started = contextvars.Context().run(
                asyncio.run_coroutine_threadsafe, self._serve(sock, chained), loop
            )
            server = started.result(timeout=5)
        except OSError:
            sock.close()
            raise
        listener = _Listener(server, chained, port)
        self._listeners[chained] = listener
        return listener

    def _running_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            loop = asyncio.new_event_loop()
            thread = threading.Thread(target=loop.run_forever, name="sift-tool-proxy", daemon=True)
            thread.start()
            self._loop, self._thread = loop, thread
        return self._loop

    async def _serve(self, sock: socket.socket, upstream: _Upstream | None) -> asyncio.Server:
        async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            await self._handle(reader, writer, upstream)

        return await asyncio.start_server(accept, sock=sock, limit=HEAD_LIMIT)

    async def _shut(self, listeners: list[_Listener]) -> None:
        for listener in listeners:
            listener.server.close()
        for task in list(self._handlers):
            task.cancel()
        await asyncio.gather(*self._handlers, return_exceptions=True)

    async def _handle(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        upstream: _Upstream | None,
    ) -> None:
        task = cast("asyncio.Task[object]", asyncio.current_task())
        self._handlers.add(task)
        tally = _Tally()
        request: _Request | None = None
        try:
            head = await asyncio.wait_for(
                client_reader.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT_SECONDS
            )
            request = _parse(head)
            await self._exchange(request, upstream, client_reader, client_writer, tally)
        except _Answer as answer:
            if answer.refusal is not None:
                self._refused(request, answer.refusal)
            client_writer.write(answer.reply())
            with contextlib.suppress(ConnectionError):
                await client_writer.drain()
        except asyncio.LimitOverrunError:
            client_writer.write(_Answer("431 Request Header Fields Too Large", "Too long.").reply())
        except (asyncio.IncompleteReadError, TimeoutError, OSError):
            pass
        finally:
            await _closed(client_writer)
            self._count(request, tally)
            self._handlers.discard(task)

    async def _exchange(
        self,
        request: _Request,
        upstream: _Upstream | None,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        tally: _Tally,
    ) -> None:
        length = 0 if request.tunnels else _body_length(request)
        server_reader, server_writer = await self._open(request, upstream)
        try:
            if request.tunnels:
                if upstream is not None:
                    await self._connect_through(request, server_reader, server_writer, tally)
                client_writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                await _first_of(
                    _pump(client_reader, server_writer, lambda n: _add(tally, sent=n)),
                    _pump(server_reader, client_writer, lambda n: _add(tally, received=n)),
                )
                return
            forwarded = _forward_head(request, absolute=upstream is not None)
            server_writer.write(forwarded)
            tally.sent += len(forwarded)
            while length:
                chunk = await client_reader.read(min(length, RELAY_CHUNK))
                if not chunk:
                    raise asyncio.IncompleteReadError(b"", length)
                server_writer.write(chunk)
                tally.sent += len(chunk)
                length -= len(chunk)
            await server_writer.drain()
            await _first_of(
                self._respond(server_reader, client_writer, tally), _discard(client_reader)
            )
        finally:
            await _closed(server_writer)

    async def _respond(
        self,
        server_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        tally: _Tally,
    ) -> None:
        try:
            head = await server_reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            client_writer.write(_Answer("502 Bad Gateway", "No answer came back.").reply())
            await client_writer.drain()
            return
        rewritten = _response_head(head)
        client_writer.write(rewritten)
        tally.received += len(rewritten)
        await _pump(server_reader, client_writer, lambda n: _add(tally, received=n))

    async def _open(
        self, request: _Request, upstream: _Upstream | None
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        literal = literal_address(request.host)
        if literal is not None:
            self._judge(request, [str(literal)])
        if upstream is not None:
            if literal is None and _names_this_machine(request.host):
                raise self._refusal(request, "local_name")
            log.info("tool_proxy.passed", destination=request.destination, route="tunnel")
            return await self._connect(upstream.host, upstream.port, _default_dial)
        try:
            addresses = await self._resolve(request.host, request.port)
        except (OSError, UnicodeError):
            raise _Answer("502 Bad Gateway", "Sift couldn't find that address.") from None
        self._judge(request, addresses)
        for address in addresses:
            try:
                opened = await self._connect(address, request.port, self._dial)
            except _Answer:
                continue
            log.info(
                "tool_proxy.passed",
                destination=request.destination,
                address=address,
                route="direct",
            )
            return opened
        raise _Answer("502 Bad Gateway", "Sift couldn't connect to that address.")

    def _judge(self, request: _Request, addresses: list[str]) -> None:
        if not addresses or not all(address_is_public(address) for address in addresses):
            raise self._refusal(request, "private_address")

    def _refusal(self, request: _Request, reason: str) -> _Answer:
        security_event("ssrf_blocked", reason=reason, destination=request.destination, via="tool")
        return _Answer(
            REFUSED_STATUS,
            "Sift doesn't allow downloads from the computer running Sift or your private network.",
            Refusal(request.destination, reason),
        )

    async def _connect(
        self, address: str, port: int, dial: Dialer
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        try:
            return await asyncio.wait_for(dial(address, port), CONNECT_TIMEOUT_SECONDS)
        except (OSError, TimeoutError):
            raise _Answer("502 Bad Gateway", "Sift couldn't connect to that address.") from None

    async def _connect_through(
        self,
        request: _Request,
        server_reader: asyncio.StreamReader,
        server_writer: asyncio.StreamWriter,
        tally: _Tally,
    ) -> None:
        asked = (f"CONNECT {request.target} HTTP/1.1\r\nHost: {request.target}\r\n\r\n").encode(
            "latin-1"
        )
        server_writer.write(asked)
        tally.sent += len(asked)
        try:
            head = await asyncio.wait_for(
                server_reader.readuntil(b"\r\n\r\n"), CONNECT_TIMEOUT_SECONDS
            )
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            raise _Answer("502 Bad Gateway", "The tunnel didn't respond.") from None
        status = head.split(b" ", 2)[1:2]
        if status != [b"200"]:
            raise _Answer("502 Bad Gateway", "The tunnel couldn't connect to that address.")

    def _refused(self, request: _Request | None, refusal: Refusal) -> None:
        with self._lock:
            run = self._runs.get(request.run) if request and request.run else None
            if run is not None:
                run.refused.append(refusal)

    def _count(self, request: _Request | None, tally: _Tally) -> None:
        with self._lock:
            run = self._runs.get(request.run) if request and request.run else None
            if run is not None:
                run.connections += 1
                run.sent += tally.sent
                run.received += tally.received


def _add(tally: _Tally, *, sent: int = 0, received: int = 0) -> None:
    tally.sent += sent
    tally.received += received


TOOL_PROXY = ToolProxy()


__all__ = [
    "CONNECT_TIMEOUT_SECONDS",
    "HEAD_LIMIT",
    "REFUSED_STATUS",
    "SAFE_SCHEMES",
    "TOOL_PROXY",
    "Dialer",
    "Refusal",
    "Resolver",
    "ToolProxy",
    "Traffic",
    "UrlRejected",
    "address_is_public",
    "literal_address",
    "named_here",
    "refusal_of",
]
