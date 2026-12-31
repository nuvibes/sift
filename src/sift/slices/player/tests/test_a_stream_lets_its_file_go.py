# SPDX-License-Identifier: AGPL-3.0-or-later
"""However a stream ends, the file it held open is closed, and never on the loop; and a plan for a
file played as it is asks the file's storage nothing."""

from __future__ import annotations

import asyncio
import importlib
import logging
import shutil
import threading
import time
from collections.abc import AsyncIterator, Iterator, MutableMapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from sift.kernel import lanes
from sift.kernel.access import Repository
from sift.kernel.content import LocationStatus
from sift.kernel.content.opened import OpenedFile, open_path
from sift.slices.player import service
from sift.slices.player.tests.conftest import MODERN, REFUSED, Library, sign_in
from sift.slices.player.tests.test_hls import _install_repair
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = [pytest.mark.integration]

# The package exports the APIRouter under the module's name.
_ROUTES = importlib.import_module("sift.slices.player.router")


class _Books:
    """Every file opened to be sent, and the thread each was closed on."""

    def __init__(self) -> None:
        self.opened: list[OpenedFile] = []
        self.closed: dict[int, str] = {}

    def settled(self) -> None:
        give_up = time.monotonic() + EVENTUALLY_SECONDS
        while any(id(one) not in self.closed for one in self.opened):
            assert time.monotonic() < give_up, "a file is still open"
            time.sleep(0.01)
        assert self.opened
        assert not [name for name in self.closed.values() if "asyncio-portal" in name]


@pytest.fixture
def books(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Books]:
    kept = _Books()
    made, close = OpenedFile.__init__, OpenedFile.close
    loop: list[int] = []

    def opening(self: OpenedFile, path: Path, descriptor: int) -> None:
        made(self, path, descriptor)
        kept.opened.append(self)

    def closing(self: OpenedFile) -> None:
        close(self)
        kept.closed.setdefault(id(self), threading.current_thread().name)
        assert threading.get_ident() not in loop

    let_go = OpenedFile.let_go

    def letting_go(self: OpenedFile) -> Any:
        loop.append(threading.get_ident())
        return let_go(self)

    monkeypatch.setattr(OpenedFile, "__init__", opening)
    monkeypatch.setattr(OpenedFile, "close", closing)
    monkeypatch.setattr(OpenedFile, "let_go", letting_go)
    yield kept


@pytest.mark.parametrize(
    ("asked", "status"), [("bytes=0-9", 206), (None, 200), ("bytes=999999999-", 416)]
)
def test_an_answered_stream_closes_its_file(
    client: TestClient, library: Library, books: _Books, asked: str | None, status: int
) -> None:
    sign_in(client)
    headers = {} if asked is None else {"Range": asked}
    found = client.get(f"/api/assets/{library.id_of('h264')}/stream", headers=headers)
    assert found.status_code == status
    books.settled()


def test_an_empty_file_is_closed(client: TestClient, library: Library, books: _Books) -> None:
    sign_in(client)
    next(library.media.glob("clips/h264-*.mp4")).write_bytes(b"")
    assert client.get(f"/api/assets/{library.id_of('h264')}/stream").status_code == 200
    books.settled()


def test_a_stream_that_fails_once_its_file_is_open_closes_it(
    client: TestClient, library: Library, books: _Books, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)

    async def fails(*_args: object) -> None:
        raise RuntimeError("after the open")

    monkeypatch.setattr(_ROUTES, "_streamed", fails)
    with pytest.raises(RuntimeError, match="after the open"):
        client.get(f"/api/assets/{library.id_of('h264')}/stream")
    books.settled()


