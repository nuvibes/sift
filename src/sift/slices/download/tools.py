# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
from dataclasses import dataclass
from typing import Annotated, Literal

import aiohttp
from fastapi import APIRouter, Depends
from pydantic import ConfigDict

from sift.kernel import chromaprint
from sift.kernel.access import Viewer
from sift.kernel.config import Settings, get_settings, vendored_tool
from sift.kernel.http import read_capped
from sift.kernel.log import get_logger
from sift.kernel.subprocess import SubprocessError, run
from sift.kernel.system_proxy import SIGN_IN, ProxyTrouble, TroubleReason, trouble_of
from sift.kernel.wire import Wire
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.download.sources.net import feed_session
from sift.slices.download.sources.tuning import GALLERYDL_BINARY, JS_RUNTIME, YTDLP_BINARY

log = get_logger(__name__)

router = APIRouter(tags=["download"])

YTDLP_RELEASE_FEED = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"

VERSION_TIME_LIMIT_SECONDS = 30.0

FEED_TIMEOUT_SECONDS = 10.0
MAX_FEED_BYTES = 512 * 1024

_ENGINE_LINE = re.compile(r"JS runtimes:\s*(?P<found>\S.*)$", re.M)

_ENGINE_NAMES = {
    "quickjs-ng": "QuickJS-NG",
    "quickjs": "QuickJS",
    "deno": "Deno",
    "node": "Node.js",
    "bun": "Bun",
}

_FFMPEG_VERSION = re.compile(r"^ffmpeg version (?P<version>\S+)")


class DownloadTool(Wire):
    """One tool the downloader runs, as this install runs it."""

    key: str
    name: str
    version: str | None
    shipped: bool


class DownloadTools(Wire):
    """Every download tool, in the order Settings draws them."""

    tools: list[DownloadTool]


class LatestAsked(Wire):
    """Which tool to look up: only yt-dlp, the one that goes stale in weeks."""

    model_config = ConfigDict(extra="forbid")

    tool: Literal["yt-dlp"]


class DownloadToolRelease(Wire):
    """What pressing "check" found out about one tool."""

    key: str
    running: str | None
    latest: str | None
    newer: bool
    problem: TroubleReason | None = None


@dataclass(frozen=True, slots=True)
class _Said:
    text: str | None


async def _ask(argv: list[str]) -> _Said:
    try:
        done = await run(argv, time_limit=VERSION_TIME_LIMIT_SECONDS)
    except SubprocessError as exc:
        log.info("download.tools.no_answer", tool=argv[0], reason=str(exc))
        return _Said(None)
    return _Said(
        done.stdout.decode("utf-8", "replace") + "\n" + done.stderr.decode("utf-8", "replace")
    )


def _first_line(said: _Said) -> str | None:
    if said.text is None:
        return None
    return next((line.strip() for line in said.text.splitlines() if line.strip()), None)


def read_engine(said: str | None) -> tuple[str, str | None]:
    if said is None:
        return "unknown", None
    match = _ENGINE_LINE.search(said)
    if match is None:
        return "unknown", None
    found = match["found"].strip().split(",")[0].strip()
    for spelled in sorted(_ENGINE_NAMES, key=len, reverse=True):
        if found.startswith(f"{spelled}-"):
            return _ENGINE_NAMES[spelled], found[len(spelled) + 1 :]
    return found, None


def ffmpeg_version(banner: str) -> str | None:
    match = _FFMPEG_VERSION.match(banner.strip())
    return match["version"] if match else None


def _is_shipped(path: str, name: str) -> bool:
    return path != name and path == vendored_tool(name)


async def _measure() -> DownloadTools:
    settings = get_settings()
    banner, ytdlp, gallerydl, engine = await asyncio.gather(
        chromaprint.tool_version(settings),
        _ask([YTDLP_BINARY, "--version"]),
        _ask([GALLERYDL_BINARY, "--version"]),
        _ask([YTDLP_BINARY, "-v", "--js-runtimes", JS_RUNTIME]),
    )
    engine_name, engine_version = read_engine(engine.text)
    return DownloadTools(
        tools=[
            DownloadTool(
                key="ffmpeg",
                name="ffmpeg",
                version=ffmpeg_version(banner),
                shipped=_is_shipped(settings.ffmpeg_path, "ffmpeg"),
            ),
            DownloadTool(
                key="yt-dlp",
                name="yt-dlp",
                version=_first_line(ytdlp),
                shipped=_is_shipped(YTDLP_BINARY, "yt-dlp"),
            ),
            DownloadTool(
                key="gallery-dl",
                name="gallery-dl",
                version=_first_line(gallerydl),
                shipped=_is_shipped(GALLERYDL_BINARY, "gallery-dl"),
            ),
            DownloadTool(
                key="js-runtime",
                name=engine_name,
                version=engine_version,
                shipped=engine_version is not None and _is_shipped(vendored_tool("qjs"), "qjs"),
            ),
        ]
    )


