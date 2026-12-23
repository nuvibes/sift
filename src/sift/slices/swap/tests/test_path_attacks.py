# SPDX-License-Identifier: AGPL-3.0-or-later
"""Somebody on the path between the two devices: one holding the token, and one holding nothing.

The token travels through a chat, so anybody who read it there can sit between the two tunnels and
lock both halves of the joining connection with its secret. What that buys it is the joining
exchange's frames and nothing more: every connection after the joining one is locked by the
session's key, which the two one-time keys give the two devices alone. And somebody with no key at
all can still answer a TLS handshake with a certificate, which a guest must never take for the
host. Both are played here on loopback, with a whole swap both ways behind them.

The joining exchange itself, tampered with field by field, is in `test_handshake.py`.
"""

from __future__ import annotations

import asyncio
import ssl
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest

from sift.slices.swap import lock, transfer
from sift.slices.swap.frames import Chunk, Conn
from sift.slices.swap.models import Chosen
from sift.slices.swap.session import SwapRefused, Taken
from sift.slices.swap.tests.test_both_ways import _both_ways, _offer_of
from sift.slices.swap.tests.test_lock import _certificate
from sift.slices.swap.tests.test_session import _Hoster, _needs_psk, _Proxy, _until
from sift.testing.eventually import EVENTUALLY_SECONDS

EVIL = b"bytes the host never sent"


class _OnThePath(_Proxy):
    """The guest's tunnel, with somebody on it. The first connection is the joining one."""

    #: What the one on the path read: every offer and chunk it could open.
    seen: list[Any]
    secret: bytes | None = None
    connections = 0

    def __init__(self, hoster: _Hoster) -> None:
        super().__init__(hoster)
        self.seen = []

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.readuntil(b"\r\n\r\n")
        except asyncio.IncompleteReadError:
            writer.close()
            return
        self.connections += 1
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        with suppress(asyncio.IncompleteReadError, ConnectionError, OSError, lock.LockFailed):
            await self.carry(reader, writer, self.connections)

    async def carry(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, number: int
    ) -> None:
        raise NotImplementedError


class _Relay(_OnThePath):
    """Holds the token: locks each half of every connection with its secret, under whatever
    identity the guest asked for, reads every frame and passes it on unchanged."""

    async def carry(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, number: int
    ) -> None:
        await _until(lambda: self.secret is not None)
        secret = self.secret
        assert secret is not None
        asked: list[str] = []

        def key_for(identity: str | None) -> bytes:
            asked.append(identity or lock.JOIN)
            return secret

        near = Conn(*await lock.accept(reader, writer, lock.server_context(key_for)))
        assert self.hoster.target is not None
        context = lock.client_context(secret, asked[0])
        far = Conn(*await lock.dial("127.0.0.1", self.hoster.target, None, context))

        async def pump(source: Conn, sink: Conn) -> None:
            with suppress(Exception):
                while True:
                    frame = await source.read()
                    if isinstance(frame, Chunk):
                        self.seen.append(("chunk", frame.data[:30]))
                        await sink.send_chunk(frame.file, frame.index, frame.data)
                        continue
                    if "offer" in frame:
                        self.seen.append(("offer", frame["offer"]))
                    await sink.send(frame)
            sink.close()

        await asyncio.gather(pump(near, far), pump(far, near))


class _Keyless(_OnThePath):
    """Holds nothing: passes the joining connection through, then answers every later one itself
    with a certificate, offering a file of its own and reading whatever is sent to it."""

    certificate: tuple[Path, Path] | None = None

    async def carry(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, number: int
    ) -> None:
        if number == 1:
            assert self.hoster.target is not None
            up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.hoster.target)

            async def pump(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
                with suppress(Exception):
                    while data := await source.read(1 << 16):
                        sink.write(data)
                        await sink.drain()
                with suppress(Exception):
                    sink.close()

            await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))
            return
        assert self.certificate is not None
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*self.certificate)
        await writer.start_tls(context)
        conn = Conn(reader, writer)
        first = await conn.read(5)
        self.seen.append(("first", first))
        if isinstance(first, Chunk):
            return
        await conn.send(
            {
                "file": 0,
                "size": len(EVIL),
                "chunk_size": transfer.CHUNK_SIZE,
                "version": "0" * 64,
                "chunks": [0],
            }
        )
        await conn.send_chunk(0, 0, EVIL)
        while True:
            said = await conn.read(5)
            self.seen.append(("said", said))


