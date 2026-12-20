# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stash-box picture is fetched through redirects; a redirect to this machine fetches nothing.

The adapter is given the session it is wired with, and the servers are real, on loopback."""

from __future__ import annotations

import asyncio

import pytest

from sift.kernel.public_net import address_is_public
from sift.slices.download.sources import net
from sift.slices.download.sources.net import guarded_session
from sift.slices.stash_boxes.adapter import Box, StashBoxAdapter

_PICTURE = b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: 3\r\n\r\npng"


async def _answering(host: str, answer: bytes) -> tuple[asyncio.Server, int, list[str]]:
    seen: list[str] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head.split(b"\r\n", 1)[0].decode())
        writer.write(answer)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(serve, host, 0)
    return server, server.sockets[0].getsockname()[1], seen


@pytest.mark.parametrize("inner", ["127.0.0.1", "localhost"])
async def test_a_box_that_redirects_its_picture_to_this_machine_gets_nothing(
    monkeypatch: pytest.MonkeyPatch, inner: str
) -> None:
    # The stand-in for the box's public host is 127.0.0.2; every other loopback address is private.
    monkeypatch.setattr(
        net,
        "address_is_public",
        lambda address: address == "127.0.0.2" or address_is_public(address),
    )
    private, private_port, private_seen = await _answering("127.0.0.1", _PICTURE)
    sent = f"HTTP/1.1 302 Found\r\nLocation: http://{inner}:{private_port}/private.png\r\n"
    box_server, port, box_seen = await _answering(
        "127.0.0.2", sent.encode() + b"Content-Length: 0\r\n\r\n"
    )
    box = Box(id="box-1", name="A box", endpoint=f"http://127.0.0.2:{port}/graphql", api_key=None)
    try:
        got = await StashBoxAdapter(guarded_session).picture(
            box, f"http://127.0.0.2:{port}/picture.png"
        )
    finally:
        private.close()
        box_server.close()

    assert got is None
    assert box_seen == ["GET /picture.png HTTP/1.1"]
    assert private_seen == []


async def test_a_picture_the_box_serves_itself_still_comes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        net,
        "address_is_public",
        lambda address: address == "127.0.0.2" or address_is_public(address),
    )
    box_server, port, _seen = await _answering("127.0.0.2", _PICTURE)
    box = Box(id="box-1", name="A box", endpoint=f"http://127.0.0.2:{port}/graphql", api_key=None)
    try:
        got = await StashBoxAdapter(guarded_session).picture(
            box, f"http://127.0.0.2:{port}/picture.png"
        )
    finally:
        box_server.close()

    assert got == (b"png", "image/png")
