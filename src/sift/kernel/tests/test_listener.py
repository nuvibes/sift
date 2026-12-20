# SPDX-License-Identifier: AGPL-3.0-or-later
"""The listener opened again after the loop closed it."""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import pytest
import uvicorn

from sift.kernel import listener


async def _app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


async def _answers(port: int) -> bool:
    try:
        _, writer = await asyncio.open_connection("127.0.0.1", port)
    except OSError:
        return False
    writer.close()
    return True


@pytest.fixture
async def served() -> Any:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(_app, host="127.0.0.1", port=port, lifespan="off", log_config=None)
    server = uvicorn.Server(config)
    # What `serve` does before `startup`.
    config.load()
    server.lifespan = config.lifespan_class(config)
    await server.startup()
    yield server, port
    await server.shutdown()


async def test_a_closed_listener_is_opened_again_and_answers(served: Any) -> None:
    server, port = served
    assert await _answers(port)
    server.servers[0].close()  # what the Windows loop does on an accept that raised
    await asyncio.sleep(0)
    assert not await _answers(port), "closed, so refused: the fault being guarded against"

    listener.rearm(server)
    loop = asyncio.get_running_loop()
    assert listener.accept_failed(
        loop, {"message": listener.ACCEPT_FAILED, "exception": OSError(64, "gone")}
    )
    for _ in range(50):
        await asyncio.sleep(0.05)
        if await _answers(port):
            break
    assert await _answers(port)
    assert len(server.servers) == 2


async def test_any_other_failure_is_left_to_the_default_handler() -> None:
    listener.rearm(object())
    assert not listener.accept_failed(asyncio.get_running_loop(), {"message": "something else"})
    listener.rearm(None)
    assert not listener.accept_failed(
        asyncio.get_running_loop(), {"message": listener.ACCEPT_FAILED}
    )


async def test_a_port_still_held_is_tried_again_and_then_given_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The closed socket may not have released its port yet: a short wait and another try."""
    tries: list[int] = []

    async def refuses(*_: Any, **__: Any) -> Any:
        tries.append(1)
        raise OSError(98, "address in use")

    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, "create_server", refuses)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds: real_sleep(0))
    monkeypatch.setattr(listener, "TRIES", 2)
    server = uvicorn.Server(
        uvicorn.Config(_app, host="127.0.0.1", port=1, lifespan="off", log_config=None)
    )
    server.config.load()
    server.lifespan = server.config.lifespan_class(server.config)
    server.servers = []
    assert await listener.listen_again(server) is False
    assert len(tries) == 2


# --- the second listener ---------------------------------------------------------------------


async def _port_seen(port: int) -> int:
    """The port the application is told a request came in on."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"GET / HTTP/1.1\r\nhost: x\r\nconnection: close\r\n\r\n")
    await writer.drain()
    answer = await reader.read()
    writer.close()
    return int(answer.split(b"x-port: ")[1].split(b"\r\n")[0])


async def _says_its_port(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope["type"] != "http":
        return
    seen = str(scope["server"][1]).encode()
    await send({"type": "http.response.start", "status": 200, "headers": [(b"x-port", seen)]})
    await send({"type": "http.response.body", "body": b""})


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


async def _second_is_open(server: Any) -> None:
    for _ in range(100):
        if len(server.servers) > 1:
            return
        await asyncio.sleep(0.02)
    raise AssertionError("the second listener never opened")


@pytest.fixture
async def two_listeners(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(listener, "_also", {})
    first, second = _free_port(), _free_port()
    config = uvicorn.Config(
        _says_its_port, host="127.0.0.1", port=first, lifespan="off", log_config=None
    )
    server = uvicorn.Server(config)
    config.load()
    server.lifespan = config.lifespan_class(config)
    listener.also_listen(server, "127.0.0.1", second)
    await server.startup()
    await _second_is_open(server)
    yield server, first, second
    await server.shutdown()


async def test_a_request_is_told_which_listener_it_came_in_on(two_listeners: Any) -> None:
    """What the front door reads: the socket's own port, whatever the request says of itself."""
    _server, first, second = two_listeners
    assert await _port_seen(first) == first
    assert await _port_seen(second) == second


async def test_the_second_listener_is_the_one_opened_again_when_it_is_the_one_closed(
    two_listeners: Any,
) -> None:
    server, first, second = two_listeners
    listener.rearm(server)
    closed = server.servers[1]
    failed = {"message": listener.ACCEPT_FAILED, "socket": closed.sockets[0]}
    assert listener._closed(server.config, failed) == ("127.0.0.1", second)
    assert listener._closed(server.config, {"message": listener.ACCEPT_FAILED}) == (
        "127.0.0.1",
        first,
    )
    closed.close()
    await asyncio.sleep(0)
    assert not await _answers(second)

    assert listener.accept_failed(asyncio.get_running_loop(), failed | {"socket": _Named(second)})
    for _ in range(50):
        await asyncio.sleep(0.05)
        if await _answers(second):
            break
    assert await _port_seen(second) == second
    listener.rearm(None)


class _Named:
    """A socket as the loop's failure names it: closed since, and still saying where it was."""

    def __init__(self, port: int) -> None:
        self._port = port

    def getsockname(self) -> tuple[str, int]:
        return ("127.0.0.1", self._port)


async def test_a_second_port_somebody_else_holds_leaves_the_first_serving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(listener, "_also", {})
    monkeypatch.setattr(listener, "TRIES", 1)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds: real_sleep(0))
    first = _free_port()
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        config = uvicorn.Config(_app, host="127.0.0.1", port=first, lifespan="off", log_config=None)
        server = uvicorn.Server(config)
        config.load()
        server.lifespan = config.lifespan_class(config)
        listener.also_listen(server, "127.0.0.1", held.getsockname()[1])
        await server.startup()
        for _ in range(20):
            await real_sleep(0.01)
        assert await _answers(first)
        assert len(server.servers) == 1
        await server.shutdown()


async def test_a_server_that_did_not_start_opens_no_second_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(listener, "_also", {})
    opened: list[str] = []

    class _Stopped:
        started = False

        async def startup(self, sockets: Any = None) -> None:
            opened.append("its own")

    async def second(*_given: Any, **_said: Any) -> bool:
        opened.append("a second")
        return True

    monkeypatch.setattr(listener, "listen_again", second)
    server = _Stopped()
    listener.also_listen(server, "127.0.0.1", 1)
    await server.startup()
    await asyncio.sleep(0)
    assert opened == ["its own"]
