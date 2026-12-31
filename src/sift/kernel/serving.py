# SPDX-License-Identifier: AGPL-3.0-or-later
"""Serving a file, answering "I already have this" without sending it again, and stopping the work
for an answer nobody waits for."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from email.utils import parsedate_to_datetime
from functools import wraps
from pathlib import Path

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, Response

from sift.kernel import places, places_served
from sift.kernel.content.hashing import fingerprint
from sift.kernel.long_paths import read_bytes, system_path
from sift.kernel.threads import on_serving_thread

NOT_MODIFIED = 304
NOT_FOUND = 404

#: Ask before reusing: everything not addressed by contents, and everything concealed.
CAREFUL = {"Cache-Control": "private, no-cache"}

#: A week is the whole exposure: a kept copy is served with no permission check.
KEEPABLE_SECONDS = 7 * 24 * 60 * 60

#: `private`, never `public`: a shared cache would hand one viewer's picture to the next.
KEEPABLE = {"Cache-Control": f"private, max-age={KEEPABLE_SECONDS}, immutable"}

#: The client builds addresses with it; a token under another name is answered carefully.
ART_KEY = "v"


#: The status of an answer whose asker left before it was ready: nobody reads it but the log.
ASKER_LEFT = 499


#: Listeners told to stop, held until they have: the loop alone would let one go unfinished.
_LISTENING: set[asyncio.Task[None]] = set()


def _heard(listener: asyncio.Task[None]) -> None:
    """Let a listener go, its fault read: nobody waits for what it says now."""
    _LISTENING.discard(listener)
    if not listener.cancelled():
        listener.exception()


async def _left(request: Request) -> None:
    """Returns once whoever sent this request has closed its connection."""
    while (await request.receive())["type"] != "http.disconnect":
        pass


def while_waited_for[**Asked, T](
    route: Callable[Asked, Awaitable[T]],
) -> Callable[Asked, Awaitable[T]]:
    """A read's route, stopped when its page has gone: a filter ticked before the last answer came
    leaves that answer wanted by nobody, and its reads would hold up the one that is. Only for a
    route that reads: a write is never left half pressed. The route takes its `Request`."""

    @wraps(route)
    async def answered(*args: Asked.args, **kwargs: Asked.kwargs) -> T:
        request = next(one for one in (*args, *kwargs.values()) if isinstance(one, Request))
        working = asyncio.ensure_future(route(*args, **kwargs))
        leaving = asyncio.ensure_future(_left(request))
        try:
            await asyncio.wait({working, leaving}, return_when=asyncio.FIRST_COMPLETED)
            if working.done():
                return working.result()
            leaving.result()  # Its own fault, where listening for the page is what failed.
            raise HTTPException(ASKER_LEFT, "Nobody is waiting for this answer")
        finally:
            # Never waited for: what carries the request can take this for a stop of its own and
            # listen on until the page goes, and a ready answer would be held with it.
            _LISTENING.add(leaving)
            leaving.add_done_callback(_heard)
            leaving.cancel()
            working.cancel()
            await asyncio.wait({working})

    return answered


def art_version(digests: str | None, stamp: int) -> str | None:
    """A picture's address token from its contents and stamp; a cache key, never a capability."""
    if not digests:
        return None
    return fingerprint(f"{digests}|{stamp}")


def art_carries(digests: str | None, kind: str) -> bool:
    """Whether the file's generated pictures include one of this kind."""
    if not digests:
        return False
    return any(mark.startswith(f"{kind}:") for mark in digests.split("|"))


def face_version(stamp: int) -> str:
    """The token on a face picture's address: the user's stamp alone, as crops never change."""
    return art_version("face", stamp) or ""


def keeps(request: Request, *, version: str | None, concealed: bool) -> Mapping[str, str]:
    """How long the browser may keep this picture; careful unless the address names a token."""
    asked = request.query_params.get(ART_KEY)
    return KEEPABLE if asked and version is not None and not concealed else CAREFUL


def _tags(raw: str) -> list[str]:
    """The entity tags in an `If-None-Match` header, weak and strong alike."""
    return [tag.removeprefix("W/").strip() for tag in raw.split(",") if tag.strip()]


def already_held(asked: Mapping[str, str] | Headers, holding: Mapping[str, str] | Headers) -> bool:
    """Whether the browser's copy is the one about to be sent; `If-None-Match` decides first."""
    tags = asked.get("if-none-match")
    if tags is not None:
        return "*" in _tags(tags) or holding.get("etag", "").removeprefix("W/") in _tags(tags)

    since = asked.get("if-modified-since")
    modified = holding.get("last-modified")
    if since is None or modified is None:
        return False
    try:
        return parsedate_to_datetime(modified) <= parsedate_to_datetime(since)
    except (TypeError, ValueError):
        # An unparseable date is no date: send the file rather than guess at a stale copy.
        return False


#: Read in the same hop that measures it: a picture costs more in hops than in reading.
SMALL_FILE_BYTES = 512 * 1024


def _measured(path: Path, limit: int) -> tuple[os.stat_result, bytes | None]:
    """The file's stat, and its bytes when it is small enough to carry back in one trip."""
    found = os.stat(system_path(path))
    if found.st_size <= limit:
        return found, read_bytes(path)
    return found, None


async def serve_file(
    request: Request, path: Path, *, media_type: str, headers: Mapping[str, str]
) -> Response:
    """A file, or 304 with no body when the browser holds this exact copy, from one stat.

    Never with a place in it, whoever asks: what is served here is Sift's own (a still, a clip, a
    copy for the browser) and a place in one is taken out, or the file is not sent.
    """
    try:
        stat, body = await on_serving_thread(_measured, path, SMALL_FILE_BYTES)
        instead = await on_serving_thread(places_served.sent_instead, path, stat, body)
    except places.CannotRemovePlaces:
        return Response(status_code=NOT_FOUND, headers=dict(headers))
    except OSError:
        return FileResponse(system_path(path), media_type=media_type, headers=dict(headers))
    response = FileResponse(
        system_path(path), media_type=media_type, headers=dict(headers), stat_result=stat
    )
    tag = response.headers["etag"]
    if instead is not None:
        # Not the file's own tag: what is sent is not the file's own bytes.
        body = instead
        tag = tag[:-1] + '-u"'
    holding = {"etag": tag, "last-modified": response.headers["last-modified"]}
    if already_held(request.headers, holding):
        return Response(status_code=NOT_MODIFIED, headers={**holding, **dict(headers)})
    if body is None:
        return response
    return Response(content=body, media_type=media_type, headers={**holding, **dict(headers)})
