# SPDX-License-Identifier: AGPL-3.0-or-later
"""How large a body may be and how long it may take, at the level the server hands it over."""

from __future__ import annotations

import asyncio
import tracemalloc
from collections.abc import Iterator
from typing import Annotated, Any

import pytest
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.requests import HTTPConnection
from starlette.types import Message, Scope

from sift.kernel import body_cap
from sift.kernel.access import Role, Viewer
from sift.kernel.body_cap import SIGNED_IN, UPLOADS, BodyCap, upload_of
from sift.kernel.front_door import FRONT_DOOR, FrontDoor, Guard
from sift.kernel.wiring import provide
from sift.testing.eventually import EVENTUALLY_SECONDS

MB = 1024 * 1024
_PIECE = 64 * 1024
_BOUNDARY = b"b0und"


class _Loop(BaseModel):
    at_ms: int


def _refuse() -> None:
    raise HTTPException(401, "not signed in")


ADMIN = Viewer(id="u-admin", role=Role.ADMIN)
GUEST = Viewer(id="u-guest", role=Role.GUEST)


def _app(*, signed_in: Viewer | None) -> FastAPI:
    made = FastAPI()

    @made.post("/api/loops", dependencies=[Depends(_refuse)])
    async def loops(body: _Loop) -> dict[str, str]:
        return {}

    @made.post("/api/capture/import/file")
    async def upload(file: Annotated[UploadFile, File()]) -> dict[str, int]:
        size = 0
        while piece := await file.read(_PIECE):
            size += len(piece)
        return {"size": size}

    @made.post("/api/insights/recaps/{recap_id}/video")
    async def film(recap_id: str, file: Annotated[UploadFile, File()]) -> dict[str, int]:
        return {"size": file.size or 0}

    async def known(_connection: HTTPConnection) -> Viewer | None:
        return signed_in

    provide(made, SIGNED_IN, known)
    provide(made, FRONT_DOOR, FrontDoor(host="sift.example.com"))
    made.add_middleware(BodyCap)
    made.add_middleware(Guard)
    return made


def _scope(app: FastAPI, path: str, *, outside: bool) -> Scope:
    headers = [
        (b"host", b"sift.example.com" if outside else b"127.0.0.1:5171"),
        (b"content-type", b"multipart/form-data; boundary=" + _BOUNDARY),
    ]
    if outside:
        headers += [(b"x-forwarded-for", b"203.0.113.9"), (b"x-forwarded-proto", b"https")]
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 5171),
        "app": app,
    }


