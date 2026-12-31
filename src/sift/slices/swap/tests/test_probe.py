# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tunnel speed probe on loopback: a hosted sink counts what a send pushes, and takes only a
connection that opens with its secret."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import pytest

from sift.kernel.tunnels import DIRECT, EgressRouter, TunnelError
from sift.slices.swap.probe import SECONDS_CAP, SECRET_BYTES, Probes
from sift.testing.eventually import until


class _Hosting:
    def __init__(self, port: int) -> None:
        self.public_ipv4, self.external_port = "127.0.0.1", port


class _Hoster:
    """Hosts on loopback: the sink's own port is the public one."""

    def __init__(self) -> None:
        self.stopped: list[str] = []

    async def host_on(
        self, tunnel_id: str, *, target_port: int, master_key: bytes, **_: Any
    ) -> Any:
        return _Hosting(target_port)

    async def stop_hosting(self, tunnel_id: str) -> None:
        self.stopped.append(tunnel_id)


async def _piped(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    with contextlib.suppress(OSError):
        while data := await reader.read(1 << 16):
            writer.write(data)
            await writer.drain()
    writer.close()


class Tunnel:
    """A tunnel up on loopback: its proxy carries to this machine alone, whatever is asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    async def _carry(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        target = head.split()[1].decode()
        self.asked.append(target)
        host, _, port = target.rpartition(":")
        if host != "127.0.0.1":
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            writer.close()
            return
        far_reader, far_writer = await asyncio.open_connection(host, int(port))
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await asyncio.gather(_piped(reader, far_writer), _piped(far_reader, writer))

    @contextlib.asynccontextmanager
    async def through(self, route: str | None) -> AsyncIterator[str | None]:
        server = await asyncio.start_server(self._carry, "127.0.0.1", 0)
        try:
            yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        finally:
            server.close()


@pytest.mark.asyncio
async def test_a_send_through_the_probe_is_counted_by_the_sink() -> None:
    hoster = _Hoster()
    probes = Probes(hoster, Tunnel())
    sink = await probes.host("t1", b"k" * 32, seconds=SECONDS_CAP)
    try:
        sent = await probes.send("t1", sink.address, sink.external_port, sink.secret, 1, 2)
        assert sent.streams == 2 and sent.failed == 0 and sent.sent > 0
        reading = probes.reading("t1")
        assert reading is not None
        await until(lambda: reading.received >= sent.sent, "every byte sent read by the sink")
        assert reading.connections == 2 and reading.refused == 0
        assert reading.received == sent.sent
        assert reading.rate_bps is not None and reading.rate_bps > 0
    finally:
        await probes.stop("t1")
    assert hoster.stopped == ["t1"] and probes.reading("t1") is None


@pytest.mark.asyncio
async def test_a_connection_without_the_secret_is_refused_and_counts_nothing() -> None:
    probes = Probes(_Hoster(), Tunnel())
    sink = await probes.host("t2", b"k" * 32, seconds=SECONDS_CAP)
    try:
        sent = await probes.send("t2", sink.address, sink.external_port, bytes(SECRET_BYTES), 1, 1)
        reading = probes.reading("t2")
        assert reading is not None
        await until(lambda: reading.refused, "the connection refused")
        assert reading.refused == 1 and reading.received == 0
        assert sent.streams == 1
    finally:
        await probes.stop("t2")


@pytest.mark.asyncio
async def test_a_sink_closes_itself_when_its_seconds_are_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.swap import probe as module

    monkeypatch.setattr(module, "_GRACE_SECONDS", 0.0)
    hoster = _Hoster()
    probes = Probes(hoster, Tunnel())
    sink = await probes.host("t3", b"k" * 32, seconds=1)
    await until(lambda: hoster.stopped, "the sink closed itself")
    assert sink.done and hoster.stopped == ["t3"]
    await probes.stop("t3")


class _Refused(_Hoster):
    async def host_on(
        self, tunnel_id: str, *, target_port: int, master_key: bytes, **_: Any
    ) -> Any:
        raise RuntimeError("no mapping")


class _Proxied(Tunnel):
    """A proxy address of a scheme the probe cannot dial through."""

    @contextlib.asynccontextmanager
    async def through(self, route: str | None) -> AsyncIterator[str | None]:
        yield "socks5://127.0.0.1:1"


@pytest.mark.asyncio
async def test_a_sink_that_could_not_be_hosted_closes_its_listener() -> None:
    probes = Probes(_Refused(), Tunnel())
    with pytest.raises(RuntimeError):
        await probes.host("t4", b"k" * 32, seconds=SECONDS_CAP)
    assert probes.reading("t4") is None


@pytest.mark.asyncio
async def test_a_sink_with_nothing_yet_has_no_rate_and_refuses_a_short_opening() -> None:
    probes = Probes(_Hoster(), Tunnel())
    sink = await probes.host("t5", b"k" * 32, seconds=SECONDS_CAP)
    try:
        assert sink.rate_bps is None
        _reader, writer = await asyncio.open_connection("127.0.0.1", sink.external_port)
        writer.write(b"short")
        writer.close()
        await writer.wait_closed()
        await until(lambda: sink.refused, "the short opening refused")
        assert sink.refused == 1 and sink.connections == 0 and sink.received == 0
    finally:
        await probes.stop("t5")


@pytest.mark.asyncio
async def test_a_sink_that_is_done_stops_counting_a_sender_still_sending() -> None:
    probes = Probes(_Hoster(), Tunnel())
    sink = await probes.host("t6", b"k" * 32, seconds=SECONDS_CAP)
    _reader, writer = await asyncio.open_connection("127.0.0.1", sink.external_port)
    try:
        writer.write(sink.secret)
        await writer.drain()
        await until(lambda: sink.connections, "the sender let in")
        sink.done = True
        writer.write(b"x" * 1024)
        await writer.drain()
        await asyncio.sleep(0.1)
        counted = sink.received
        writer.write(b"y" * 1024)
        await writer.drain()
        await asyncio.sleep(0.1)
        assert sink.received == counted <= 1024
    finally:
        writer.close()
        await probes.stop("t6")


@pytest.mark.asyncio
@pytest.mark.regression
async def test_a_send_with_no_tunnel_connects_to_nobody() -> None:
    """The app's own router answers "no proxy" for the direct route. Dialed so, the other device
    would see this one's own address."""
    probes = Probes(_Hoster(), EgressRouter({}))
    sink = await probes.host("t8", b"k" * 32, seconds=SECONDS_CAP)
    try:
        with pytest.raises(TunnelError):
            await probes.send(DIRECT, sink.address, sink.external_port, sink.secret, 1, 1)
        assert sink.connections == 0 and sink.received == 0
    finally:
        await probes.stop("t8")


@pytest.mark.asyncio
async def test_a_send_through_a_proxy_sift_cannot_use_fails_every_stream() -> None:
    probes = Probes(_Hoster(), _Proxied())
    sent = await probes.send("t7", "127.0.0.1", 1, bytes(SECRET_BYTES), 1, 3)
    assert (sent.streams, sent.failed, sent.sent) == (3, 3, 0)
