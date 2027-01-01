# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import ast
import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import aiohttp
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import chromaprint
from sift.kernel.access import Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.refused import answer_with_the_errors_own
from sift.kernel.subprocess import SubprocessError, SubprocessResult
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.download import tools

TUNING = Path(tools.__file__).resolve().parent / "sources" / "tuning.py"

_HEADER = (
    "[debug] yt-dlp version stable@2026.08.19 from yt-dlp/yt-dlp [594bd50c2] (win_exe)\n"
    "[debug] exe versions: ffmpeg n7.1.5-16-g9a4bb2c579-20260816 (setts)\n"
    "[debug] JS runtimes: quickjs-ng-0.17.0\n"
    "[debug] Proxy map: {}\n"
)


def test_the_engine_is_read_as_its_name_and_its_version() -> None:
    assert tools.read_engine(_HEADER) == ("QuickJS-NG", "0.17.0")


def test_the_original_quickjs_is_not_mistaken_for_the_ng_build() -> None:
    said = "[debug] JS runtimes: quickjs-2025-04-26\n"

    assert tools.read_engine(said) == ("QuickJS", "2025-04-26")


def test_no_engine_and_an_unknown_engine_are_different_answers() -> None:
    assert tools.read_engine("[debug] JS runtimes: none\n") == ("none", None)
    assert tools.read_engine("[debug] Proxy map: {}\n") == ("unknown", None)
    assert tools.read_engine(None) == ("unknown", None)


def test_the_ffmpeg_version_is_the_word_after_version() -> None:
    banner = "ffmpeg version n7.1.5-16-g9a4bb2c579-20260816 Copyright (c) 2000-2026 the FFmpeg developers"

    assert tools.ffmpeg_version(banner) == "n7.1.5-16-g9a4bb2c579-20260816"
    assert tools.ffmpeg_version("ffmpeg") is None


@pytest.mark.parametrize(
    ("latest", "running", "newer"),
    [
        ("2026.09.20", "2026.08.19", True),
        ("2026.08.19", "2026.08.19", False),
        ("2026.8.19", "2026.08.19", False),
        ("2026.10.01", "2026.9.30", True),
        ("2026.07.01", "2026.08.19", False),
        (None, "2026.08.19", False),
        ("2026.09.20", None, False),
        ("nightly", "2026.08.19", False),
    ],
)
def test_newer_is_decided_by_the_calendar(
    latest: str | None, running: str | None, newer: bool
) -> None:
    assert tools.is_newer(latest, running) is newer


