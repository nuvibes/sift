# SPDX-License-Identifier: AGPL-3.0-or-later
"""How large a request's body may be, counted as it arrives rather than as it was declared."""

from __future__ import annotations

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sift.kernel.front_door import came_from_outside

#: Everything but an upload is a small JSON document.
MAX_BODY_BYTES = 1024 * 1024
#: An upload from outside is a picture for a cover; the large ones are done at home.
MAX_OUTSIDE_UPLOAD_BYTES = 32 * 1024 * 1024


class _TooLarge(Exception):
    """Raised out of `receive`, so the route stops reading where the cap is."""


def _cap_for(connection: HTTPConnection) -> int | None:
    """The cap on this request, or None for an upload on the local network."""
    if not connection.headers.get("content-type", "").startswith("multipart/form-data"):
        return MAX_BODY_BYTES
    return MAX_OUTSIDE_UPLOAD_BYTES if came_from_outside(connection) else None


class _Counted:
    """One request's two ends, its body counted and its answer held back once it is too large."""

    def __init__(self, receive: Receive, send: Send, cap: int) -> None:
        self._receive, self._send, self._cap = receive, send, cap
        self._arrived = 0
        self.over = self.answering = False

    async def receive(self) -> Message:
        message = await self._receive()
        self._arrived += len(message.get("body", b""))
        if self._arrived > self._cap:
            self.over = True
            raise _TooLarge
        return message

    async def send(self, message: Message) -> None:
        # A route that turned the stop into an answer of its own is not let give it.
        if self.over and not self.answering:
            return
        self.answering = True
        await self._send(message)


class BodyCap:
    """The middleware: refuses a body past its cap, whether or not its length was given."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        connection = HTTPConnection(scope) if scope["type"] == "http" else None
        cap = None if connection is None else _cap_for(connection)
        if connection is None or cap is None:
            await self.app(scope, receive, send)
            return
        refusal = JSONResponse({"detail": "Request body too large."}, status_code=413)
        declared = connection.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > cap:
            await refusal(scope, receive, send)
            return
        counted = _Counted(receive, send, cap)
        try:
            await self.app(scope, counted.receive, counted.send)
        except Exception:
            if not counted.over:
                raise
        if counted.over and not counted.answering:
            await refusal(scope, receive, send)
