# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server lets go of a connection whose headers do not come, and of one too many: each attack
is made over real sockets against the server as `main.server_config` sets it up."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn
import websockets

from sift import main as sift_main
from sift.kernel import connections
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until

pytestmark = pytest.mark.unit

_ASKED = b"GET / HTTP/1.1\r\nHost: sift.example\r\n"


async def _slow_app(scope: Any, receive: Any, send: Any) -> None:
    """Answers `ok`, after a wait longer than the headers' deadline where the path asks for one;
    a socket is accepted and answers each message with the same words."""
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})
        while (said := await receive())["type"] == "websocket.receive":
            await send({"type": "websocket.send", "text": said["text"]})
        return
    if scope["path"] == "/slow":
        await asyncio.sleep(0.6)
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.fixture
async def port(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[int]:
    """A server on loopback speaking the protocol Sift's own server is configured with."""
    monkeypatch.setattr(connections, "HEADERS_SECONDS", 0.3)
    monkeypatch.setattr(connections, "CONNECTIONS_AT_ONCE", 4)
    ours = sift_main.server_config(SimpleNamespace(host="127.0.0.1", port=0))  # type: ignore[arg-type]
    server = uvicorn.Server(
        uvicorn.Config(
            _slow_app, host="127.0.0.1", port=0, http=ours.http, lifespan="off", log_config=None
        )
    )
    serving = asyncio.create_task(server.serve())
    # The server's own flag: it has no event to wait on.
    while not server.started:  # noqa: ASYNC110
        await asyncio.sleep(0.01)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    await serving


async def _closed(reader: asyncio.StreamReader) -> bool:
    """Whether the server ended the connection, sending nothing."""
    try:
        return await asyncio.wait_for(reader.read(), EVENTUALLY_SECONDS) == b""
    except (TimeoutError, ConnectionError) as ended:
        return isinstance(ended, ConnectionError)


async def _answer(port: int, asked: bytes = _ASKED + b"Connection: close\r\n\r\n") -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(asked)
    try:
        return await asyncio.wait_for(reader.read(), EVENTUALLY_SECONDS)
    finally:
        writer.close()


async def test_a_connection_that_never_finishes_its_headers_is_let_go(port: int) -> None:
    """The attack: headers sent a byte at a time and never ended, which holds a connection open."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(_ASKED)

    async def drip() -> None:
        while True:
            writer.write(b"X-A: b\r\n")
            await asyncio.sleep(0.05)

    dripping = asyncio.create_task(drip())
    try:
        assert await _closed(reader)
    finally:
        dripping.cancel()
        writer.close()


async def test_a_connection_that_says_nothing_is_let_go(port: int) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        assert await _closed(reader)
    finally:
        writer.close()


async def test_headers_held_back_after_an_answer_are_let_go_too(port: int) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(_ASKED + b"\r\n")
    assert b"200 OK" in await reader.readuntil(b"ok\r\n0\r\n\r\n")
    writer.write(_ASKED)
    try:
        assert await _closed(reader)
    finally:
        writer.close()


async def test_an_answer_that_takes_longer_than_the_headers_may_still_comes(port: int) -> None:
    answer = await _answer(port, b"GET /slow HTTP/1.1\r\nHost: s\r\nConnection: close\r\n\r\n")
    assert answer.startswith(b"HTTP/1.1 200 OK") and b"\r\nok\r\n" in answer


async def test_a_socket_outlives_the_headers_deadline(port: int) -> None:
    async with websockets.connect(f"ws://127.0.0.1:{port}/live") as socket:
        await asyncio.sleep(0.6)
        await socket.send("still here")
        assert await asyncio.wait_for(socket.recv(), EVENTUALLY_SECONDS) == "still here"


async def test_one_connection_too_many_is_closed_unread_and_room_comes_back(port: int) -> None:
    """The attack: connections opened and held until the server has none left for anybody."""

    async def room_again() -> bool:
        with contextlib.suppress(ConnectionError):
            return (await _answer(port)).startswith(b"HTTP/1.1 200 OK")
        return False

    monkey = pytest.MonkeyPatch()
    # Held open by the attacker for as long as the test runs.
    monkey.setattr(connections, "HEADERS_SECONDS", HELD_SECONDS)
    try:
        held = [await asyncio.open_connection("127.0.0.1", port) for _ in range(4)]
        await asyncio.sleep(0.1)

        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(_ASKED + b"\r\n")
        assert await _closed(reader)
        writer.close()

        held[0][1].close()
        await until(room_again, "room for a connection after one closed")
    finally:
        monkey.undo()
        for _reader, open_writer in held:
            open_writer.close()