def _bound(name: str) -> ast.expr:
    tree = ast.parse(TUNING.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return node.value
    raise AssertionError(f"tuning.py no longer binds {name}")


@pytest.mark.parametrize(
    ("constant", "tool"),
    [
        ("YTDLP_BINARY", "yt-dlp"),
        ("GALLERYDL_BINARY", "gallery-dl"),
    ],
)
def test_every_downloader_is_found_through_the_vendored_tool_search(
    constant: str, tool: str
) -> None:
    value = _bound(constant)

    assert isinstance(value, ast.Call), f"{constant} is not resolved through vendored_tool()"
    assert isinstance(value.func, ast.Name) and value.func.id == "vendored_tool"
    assert [ast.literal_eval(arg) for arg in value.args] == [tool]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:

    async def fake_run(argv: list[str], *, time_limit: float) -> SubprocessResult:
        del time_limit
        if argv[1] == "-v":
            return SubprocessResult(returncode=2, stdout=b"", stderr=_HEADER.encode())
        said = b"1.32.13\n" if "gallery-dl" in argv[0] else b"2026.08.19\n"
        return SubprocessResult(returncode=0, stdout=said, stderr=b"")

    async def fake_ffmpeg(_settings: object) -> str:
        return "ffmpeg version n7.1.5-16-g9a4bb2c579-20260816 Copyright (c) 2000-2026"

    monkeypatch.setattr(tools, "run", fake_run)
    monkeypatch.setattr(chromaprint, "tool_version", fake_ffmpeg)
    kept = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    monkeypatch.setattr(tools, "get_settings", lambda: kept)
    tools.MEASURED.forget()

    app = FastAPI()
    answer_with_the_errors_own(app)
    app.include_router(tools.router, prefix="/api")
    app.dependency_overrides[require_admin] = lambda: Viewer(id="admin", role=Role.ADMIN)
    app.dependency_overrides[csrf_protect] = lambda: None
    with TestClient(app) as started:
        yield started
    tools.MEASURED.forget()


def test_every_tool_is_listed_with_the_version_it_gave(client: TestClient) -> None:
    listed = {one["key"]: one for one in client.get("/api/download-tools").json()["tools"]}

    assert list(listed) == ["ffmpeg", "yt-dlp", "gallery-dl", "js-runtime"]
    assert listed["ffmpeg"]["version"] == "n7.1.5-16-g9a4bb2c579-20260816"
    assert listed["yt-dlp"]["version"] == "2026.08.19"
    assert listed["gallery-dl"]["version"] == "1.32.13"
    assert listed["js-runtime"]["name"] == "QuickJS-NG"
    assert listed["js-runtime"]["version"] == "0.17.0"


def test_a_bare_name_is_never_called_the_shipped_copy(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "vendored_tool", lambda name: name)
    monkeypatch.setattr(tools, "YTDLP_BINARY", "yt-dlp")
    monkeypatch.setattr(tools, "GALLERYDL_BINARY", "gallery-dl")
    tools.MEASURED.forget()

    listed = {one["key"]: one for one in client.get("/api/download-tools").json()["tools"]}

    assert listed["yt-dlp"]["shipped"] is False
    assert listed["gallery-dl"]["shipped"] is False


def test_a_tool_that_will_not_start_is_not_answering_rather_than_an_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing(argv: list[str], *, time_limit: float) -> SubprocessResult:
        raise SubprocessError(f"couldn't run {argv[0]!r}")

    monkeypatch.setattr(tools, "run", missing)
    tools.MEASURED.forget()

    answer = client.get("/api/download-tools")

    assert answer.status_code == 200
    listed = {one["key"]: one for one in answer.json()["tools"]}
    assert listed["yt-dlp"]["version"] is None
    assert listed["gallery-dl"]["version"] is None
    assert (listed["js-runtime"]["name"], listed["js-runtime"]["version"]) == ("unknown", None)


def test_the_tools_are_asked_once_and_the_answer_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    launches: list[list[str]] = []

    async def counting(argv: list[str], *, time_limit: float) -> SubprocessResult:
        del time_limit
        launches.append(argv)
        return SubprocessResult(returncode=0, stdout=b"2026.08.19\n", stderr=_HEADER.encode())

    monkeypatch.setattr(tools, "run", counting)
    tools.MEASURED.forget()

    client.get("/api/download-tools")
    client.get("/api/download-tools")

    assert len(launches) == 3


def _counted(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    launches: list[list[str]] = []

    async def counting(argv: list[str], *, time_limit: float) -> SubprocessResult:
        del time_limit
        launches.append(argv)
        return SubprocessResult(returncode=0, stdout=b"2026.08.19\n", stderr=_HEADER.encode())

    monkeypatch.setattr(tools, "run", counting)
    return launches


def test_a_restart_with_the_same_tools_asks_none_of_them(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ytdlp = tmp_path / "yt-dlp.exe"
    ytdlp.write_bytes(b"one build")
    monkeypatch.setattr(tools, "YTDLP_BINARY", str(ytdlp))
    launches = _counted(monkeypatch)
    first = client.get("/api/download-tools").json()
    tools.MEASURED.forget()

    again = client.get("/api/download-tools").json()

    assert (len(launches), again) == (3, first)


def test_a_changed_tool_file_is_asked_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ytdlp = tmp_path / "yt-dlp.exe"
    ytdlp.write_bytes(b"one build")
    monkeypatch.setattr(tools, "YTDLP_BINARY", str(ytdlp))
    launches = _counted(monkeypatch)
    client.get("/api/download-tools")
    tools.MEASURED.forget()
    ytdlp.write_bytes(b"a newer, longer build")

    client.get("/api/download-tools")

    assert len(launches) == 6


def test_a_tool_file_that_appears_is_asked_again_and_one_still_missing_is_not(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ytdlp = tmp_path / "yt-dlp.exe"
    monkeypatch.setattr(tools, "YTDLP_BINARY", str(ytdlp))
    launches = _counted(monkeypatch)
    client.get("/api/download-tools")
    tools.MEASURED.forget()
    client.get("/api/download-tools")
    assert len(launches) == 3, "nothing changed, so the kept answer stands"
    tools.MEASURED.forget()
    ytdlp.write_bytes(b"one build")

    client.get("/api/download-tools")

    assert len(launches) == 6


def test_a_tool_that_did_not_answer_is_asked_again_at_the_next_start(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing(argv: list[str], *, time_limit: float) -> SubprocessResult:
        raise SubprocessError(f"couldn't run {argv[0]!r}")

    monkeypatch.setattr(tools, "run", missing)
    client.get("/api/download-tools")
    tools.MEASURED.forget()
    launches = _counted(monkeypatch)

    listed = {one["key"]: one for one in client.get("/api/download-tools").json()["tools"]}

    assert (len(launches), listed["yt-dlp"]["version"]) == (3, "2026.08.19")


def test_a_tool_that_does_not_answer_is_waited_for_once_however_often_the_page_opens(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def one_missing(argv: list[str], *, time_limit: float) -> SubprocessResult:
        del time_limit
        asked.append(argv[0])
        if "gallery-dl" in argv[0]:
            raise SubprocessError(f"couldn't run {argv[0]!r}")
        return SubprocessResult(returncode=0, stdout=b"2026.08.19\n", stderr=_HEADER.encode())

    monkeypatch.setattr(tools, "run", one_missing)
    tools.MEASURED.forget()

    opened = [client.get("/api/download-tools").json() for _ in range(3)]

    listed = {one["key"]: one["version"] for one in opened[0]["tools"]}
    assert (listed["yt-dlp"], listed["gallery-dl"]) == ("2026.08.19", None)
    assert opened[1] == opened[2] == opened[0]
    assert len(asked) == 3, "each of the three was started once"


def test_the_check_reports_a_newer_release_and_changes_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def published() -> str:
        return "2026.09.20"

    monkeypatch.setattr(tools, "fetch_latest_ytdlp", published)

    answer = client.post("/api/download-tools/latest", json={"tool": "yt-dlp"}).json()

    assert answer == {
        "key": "yt-dlp",
        "running": "2026.08.19",
        "latest": "2026.09.20",
        "newer": True,
        "problem": None,
    }


def test_a_feed_that_could_not_be_read_is_not_news(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unreachable() -> None:
        return None

    monkeypatch.setattr(tools, "fetch_latest_ytdlp", unreachable)

    answer = client.post("/api/download-tools/latest", json={"tool": "yt-dlp"}).json()

    assert answer["latest"] is None
    assert answer["newer"] is False
    assert answer["problem"] is None


def test_a_feed_the_systems_proxy_kept_out_says_why(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.system_proxy import ProxyTrouble

    async def wants_a_sign_in() -> None:
        raise ProxyTrouble("proxy_sign_in")

    monkeypatch.setattr(tools, "fetch_latest_ytdlp", wants_a_sign_in)

    answer = client.post("/api/download-tools/latest", json={"tool": "yt-dlp"}).json()

    assert (answer["latest"], answer["newer"], answer["problem"]) == (None, False, "proxy_sign_in")


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        yield self._data


class _Feed:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.content = _Body(body)

    async def __aenter__(self) -> _Feed:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _FeedSession:
    def __init__(self, answer: _Feed | Exception) -> None:
        self._answer = answer
        self.asked: list[str] = []

    async def __aenter__(self) -> _FeedSession:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def get(self, url: str, **_kwargs: object) -> _Feed:
        self.asked.append(url)
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


def _latest(monkeypatch: pytest.MonkeyPatch, answer: _Feed | Exception) -> str | None:
    session = _FeedSession(answer)
    routes: list[tuple[str, str]] = []

    def opened(caller: str, url: str) -> _FeedSession:
        routes.append((caller, url))
        return session

    monkeypatch.setattr(tools, "feed_session", opened)
    latest = asyncio.run(tools.fetch_latest_ytdlp())
    assert routes == [("tools_feed", tools.YTDLP_RELEASE_FEED)]
    assert session.asked == [tools.YTDLP_RELEASE_FEED]
    return latest


def test_the_newest_release_is_the_feeds_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _latest(monkeypatch, _Feed(200, b'{"tag_name": " 2026.09.20 "}')) == "2026.09.20"


@pytest.mark.parametrize(
    "answer",
    [
        _Feed(503, b'{"tag_name": "2026.09.20"}'),
        _Feed(200, b'{"tag_name": "  "}'),
        _Feed(200, b'{"name": "no tag"}'),
        _Feed(200, b"<html>not json</html>"),
        aiohttp.ClientConnectionError("unreachable"),
    ],
    ids=["refused", "blank-tag", "no-tag", "not-json", "unreachable"],
)
def test_every_way_the_feed_can_fail_is_one_answer_could_not_check(
    monkeypatch: pytest.MonkeyPatch, answer: _Feed | Exception
) -> None:
    assert _latest(monkeypatch, answer) is None


def test_the_check_names_the_tool_it_is_for(client: TestClient) -> None:
    assert client.post("/api/download-tools/latest", json={"tool": "ffmpeg"}).status_code == 422
    assert client.post("/api/download-tools/latest").status_code == 422