KEPT_FILE = "download-tools.json"

_Signature = list[list[str | int | None]]


def _signature(settings: Settings) -> _Signature:
    found: _Signature = []
    for name in (settings.ffmpeg_path, YTDLP_BINARY, GALLERYDL_BINARY, vendored_tool("qjs")):
        path = shutil.which(name) or name
        try:
            stat = os.stat(path)
        except OSError:
            found.append([name, None, None])
        else:
            found.append([path, stat.st_size, stat.st_mtime_ns])
    return found


def _read_kept(settings: Settings) -> tuple[_Signature, DownloadTools | None]:
    signature = _signature(settings)
    try:
        kept = json.loads((settings.cache_dir / KEPT_FILE).read_text("utf-8"))
        if kept["signature"] == signature:
            return signature, DownloadTools.model_validate(kept["tools"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return signature, None


def _keep(settings: Settings, signature: _Signature, answer: DownloadTools) -> None:
    if any(tool.version is None for tool in answer.tools):
        return
    target = settings.cache_dir / KEPT_FILE
    written = {"signature": signature, "tools": answer.model_dump(mode="json")}
    with contextlib.suppress(OSError):
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        part.write_text(json.dumps(written), "utf-8", newline="\n")
        os.replace(part, target)  # nosemgrep: sift-no-file-removal-outside-delete-trash


async def _kept_or_measured() -> DownloadTools:
    settings = get_settings()
    signature, kept = await asyncio.to_thread(_read_kept, settings)
    if kept is not None:
        return kept
    answer = await _measure()
    await asyncio.to_thread(_keep, settings, signature, answer)
    return answer


class _Measured:
    def __init__(self) -> None:
        self._answer: DownloadTools | None = None
        self._lock = asyncio.Lock()

    async def get(self) -> DownloadTools:
        async with self._lock:
            if self._answer is None:
                self._answer = await _kept_or_measured()
            return self._answer

    def forget(self) -> None:
        self._answer = None


MEASURED = _Measured()


def _calendar(version: str | None) -> tuple[int, ...] | None:
    # quirk: yt-dlp may write one release as 2026.08.19 or as 2026.8.19
    if not version:
        return None
    parts = version.strip().lstrip("v").split(".")
    if len(parts) < 3 or not all(part.isdecimal() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def is_newer(latest: str | None, running: str | None) -> bool:
    later, now = _calendar(latest), _calendar(running)
    return later is not None and now is not None and later > now


async def fetch_latest_ytdlp() -> str | None:
    try:
        async with (
            feed_session("tools_feed", YTDLP_RELEASE_FEED) as session,
            session.get(
                YTDLP_RELEASE_FEED,
                timeout=aiohttp.ClientTimeout(total=FEED_TIMEOUT_SECONDS),
                headers={"Accept": "application/json"},
            ) as response,
        ):
            if response.status == SIGN_IN:
                raise ProxyTrouble("proxy_sign_in")
            if response.status != 200:
                return None
            body = await read_capped(response.content, MAX_FEED_BYTES)
        tag = json.loads(body).get("tag_name")
    except Exception as exc:
        trouble = trouble_of(exc)
        log.info(
            "download.tools.check_failed", proxy=trouble.reason if trouble is not None else None
        )
        if trouble is not None:
            raise trouble from exc
        return None
    return tag.strip() if isinstance(tag, str) and tag.strip() else None


@router.get("/download-tools")
async def download_tools(
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> DownloadTools:
    """The download tools this install runs, and the version of each."""
    del viewer
    return await MEASURED.get()


@router.post("/download-tools/latest", dependencies=[Depends(csrf_protect)])
async def check_latest(
    asked: LatestAsked,
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> DownloadToolRelease:
    """Whether a tool has a newer release; pressed by a person, never run on its own."""
    del viewer
    running = next(tool.version for tool in (await MEASURED.get()).tools if tool.key == asked.tool)
    try:
        latest = await fetch_latest_ytdlp()
    except ProxyTrouble as trouble:
        return DownloadToolRelease(
            key=asked.tool, running=running, latest=None, newer=False, problem=trouble.reason
        )
    return DownloadToolRelease(
        key=asked.tool, running=running, latest=latest, newer=is_newer(latest, running)
    )


__all__ = [
    "MEASURED",
    "YTDLP_RELEASE_FEED",
    "DownloadTool",
    "DownloadToolRelease",
    "DownloadTools",
    "LatestAsked",
    "check_latest",
    "download_tools",
    "fetch_latest_ytdlp",
    "ffmpeg_version",
    "is_newer",
    "read_engine",
    "router",
]
