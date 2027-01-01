# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: Python's Windows event loop closes a listening socket on the first accept that raises

from __future__ import annotations

import asyncio
from typing import Any

from sift.kernel.log import get_logger

log = get_logger(__name__)

ACCEPT_FAILED = "Accept failed on a socket"
TRIES = 5

_server: Any = None

_also: dict[int, str] = {}


def rearm(server: Any) -> None:
    global _server
    _server = server


def accept_failed(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> bool:
    if _server is None or not str(context.get("message", "")).startswith(ACCEPT_FAILED):
        return False
    log.warning("listener.accept_failed", error=repr(context.get("exception")))
    host, port = _closed(_server.config, context)
    loop.create_task(listen_again(_server, host, port), name="listener.rearm")
    return True


def _closed(config: Any, context: dict[str, Any]) -> tuple[str, int]:
    try:
        port = int(context["socket"].getsockname()[1])
    except (KeyError, AttributeError, OSError, IndexError, TypeError, ValueError):
        port = config.port
    return (_also[port], port) if port in _also else (config.host, config.port)


def also_listen(server: Any, host: str, port: int) -> None:
    _also[port] = host
    startup = server.startup

    async def startup_then_listen(sockets: Any = None) -> None:
        await startup(sockets=sockets)
        if server.started:
            asyncio.get_running_loop().create_task(
                listen_again(server, host, port, said="listener.outside_open"),
                name="listener.outside",
            )

    server.startup = startup_then_listen


async def listen_again(
    server: Any, host: str | None = None, port: int | None = None, *, said: str = "listener.rearmed"
) -> bool:
    config = server.config
    host = config.host if host is None else host
    port = config.port if port is None else port

    def create_protocol(_loop: asyncio.AbstractEventLoop | None = None) -> asyncio.Protocol:
        return config.http_protocol_class(  # type: ignore[no-any-return]
            config=config,
            server_state=server.server_state,
            app_state=server.lifespan.state,
            _loop=_loop,
        )

    loop = asyncio.get_running_loop()
    for attempt in range(1, TRIES + 1):
        try:
            made = await loop.create_server(
                create_protocol,
                host=host,
                port=port,
                ssl=config.ssl,
                backlog=config.backlog,
            )
        except OSError as exc:
            log.warning("listener.rearm_failed", port=port, attempt=attempt, error=str(exc))
            await asyncio.sleep(attempt)
            continue
        server.servers.append(made)
        log.info(said, port=port, attempt=attempt)
        return True
    log.error("listener.gave_up", port=port)
    return False
