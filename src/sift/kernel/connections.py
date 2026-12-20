# SPDX-License-Identifier: AGPL-3.0-or-later
"""The web server's bounds on a connection before it is a request: how long its headers may take,
and how many connections are open at once.

The server's own concurrency limit is not used: it answers at the end of the headers, so it never
refuses a connection that withholds them, and it counts those against everybody else."""

from __future__ import annotations

import asyncio
from typing import Any

from uvicorn.protocols.http.httptools_impl import HttpToolsProtocol

from sift.kernel.log import hashed, security_event

#: How long a request's headers may take, from the connection opening or from the first byte
#: after an answer. A body and an answer take as long as they take.
HEADERS_SECONDS = 10.0

#: Connections open together, sockets included: ten callers each holding the most requests one
#: caller may (`front_door.CALLER_OPEN`), and room.
CONNECTIONS_AT_ONCE = 1024


class BoundedProtocol(HttpToolsProtocol):
    """The server's HTTP connection, let go when its headers do not come or there are too many."""

    _headers_due: asyncio.TimerHandle | None = None

    def connection_made(self, transport: asyncio.Transport) -> None:  # type: ignore[override]
        if len(self.connections) >= CONNECTIONS_AT_ONCE:
            security_event("door.too_many_connections", caller=_address(transport))
            # Held so the loss that follows finds it; never counted, never read.
            self.transport = transport
            transport.abort()
            return
        super().connection_made(transport)
        self._expect_headers()

    def data_received(self, data: bytes) -> None:
        if self._headers_due is None and (self.cycle is None or self.cycle.response_complete):
            self._expect_headers()
        super().data_received(data)

    def on_headers_complete(self) -> None:
        self._headers_came()
        super().on_headers_complete()

    def connection_lost(self, exc: Exception | None) -> None:
        self._headers_came()
        super().connection_lost(exc)

    def _expect_headers(self) -> None:
        self._headers_due = self.loop.call_later(HEADERS_SECONDS, self._headers_late)

    def _headers_came(self) -> None:
        if self._headers_due is not None:
            self._headers_due.cancel()
            self._headers_due = None

    def _headers_late(self) -> None:
        self._headers_due = None
        security_event("door.slow_headers", caller=_address(self.transport))
        self.transport.close()


def _address(transport: asyncio.BaseTransport) -> str:
    """Who is on the other end, as a digest: enough to tell callers apart in the log."""
    peer: Any = transport.get_extra_info("peername", ("",))
    return hashed(str(peer[0]))


__all__ = ["CONNECTIONS_AT_ONCE", "HEADERS_SECONDS", "BoundedProtocol"]