def test_a_repaired_copy_removed_as_it_is_asked_for_leaves_the_original_playing(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = next(library.media.glob("clips/h264-*.mp4")).read_bytes()
    _install_repair(client, asset_id, b"the repaired copy")
    url = f"/api/assets/{asset_id}/stream"
    assert client.get(url).content == b"the repaired copy"
    located = Repository.locate_derivative

    async def removed_once_found(*args: Any, **kwargs: Any) -> Path | None:
        found = await located(*args, **kwargs)
        if found is not None:
            found.unlink()
        return found

    monkeypatch.setattr(Repository, "locate_derivative", removed_once_found)

    served = client.get(url)
    assert (served.status_code, served.content) == (200, original)
    assert library.root not in service._DOUBTED, (
        "the library's folder answered for a copy Sift keeps"
    )


def test_a_repaired_copy_whose_drive_stops_answering_leaves_the_original_playing(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = next(library.media.glob("clips/h264-*.mp4"))
    _install_repair(client, asset_id, b"the repaired copy")

    async def never_answers(path: Path, _opening: object) -> None:
        raise lanes.StoppedAnswering(path, "a share")

    monkeypatch.setattr(_ROUTES, "open_to_watch", never_answers)
    url = f"/api/assets/{asset_id}/stream"
    served = client.get(url)
    assert (served.status_code, served.content) == (200, original.read_bytes())

    original.unlink()
    refused = client.get(url)
    assert refused.status_code == 404
    assert refused.json()["detail"] == "Sift couldn't find this file."
    assert library.root in service._DOUBTED, "the original is not there either"


@pytest.mark.parametrize("leaves", ["before a byte", "between two chunks"])
async def test_a_browser_that_goes_away_leaves_no_file_open(
    tmp_path: Path, books: _Books, leaves: str
) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x" * 10)
    held = open_path(clip)
    sends = 0

    async def chunks() -> AsyncIterator[bytes]:
        while True:
            yield held.read(0, 10)

    async def send(_message: MutableMapping[str, Any]) -> None:
        nonlocal sends
        sends += 1
        if sends > (0 if leaves == "before a byte" else 2):
            raise OSError("the browser went away")

    async def receive() -> MutableMapping[str, Any]:
        return {"type": "http.disconnect"}

    response = service.Sent(held, chunks(), status_code=200, media_type="video/mp4", headers={})
    scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
    with pytest.raises(Exception):  # noqa: B017  (the server's own word for it)
        await response(scope, receive, send)
    await asyncio.to_thread(books.settled)


def test_a_plan_for_a_file_played_as_it_is_asks_its_storage_nothing(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch, books: _Books
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    looked: list[str] = []
    paths = importlib.import_module("sift.kernel.content.identity_places")
    check = paths._confine_to_root

    def noted(*args: Any) -> Any:
        looked.append("asked")
        return check(*args)

    monkeypatch.setattr(paths, "_confine_to_root", noted)

    direct = client.post(f"/api/assets/{asset_id}/playback", json=MODERN).json()
    assert (direct["route"], direct["unreadable"], looked) == ("direct", None, [])

    converted = client.post(f"/api/assets/{asset_id}/playback", json=REFUSED).json()
    assert converted["route"] == "transcode" and looked, "a conversion still looks first"


@pytest.mark.parametrize("why", ["gone", "away"])
def test_a_file_that_cannot_be_read_ends_in_the_players_own_words(
    client: TestClient, library: Library, why: str
) -> None:
    """What the player does: it plays the plan, its stream is refused, and it asks once more for a
    plan without the codec it was refused, which says why."""
    sign_in(client)
    asset_id = library.id_of("h264")
    if why == "gone":
        for kept in (library.media / "clips").glob("h264-*"):
            kept.unlink()
    else:
        shutil.rmtree(library.media)

    first = client.post(f"/api/assets/{asset_id}/playback", json=MODERN).json()
    assert first["route"] == "direct"
    assert client.get(first["url"]).status_code == 404
    again = client.post(f"/api/assets/{asset_id}/playback", json=REFUSED).json()
    assert again["unreadable"] == why


def test_a_file_that_would_not_open_has_its_folder_looked_at_before_the_next_plan(
    client: TestClient,
    library: Library,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """With a drive away, each file of it is not put on screen to fail: one is, and the plans after
    it say so themselves, for as long as they keep finding it away."""
    sign_in(client)
    first, second = library.id_of("h264"), library.id_of("hevc")
    shutil.rmtree(library.media)
    caplog.set_level(logging.INFO, logger="sift.slices.player.router")

    def plan(asset_id: str) -> Any:
        return client.post(f"/api/assets/{asset_id}/playback", json=MODERN).json()

    assert plan(second)["unreadable"] is None
    assert client.get(f"/api/assets/{first}/stream").status_code == 404
    half_gone = time.monotonic() - service.DOUBTED_SECONDS / 2
    monkeypatch.setitem(service._DOUBTED, library.root, half_gone)
    assert plan(second)["unreadable"] == plan(first)["unreadable"] == "away"
    assert service._DOUBTED[library.root] > half_gone, "found away again, doubted anew"

    monkeypatch.setattr(service, "DOUBTED_SECONDS", 0.0)
    assert plan(second)["unreadable"] is None

    said = [record.msg for record in caplog.records if isinstance(record.msg, dict)]
    looked = [line["looked"] for line in said if line.get("event") == "player.planned"]
    assert looked == [False, True, True, False]


async def test_a_plan_for_a_picture_in_an_archive_pulls_it_as_its_stream_does(
    tmp_path: Path, books: _Books
) -> None:
    """Ahead of the passes reading that storage: `locate` would wait its turn behind them."""
    copy = tmp_path / "001.jpg"
    copy.write_bytes(b"x")
    asset = SimpleNamespace(id="a")
    inside = SimpleNamespace(status=LocationStatus.PRESENT, inside_an_archive=True, root_id="r")
    access = Mock(spec=["open_asset", "locate_derivative", "open_to_watch"])
    access.open_asset = AsyncMock(return_value=asset)
    access.locate_derivative = AsyncMock(return_value=None)
    access.open_to_watch = AsyncMock(side_effect=[open_path(copy), None])
    content = Mock(locations=AsyncMock(return_value=[inside]))

    assert await _ROUTES._recorded(access, Mock(), content, "a") == (asset, None, ("r",))
    await asyncio.to_thread(books.settled)
    with pytest.raises(HTTPException):
        await _ROUTES._recorded(access, Mock(), content, "a")


def test_a_slow_plan_says_where_it_went(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[dict[str, object]] = []

    class Log:
        @staticmethod
        def info(event: str, **fields: object) -> None:
            said.append({"event": event, **fields})

    monkeypatch.setattr(service, "log", Log)
    now = time.perf_counter()
    service.plan_said_if_slow(now, now, now, None)
    assert said == []

    service.plan_said_if_slow(now - 5, now - 4, now - 3, now - 1)
    service.plan_said_if_slow(now - 5, now - 4, now - 3, None)
    asked, unasked = said
    assert (asked["access_ms"], asked["decide_ms"], asked["lookup_ms"]) == (1000, 1000, 2000)
    assert unasked["lookup_ms"] is None and float(str(unasked["rest_ms"])) >= 3000


def test_a_file_whose_drive_stops_answering_is_missing_to_a_drag(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)

    async def never_answers(path: Path, _work: object) -> None:
        raise lanes.StoppedAnswering(path, "a share")

    monkeypatch.setattr(_ROUTES, "_heard", never_answers)
    assert client.get(f"/api/assets/{library.id_of('h264')}/outgoing").status_code == 404
