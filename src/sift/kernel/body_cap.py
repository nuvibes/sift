# SPDX-License-Identifier: AGPL-3.0-or-later
"""How large a request's body may be and how long it may take, counted as it arrives.

Every body is a small JSON document unless its route is one of `UPLOADS`, and even then only once
the request carries the open session of somebody the route is for. The form is read before the
route can refuse its caller, so anybody else's body is read no further than 1 MB.
An upload's form is parsed to temporary files as it arrives, so a large cap costs disk, not memory.
"""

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

#: Everything but an upload is a small JSON document.
MAX_BODY_BYTES = 1024 * 1024

#: A form's own boundaries and headers around the file it carries.
FORM_ROOM = 64 * 1024

_GIB = 1024 * 1024 * 1024
_MIB = 1024 * 1024

#: A cover picture, as the cover reader takes it.
COVER = COVER_PICTURE_MAX_BYTES + FORM_ROOM
#: A recap's frames, as the recap film reads them.
RECAP_FRAMES = 400 * _MIB + FORM_ROOM
#: A face fingerprints file, read whole: vectors and names, far below this for any real library.
FACE_PACK = 256 * _MIB
#: A folder of reference pictures: the folder import's own byte cap, and each file's form headers.
FACE_FOLDER = 8 * _GIB + 32 * _MIB
#: One file imported from a device, or a backup: a long video or a whole library's archive.
LARGE_FILE = 256 * _GIB


@dataclass(frozen=True, slots=True)
class Upload:
    """A route that takes more than a JSON document, and the most it takes."""

    method: str
    path: str
    most: int
    #: Whether a guest may send one too; the rest are an admin's.
    guests: bool = False
    _shape: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # The router's own pattern, so a path it hands this route has this route's cap.
        object.__setattr__(self, "_shape", compile_path(self.path)[0])

    def answers(self, method: str, path: str) -> bool:
        return method == self.method and self._shape.match(path) is not None


#: Every route allowed a body past `MAX_BODY_BYTES`. A gate holds this to the routes that read a form.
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

#: Who a request's open session belongs to, or None. Provided by sign-in.
SIGNED_IN: Part[Callable[[HTTPConnection], Awaitable[Viewer | None]]] = Part("signed_in")

#: A body may pause this long between pieces, and must average this rate after it: a phone on a
#: poor connection sends faster, a caller holding the request open does not.
STALL_SECONDS = 60.0
LEAST_BYTES_PER_SECOND = 1024


def upload_of(method: str, path: str) -> Upload | None:
    return next((one for one in UPLOADS if one.answers(method, path)), None)


async def _cap_for(connection: HTTPConnection, method: str, path: str) -> tuple[int, Viewer | None]:
    """The most this request may send, and whose upload it is when that is more than JSON's."""
    upload = upload_of(method, path)
    if upload is None:
        return MAX_BODY_BYTES, None
    signed_in = part_or_none(connection, SIGNED_IN)
    viewer = None if signed_in is None else await signed_in(connection)
    if viewer is None or not (viewer.is_admin or upload.guests):
        return MAX_BODY_BYTES, None
    return upload.most, viewer


class _Stopped(Exception):
    """Raised out of `receive`, so the route stops reading where the body was stopped."""


class _Counted:
    """One request's two ends: its body counted and timed, its answer held back once stopped."""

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
            # Past the body, a read only waits for the caller to leave, as a stream's does.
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
        # A route that turned the stop into an answer of its own is not let give it.
        if self.stopped and not self.answering:
            return
        self.answering = True
        await self._send(message)


TOO_LARGE = "What you sent is too large for Sift to accept."
TOO_SLOW = "What you sent took too long to reach Sift. Try again."
ONE_AT_A_TIME = "Uploads run one at a time. Wait for the last upload to finish, then try again."


def _refusal(status: int, words: str) -> JSONResponse:
    return JSONResponse({"detail": words}, status_code=status, headers={"connection": "close"})


class BodyCap:
    """The middleware: refuses a body past its cap, whether or not its length was given, and one
    that stops arriving."""

    def __init__(self, app: ASGIApp, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.app = app
        self._clock = clock
        #: Guests with an upload on its way: each is a file on disk until its request ends.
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
        if declared.isdigit() and int(declared) > cap:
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
