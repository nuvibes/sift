# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sift.kernel.log import get_logger

log = get_logger(__name__)

_VERSION = 0
_OP_PUBLIC_ADDRESS = 0
_OP_MAP_TCP = 2
_REPLY = 128
_PUBLIC_REPLY_SIZE = 12
_MAP_REPLY_SIZE = 16

FIRST_WAIT_SECONDS = 0.5
LONGEST_WAIT = 4
TRIES = 3
WAKING_TRIES = 11
LEASE_SECONDS = 60
RENEW_EVERY_SECONDS = 30.0
RENEW_AGAIN_SECONDS = 5.0
RENEW_AGAIN_PAST_LEASE = 3
RENEW_ASKS_AGAIN = (
    int((LEASE_SECONDS - RENEW_EVERY_SECONDS) // RENEW_AGAIN_SECONDS) + RENEW_AGAIN_PAST_LEASE
)

_RESULTS = {
    1: "unsupported version",
    2: "not authorized",
    3: "network failure",
    4: "out of resources",
    5: "unsupported opcode",
}

SOCKET = "socket"
PROXY = "proxy"
GATEWAY = "gateway"
ANSWER = "answer"

_PORT_UNREACHABLE = 1234


def _nobody_there(exc: Exception) -> bool:
    if isinstance(exc, ConnectionRefusedError | ConnectionResetError):
        return True
    return getattr(exc, "winerror", None) == _PORT_UNREACHABLE


def _named(exc: Exception) -> str:
    code = getattr(exc, "winerror", None)
    return type(exc).__name__ if code is None else f"{type(exc).__name__} {code}"


class NatPmpError(Exception):
    def __init__(
        self,
        message: str,
        *,
        kind: str = "no_answer",
        hop: str = GATEWAY,
        result: int | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.hop = hop
        self.result = result


@dataclass(slots=True)
class _Trace:
    allowed: int
    step: str = "address"
    tries: int = 0
    stray: int = 0
    heard: str | None = None


@dataclass(frozen=True, slots=True)
class Mapped:
    public: str
    external_port: int
    lifetime: int

    def same_place(self, other: Mapped) -> bool:
        return (self.public, self.external_port) == (other.public, other.external_port)


class _Replies(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.received: asyncio.Queue[bytes] = asyncio.Queue()
        self.stray = 0
        self.heard: str | None = None
        self.unreachable = False

    def datagram_received(self, data: bytes, addr: tuple[str | object, int]) -> None:
        self.received.put_nowait(data)

    def error_received(self, exc: Exception) -> None:
        # quirk: Windows reports a UDP port with nothing on it at the next receive, not at the send
        self.heard = _named(exc)
        self.unreachable = self.unreachable or _nobody_there(exc)


class NatPmp:
    def __init__(
        self,
        port: int,
        *,
        host: str = "127.0.0.1",
        first_wait: float = FIRST_WAIT_SECONDS,
        tries: int = TRIES,
        waking_tries: int = WAKING_TRIES,
        tunnel: str = "",
    ) -> None:
        self._where = (host, port)
        self._first_wait = first_wait
        self._tries = tries
        self._waking_tries = waking_tries
        self._tunnel = tunnel

    async def public_address(self) -> str:
        return await self._public_address(_Trace(allowed=self._waking_tries))

    async def _public_address(self, trace: _Trace) -> str:
        reply = await self._ask(
            struct.pack("!BB", _VERSION, _OP_PUBLIC_ADDRESS),
            _OP_PUBLIC_ADDRESS,
            _PUBLIC_REPLY_SIZE,
            trace,
        )
        return str(ipaddress.IPv4Address(reply[8:12]))

    async def map_tcp(
        self,
        internal_port: int,
        external_requested: int = 0,
        lifetime: int = LEASE_SECONDS,
        *,
        renewing: bool = False,
    ) -> Mapped:
        asked_at = time.time()
        started = time.monotonic()
        trace = _Trace(allowed=self._tries if renewing else self._waking_tries)
        try:
            answer = await self._map(internal_port, external_requested, lifetime, trace)
        except NatPmpError as exc:
            log.warning(
                "tunnel.port",
                tunnel=self._tunnel,
                renewal=renewing,
                asked_at=round(asked_at, 3),
                took_ms=_since(started),
                outcome="refused",
                hop=exc.hop,
                kind=exc.kind,
                step=trace.step,
                tries=trace.tries,
                result=exc.result,
                result_name=None if exc.result is None else _RESULTS.get(exc.result, "unknown"),
                heard=trace.heard,
                stray=trace.stray,
            )
            raise
        log.info(
            "tunnel.port",
            tunnel=self._tunnel,
            renewal=renewing,
            asked_at=round(asked_at, 3),
            took_ms=_since(started),
            outcome="given",
            tries=trace.tries,
            lifetime=answer.lifetime,
        )
        return answer

    async def _map(
        self, internal_port: int, external_requested: int, lifetime: int, trace: _Trace
    ) -> Mapped:
        public = await self._public_address(trace)
        trace.step = "map"
        question = struct.pack(
            "!BBHHHI", _VERSION, _OP_MAP_TCP, 0, internal_port, external_requested, lifetime
        )
        reply = await self._ask(question, _OP_MAP_TCP, _MAP_REPLY_SIZE, trace)
        inside, external, granted = struct.unpack("!HHI", reply[8:16])
        if inside != internal_port or external == 0 or granted == 0:
            raise NatPmpError(
                "the provider's answer maps nothing to the port that was asked for",
                kind="maps_nothing",
                hop=ANSWER,
            )
        return Mapped(public=public, external_port=external, lifetime=granted)

    async def _ask(self, question: bytes, opcode: int, size: int, trace: _Trace) -> bytes:
        trace.tries = 0
        trace.stray = 0
        transport, replies = await self._open(trace)
        try:
            wait = self._first_wait
            for attempt in range(trace.allowed):
                if attempt:
                    # quirk: A Windows UDP socket that has heard port unreachable never reads again
                    _close(transport, replies, trace)
                    transport, replies = await self._open(trace)
                transport.sendto(question)
                trace.tries += 1
                reply = await self._answer(replies, opcode, size, wait)
                if reply is not None:
                    return reply
                wait = min(wait * 2, self._first_wait * LONGEST_WAIT)
        finally:
            _close(transport, replies, trace)
        if replies.unreachable:
            raise NatPmpError(
                "no answer from the provider, because nothing listens on the tunnel's relay",
                kind="relay_closed",
                hop=PROXY,
            )
        if trace.stray:
            raise NatPmpError("no answer from the provider", kind="not_an_answer", hop=ANSWER)
        raise NatPmpError("no answer from the provider", kind="no_answer", hop=GATEWAY)

    async def _open(self, trace: _Trace) -> tuple[asyncio.DatagramTransport, _Replies]:
        loop = asyncio.get_running_loop()
        try:
            return await loop.create_datagram_endpoint(_Replies, remote_addr=self._where)
        except OSError as exc:
            trace.heard = _named(exc)
            raise NatPmpError(
                "no port to ask the provider from, because the computer running Sift refused one",
                kind="no_socket",
                hop=SOCKET,
            ) from exc

    @staticmethod
    async def _answer(replies: _Replies, opcode: int, size: int, wait: float) -> bytes | None:
        try:
            async with asyncio.timeout(wait):
                while True:
                    data = await replies.received.get()
                    if len(data) < size or data[0] != _VERSION or data[1] != _REPLY + opcode:
                        replies.stray += 1
                        continue
                    (result,) = struct.unpack("!H", data[2:4])
                    if result != 0:
                        raise NatPmpError(
                            f"the provider refused: {_RESULTS.get(result, result)}",
                            kind="refused",
                            hop=ANSWER,
                            result=result,
                        )
                    return data
        except TimeoutError:
            return None


def _close(transport: asyncio.DatagramTransport, replies: _Replies, trace: _Trace) -> None:
    trace.stray += replies.stray
    replies.stray = 0
    trace.heard = replies.heard or trace.heard
    transport.close()


def _since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


Moved = Callable[[Mapped], Awaitable[None]]
Failed = Callable[[NatPmpError], Awaitable[None]]


class Renewal:
    def __init__(
        self,
        client: NatPmp,
        internal_port: int,
        mapped: Mapped,
        *,
        on_moved: Moved,
        on_failed: Failed,
        every: float = RENEW_EVERY_SECONDS,
        lifetime: int = LEASE_SECONDS,
        asks_again: int = RENEW_ASKS_AGAIN,
        again_every: float = RENEW_AGAIN_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._client = client
        self._internal_port = internal_port
        self._current = mapped
        self._on_moved = on_moved
        self._on_failed = on_failed
        self._every = every
        self._lifetime = lifetime
        self._asks_again = asks_again
        self._again_every = again_every
        self._sleep = sleep
        self._task: asyncio.Task[None] | None = None

    async def _renewed(self) -> Mapped:
        failed = 0
        while True:
            try:
                return await self._client.map_tcp(
                    self._internal_port,
                    self._current.external_port,
                    self._lifetime,
                    renewing=True,
                )
            except NatPmpError:
                failed += 1
                if failed > self._asks_again:
                    raise
            await self._sleep(self._again_every)

    @property
    def current(self) -> Mapped:
        return self._current

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="natpmp-renewal")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None or task is asyncio.current_task():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _run(self) -> None:
        while True:
            await self._sleep(self._every)
            try:
                fresh = await self._renewed()
            except NatPmpError as exc:
                await self._on_failed(exc)
                return
            moved = not fresh.same_place(self._current)
            self._current = fresh
            if moved:
                await self._on_moved(fresh)


__all__ = [
    "ANSWER",
    "FIRST_WAIT_SECONDS",
    "GATEWAY",
    "LEASE_SECONDS",
    "PROXY",
    "RENEW_AGAIN_PAST_LEASE",
    "RENEW_AGAIN_SECONDS",
    "RENEW_ASKS_AGAIN",
    "RENEW_EVERY_SECONDS",
    "SOCKET",
    "TRIES",
    "WAKING_TRIES",
    "Mapped",
    "NatPmp",
    "NatPmpError",
    "Renewal",
]
