# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: FastAPI reads a whole form before the route it is for can refuse the caller

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.routing import compile_path
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from sift.kernel.access import Viewer
from sift.kernel.covers import COVER_PICTURE_MAX_BYTES
from sift.kernel.wiring import Part, part_or_none

MAX_BODY_BYTES = 1024 * 1024

FORM_ROOM = 64 * 1024

_GIB = 1024 * 1024 * 1024
_MIB = 1024 * 1024

COVER = COVER_PICTURE_MAX_BYTES + FORM_ROOM
RECAP_FRAMES = 400 * _MIB + FORM_ROOM
FACE_PACK = 256 * _MIB
FACE_FOLDER = 8 * _GIB + 32 * _MIB
LARGE_FILE = 256 * _GIB


@dataclass(frozen=True, slots=True)
class Upload:
    method: str
    path: str
    most: int
    guests: bool = False
    _shape: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_shape", compile_path(self.path)[0])

    def answers(self, method: str, path: str) -> bool:
        return method == self.method and self._shape.match(path) is not None


UPLOADS: tuple[Upload, ...] = (
    Upload("POST", "/api/backup/restore", LARGE_FILE),
    Upload("POST", "/api/libraries/import", LARGE_FILE),
    Upload("POST", "/api/capture/import/file", LARGE_FILE),
    Upload("POST", "/api/capture/import/clipboard", LARGE_FILE),
    Upload("POST", "/api/faces/packs/import", FACE_PACK),
    Upload("POST", "/api/faces/references/folder", FACE_FOLDER),
    Upload("POST", "/api/insights/recaps/{recap_id}/video", RECAP_FRAMES, guests=True),
    Upload("POST", "/api/collections/{collection_id}/cover-picture", COVER),
    Upload("POST", "/api/people/{person_id}/cover-picture", COVER),
    Upload("POST", "/api/sites/{site_id}/cover-picture", COVER),
    Upload("POST", "/api/photo-sets/{photo_set_id}/cover-picture", COVER),
    Upload("POST", "/api/songs/{song_id}/cover-picture", COVER),
    Upload("POST", "/api/tags/{tag_id}/cover-picture", COVER),
)

SIGNED_IN: Part[Callable[[HTTPConnection], Awaitable[Viewer | None]]] = Part("signed_in")

STALL_SECONDS = 60.0
LEAST_BYTES_PER_SECOND = 1024


def upload_of(method: str, path: str) -> Upload | None:
    return next((one for one in UPLOADS if one.answers(method, path)), None)


async def _cap_for(connection: HTTPConnection, method: str, path: str) -> tuple[int, Viewer | None]:
    upload = upload_of(method, path)
    if upload is None:
        return MAX_BODY_BYTES, None
    signed_in = part_or_none(connection, SIGNED_IN)
    viewer = None if signed_in is None else await signed_in(connection)
    if viewer is None or not (viewer.is_admin or upload.guests):
        return MAX_BODY_BYTES, None
    return upload.most, viewer


class _Stopped(Exception):
    pass


class _Counted:
    def __init__(self, receive: Receive, send: Send, cap: int, clock: Callable[[], float]) -> None:
        self._receive, self._send, self._cap, self._clock = receive, send, cap, clock
        self._arrived = 0
        self._began = clock()
        self._whole = False
        self.over = self.late = self.answering = False

    def _time_left(self) -> float:
        allowed = STALL_SECONDS + self._arrived / LEAST_BYTES_PER_SECOND
        return max(0.0, self._began + allowed - self._clock())

    async def receive(self) -> Message:
        if self._whole:
            return await self._receive()
        left = self._time_left()
        try:
            if left <= 0:
                raise TimeoutError
            async with asyncio.timeout(min(STALL_SECONDS, left)):
                message = await self._receive()
        except TimeoutError:
            self.late = True
            raise _Stopped from None
        self._arrived += len(message.get("body", b""))
        self._whole = message["type"] != "http.request" or not message.get("more_body", False)
        if self._arrived > self._cap:
            self.over = True
            raise _Stopped
        return message

    @property
    def stopped(self) -> bool:
        return self.over or self.late

    async def send(self, message: Message) -> None:
        if self.stopped and not self.answering:
            return
        self.answering = True
        await self._send(message)


TOO_LARGE = "This upload is too large."
TOO_SLOW = "The upload timed out. Try again."
ONE_AT_A_TIME = (
    "You can only upload one file at a time. Wait for the current upload to finish, then try again."
)


def _refusal(status: int, words: str) -> JSONResponse:
    return JSONResponse({"detail": words}, status_code=status, headers={"connection": "close"})


class BodyCap:
    def __init__(self, app: ASGIApp, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.app = app
        self._clock = clock
        self._uploading: set[str] = set()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        connection = HTTPConnection(scope)
        cap, sender = await _cap_for(
            connection, str(scope.get("method", "GET")), str(scope["path"])
        )
        if sender is None or sender.is_admin:
            await self._counted(connection, cap, scope, receive, send)
        elif sender.id in self._uploading:
            await _refusal(429, ONE_AT_A_TIME)(scope, receive, send)
        else:
            self._uploading.add(sender.id)
            try:
                await self._counted(connection, cap, scope, receive, send)
            finally:
                self._uploading.discard(sender.id)

    async def _counted(
        self, connection: HTTPConnection, cap: int, scope: Scope, receive: Receive, send: Send
    ) -> None:
        declared = connection.headers.get("content-length", "")
        if declared.isdecimal() and int(declared) > cap:
            await _refusal(413, TOO_LARGE)(scope, receive, send)
            return
        counted = _Counted(receive, send, cap, self._clock)
        try:
            await self.app(scope, counted.receive, counted.send)
        except Exception:
            if not counted.stopped:
                raise
        if counted.stopped and not counted.answering:
            refusal = _refusal(413, TOO_LARGE) if counted.over else _refusal(408, TOO_SLOW)
            await refusal(scope, receive, send)