async def _post(app: FastAPI, path: str, size: int, *, outside: bool) -> tuple[int, int, int]:
    """Send a form of `size` bytes made as it is read, so only the server's memory is measured.
    Answers the status, the bytes taken from the caller and the peak memory."""
    pieces = iter(
        [
            b"--" + _BOUNDARY + b'\r\nContent-Disposition: form-data; name="file"; '
            b'filename="a.bin"\r\nContent-Type: application/octet-stream\r\n\r\n',
            *(b"a" * _PIECE for _ in range(size // _PIECE)),
        ]
    )
    taken = 0
    finished = False
    said: list[int] = []

    async def receive() -> Message:
        nonlocal taken, finished
        piece = next(pieces, None)
        if piece is None:
            if finished:
                return {"type": "http.disconnect"}
            finished = True
            piece = b"\r\n--" + _BOUNDARY + b"--\r\n"
            taken += len(piece)
            return {"type": "http.request", "body": piece, "more_body": False}
        taken += len(piece)
        return {"type": "http.request", "body": piece, "more_body": True}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    tracemalloc.start()
    try:
        await app(_scope(app, path, outside=outside), receive, send)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return said[0], taken, peak


@pytest.mark.parametrize("outside", [False, True])
async def test_a_form_sent_to_a_json_route_is_read_no_further_than_the_json_cap(
    outside: bool,
) -> None:
    status, taken, peak = await _post(_app(signed_in=None), "/api/loops", 31 * MB, outside=outside)
    assert status == 413
    assert taken <= body_cap.MAX_BODY_BYTES + _PIECE * 2
    assert peak < 4 * MB


async def test_an_upload_from_a_signed_in_caller_streams_without_holding_memory() -> None:
    status, taken, peak = await _post(
        _app(signed_in=ADMIN), "/api/capture/import/file", 64 * MB, outside=False
    )
    assert (status, taken > 64 * MB) == (200, True)
    assert peak < 16 * MB


async def test_a_path_the_router_takes_with_a_line_break_after_it_has_its_routes_cap() -> None:
    status, taken, _peak = await _post(
        _app(signed_in=ADMIN), "/api/capture/import/file\n", 8 * MB, outside=False
    )
    assert (status, taken > 8 * MB) == (200, True)
    assert upload_of("POST", "/api/loops\n") is None
    assert upload_of("POST", "/api/capture/import/file\n\n") is None


async def test_an_upload_without_a_session_is_held_to_the_json_cap() -> None:
    status, taken, _peak = await _post(
        _app(signed_in=None), "/api/capture/import/file", 8 * MB, outside=False
    )
    assert status == 413
    assert taken <= body_cap.MAX_BODY_BYTES + _PIECE * 2


async def test_an_upload_has_its_own_cap_at_home_too(monkeypatch: pytest.MonkeyPatch) -> None:
    capped = body_cap.Upload("POST", "/api/capture/import/file", 2 * MB)
    monkeypatch.setattr(body_cap, "UPLOADS", (capped,))
    status, taken, _peak = await _post(
        _app(signed_in=ADMIN), "/api/capture/import/file", 8 * MB, outside=False
    )
    assert status == 413
    assert taken <= 2 * MB + _PIECE * 2


def test_a_declared_length_past_the_cap_is_refused_before_reading() -> None:
    with TestClient(_app(signed_in=None)) as client:
        sent = client.post(
            "/api/loops",
            content=b"{}",
            headers={"content-length": str(body_cap.MAX_BODY_BYTES + 1)},
        )
    assert sent.status_code == 413


def test_an_upload_route_is_matched_by_its_shape() -> None:
    assert upload_of("POST", "/api/people/abc/cover-picture") is not None
    assert upload_of("POST", "/api/people/abc/def/cover-picture") is None
    assert upload_of("PUT", "/api/people/abc/cover-picture") is None
    assert upload_of("POST", "/api/loops") is None
    assert all(one.most > body_cap.MAX_BODY_BYTES for one in UPLOADS)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


async def _slow_body(pause: float, pieces: int, clock: _Clock) -> list[int]:
    """A body that sends `pieces` of 1 KB, the clock moving `pause` seconds before each."""
    said: list[int] = []
    sent = 0

    async def app(scope: Scope, receive: Any, send: Any) -> None:
        while (await receive()).get("more_body"):
            pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive() -> Message:
        nonlocal sent
        clock.now += pause
        sent += 1
        if clock.now > body_cap.STALL_SECONDS * 100:
            await asyncio.sleep(3600)
        return {"type": "http.request", "body": b"x" * 1024, "more_body": sent < pieces}

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    scope = {"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}
    await BodyCap(app, clock=clock)(scope, receive, send)
    return said


async def test_a_slow_phone_is_still_heard() -> None:
    # 1 KB every half second, 200 KB in all: a very poor connection.
    assert await _slow_body(0.5, 200, _Clock()) == [200]


async def test_a_body_trickled_slower_than_the_least_rate_is_ended() -> None:
    # 1 KB every 2 seconds keeps every pause short but falls behind the least rate.
    assert await _slow_body(2.0, 900, _Clock()) == [408]


async def test_a_body_that_stops_arriving_is_ended(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(body_cap, "STALL_SECONDS", 0.05)
    said: list[int] = []

    async def app(scope: Scope, receive: Any, send: Any) -> None:
        while (await receive()).get("more_body"):
            pass

    first = True

    async def receive() -> Message:
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": b"x", "more_body": True}
        await asyncio.sleep(3600)
        raise AssertionError

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            said.append(message["status"])

    scope = {"type": "http", "method": "POST", "path": "/", "headers": [], "query_string": b""}
    await asyncio.wait_for(BodyCap(app)(scope, receive, send), EVENTUALLY_SECONDS)
    assert said == [408]


async def test_a_read_after_the_body_waits_as_long_as_the_answer_takes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stream listens for the caller leaving for as long as it plays: that is no body."""
    monkeypatch.setattr(body_cap, "STALL_SECONDS", 0.01)
    messages: Iterator[Message] = iter(
        [{"type": "http.request", "body": b"", "more_body": False}, {"type": "http.disconnect"}]
    )

    async def receive() -> Message:
        message = next(messages)
        if message["type"] == "http.disconnect":
            await asyncio.sleep(0.1)
        return message

    heard: list[str] = []

    async def app(scope: Scope, receive: Any, send: Any) -> None:
        heard.append((await receive())["type"])
        heard.append((await receive())["type"])

    async def send(message: Message) -> None:
        raise AssertionError(message)

    scope = {"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""}
    await BodyCap(app)(scope, receive, send)
    assert heard == ["http.request", "http.disconnect"]


FILM = "/api/insights/recaps/r1/video"


async def test_a_guests_upload_to_an_admins_route_is_read_no_further_than_json() -> None:
    sent = await _post(_app(signed_in=GUEST), "/api/capture/import/file", 8 * MB, outside=False)
    assert sent[0] == 413
    assert sent[1] <= 2 * MB


async def test_a_guest_sends_one_upload_at_a_time_and_an_admin_several() -> None:
    for who, answers in ((GUEST, [200, 429]), (ADMIN, [200, 200])):
        app = _app(signed_in=who)
        both = await asyncio.gather(*(_post(app, FILM, 4 * MB, outside=False) for _ in range(2)))
        assert sorted(one[0] for one in both) == answers
        assert (await _post(app, FILM, 4 * MB, outside=False))[0] == 200