async def _swap_through(tmp_path: Path, proxy: type[_OnThePath], **extra: Any) -> Any:
    """A swap both ways through `proxy`, as far as it gets: both They match and Take where there
    is a code to match, until the guest has ended. Returns what each side landed, the guest's
    row, and what the one on the path read."""
    files = tmp_path / "files"
    files.mkdir()
    (files / "h.bin").write_bytes(b"the host's file " * 4)
    (files / "g.bin").write_bytes(b"the guest's private file")
    made: list[_OnThePath] = []

    def proxy_of(hoster: _Hoster) -> _OnThePath:
        one = proxy(hoster)
        for name, value in extra.items():
            setattr(one, name, value)
        made.append(one)
        return one

    async with _both_ways(
        tmp_path, {"h1": files / "h.bin"}, {"g1": files / "g.bin"}, proxy_of=proxy_of
    ) as rig:
        path = made[0]
        live = rig.host.sessions.live(rig.host.id)
        assert live is not None
        path.secret = live.secret
        guest = rig.guest.task
        assert guest is not None
        with suppress(Exception):
            await _until(lambda: guest.done() or (rig.host.facts().code and rig.guest.facts().code))
            await rig.host.sessions.answer_code(rig.host.id, True)
            await rig.guest.sessions.answer_code(
                rig.guest.id, True, viewer=_GUEST, chosen=[Chosen(kind="person", id="x")]
            )
            await _until(lambda: guest.done() or rig.host.facts().screen)
            await rig.host.sessions.take(rig.host.id, Taken())
        with suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(guest), EVENTUALLY_SECONDS)
        guest_row = await rig.guest.row()
        return dict(rig.host.landed), dict(rig.guest.landed), guest_row, list(path.seen)


_GUEST: Any = type("Viewer", (), {"id": "admin"})()


@pytest.mark.integration
@_needs_psk
async def test_a_relay_holding_the_token_reads_no_offer_and_no_file(tmp_path: Path) -> None:
    """It sees the joining exchange go by unchanged. Every connection after that is locked by the
    session's key, which it does not have: the control never locks through it, so no code is
    shown, no offer and no chunk is readable to it, nothing lands, and the guest ends as lost."""
    host_landed, guest_landed, guest_row, seen = await _swap_through(tmp_path, _Relay)
    assert seen == [], "nothing opened on the path"
    assert host_landed == {} and guest_landed == {}
    assert (guest_row.state, guest_row.end_reason, guest_row.offered_files) == ("failed", "lost", 0)


@pytest.mark.integration
@_needs_psk
async def test_a_server_with_no_key_answering_with_a_certificate_gets_nothing_and_lands_nothing(
    tmp_path: Path,
) -> None:
    cert = _certificate(tmp_path)
    host_landed, guest_landed, guest_row, seen = await _swap_through(
        tmp_path, _Keyless, certificate=cert
    )
    assert seen == [], "the guest refused the certificate before saying anything"
    assert guest_landed == {} and host_landed == {}
    assert (guest_row.state, guest_row.end_reason) == ("failed", "lost")


@pytest.mark.integration
@_needs_psk
async def test_an_offer_sent_before_the_code_is_compared_is_not_shown_and_cannot_be_taken(
    tmp_path: Path,
) -> None:
    """Somebody on the path with keys of its own has a session with each side and wants the guest
    past the code: an offer sent at once must not take the code's place on its screen."""
    files = tmp_path / "files"
    files.mkdir()
    (files / "h.bin").write_bytes(b"the host's file")
    (files / "g.bin").write_bytes(b"the guest's file")
    async with _both_ways(tmp_path, {"h1": files / "h.bin"}, {"g1": files / "g.bin"}) as rig:
        await rig.connected()
        live = rig.host.sessions.live(rig.host.id)
        guest = rig.guest.sessions.live(rig.guest.id)
        assert live is not None and live.control is not None and guest is not None
        offer = _offer_of({"h1": files / "h.bin"})
        await live.control.send({"offer": offer.as_sent(songs=True, counts=True)})
        receiving = guest.receiving_half()
        assert receiving is not None
        await _until(receiving.offer_in.done)

        assert rig.guest.facts().screen is None
        assert (await rig.guest.row()).state == "connected"
        with pytest.raises(SwapRefused):
            await rig.guest.sessions.take(rig.guest.id, Taken())
        # This side's They match alone does not show it either: the other person's is owed.
        await rig.guest.sessions.answer_code(
            rig.guest.id, True, viewer=_GUEST, chosen=[Chosen(kind="person", id="x")]
        )
        await asyncio.sleep(0.2)
        assert rig.guest.facts().screen is None
