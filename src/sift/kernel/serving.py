# SPDX-License-Identifier: AGPL-3.0-or-later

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

CAREFUL = {"Cache-Control": "private, no-cache"}

KEEPABLE_SECONDS = 7 * 24 * 60 * 60

KEEPABLE = {"Cache-Control": f"private, max-age={KEEPABLE_SECONDS}, immutable"}

ART_KEY = "v"


ASKER_LEFT = 499


_LISTENING: set[asyncio.Task[None]] = set()


def _heard(listener: asyncio.Task[None]) -> None:
    _LISTENING.discard(listener)
    if not listener.cancelled():
        listener.exception()


async def _left(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


def while_waited_for[**Asked, T](
    route: Callable[Asked, Awaitable[T]],
) -> Callable[Asked, Awaitable[T]]:

    @wraps(route)
    async def answered(*args: Asked.args, **kwargs: Asked.kwargs) -> T:
        request = next(one for one in (*args, *kwargs.values()) if isinstance(one, Request))
        working = asyncio.ensure_future(route(*args, **kwargs))
        leaving = asyncio.ensure_future(_left(request))
        try:
            await asyncio.wait({working, leaving}, return_when=asyncio.FIRST_COMPLETED)
            if working.done():
                return working.result()
            leaving.result()
            raise HTTPException(ASKER_LEFT, "Nobody is waiting for this answer")
        finally:
            _LISTENING.add(leaving)
            leaving.add_done_callback(_heard)
            leaving.cancel()
            working.cancel()
            await asyncio.wait({working})

    return answered


def art_version(digests: str | None, stamp: int) -> str | None:
    if not digests:
        return None
    return fingerprint(f"{digests}|{stamp}")


def art_carries(digests: str | None, kind: str) -> bool:
    if not digests:
        return False
    return any(mark.startswith(f"{kind}:") for mark in digests.split("|"))


def face_version(stamp: int) -> str:
    return art_version("face", stamp) or ""


def keeps(request: Request, *, version: str | None, concealed: bool) -> Mapping[str, str]:
    asked = request.query_params.get(ART_KEY)
    return KEEPABLE if asked and version is not None and not concealed else CAREFUL


def _tags(raw: str) -> list[str]:
    return [tag.removeprefix("W/").strip() for tag in raw.split(",") if tag.strip()]


def already_held(asked: Mapping[str, str] | Headers, holding: Mapping[str, str] | Headers) -> bool:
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
        return False


SMALL_FILE_BYTES = 512 * 1024


def _measured(path: Path, limit: int) -> tuple[os.stat_result, bytes | None]:
    found = os.stat(system_path(path))
    if found.st_size <= limit:
        return found, read_bytes(path)
    return found, None


async def serve_file(
    request: Request, path: Path, *, media_type: str, headers: Mapping[str, str]
) -> Response:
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
        body = instead
        tag = tag[:-1] + '-u"'
    holding = {"etag": tag, "last-modified": response.headers["last-modified"]}
    if already_held(request.headers, holding):
        return Response(status_code=NOT_MODIFIED, headers={**holding, **dict(headers)})
    if body is None:
        return response
    return Response(content=body, media_type=media_type, headers={**holding, **dict(headers)})
