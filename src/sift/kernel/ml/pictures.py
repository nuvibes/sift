# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import re
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from sift.kernel import lanes, media, subprocess
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.jobs.failure_words import format_refused
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import tool_path
from sift.kernel.media_refusals import refused_for_good, refused_format

log = get_logger(__name__)

STILL = media.Moment(seek=())

TIME_LIMIT_SECONDS = 120.0

MOST_PREPARED_BYTES = 256 * 1024 * 1024

_REFUSED: contextvars.ContextVar[Mapping[Path, str] | None] = contextvars.ContextVar(
    "pictures_refused", default=None
)


class PlansFrames(Protocol):
    @property
    def frames(
        self,
    ) -> Callable[[media.FileFacts], Awaitable[Sequence[media.FrameRequest]]] | None: ...


def held(
    source: Path,
    *,
    filters: str,
    pixel_format: str,
    moment: media.Moment = STILL,
) -> media.Pixels | None:
    refused = _REFUSED.get()
    if refused is not None and source in refused:
        raise media.FFmpegError(refused[source])
    ready = media.prepared_now()
    if ready is None:
        return None
    found = ready.raw(source, [moment], filters=filters, pixel_format=pixel_format)
    return None if found is None else found[0]


def damaged(detail: str) -> str:
    kept = refused_format(detail)
    if kept is not None:
        return format_refused(kept)
    lines = []
    for line in detail.splitlines():
        lowered = line.lower()
        found = [lowered.find(one) for one in media.BROKEN_DATA_PHRASES if one in lowered]
        if not found:
            continue
        bracket = line.find("[")
        start = bracket if 0 <= bracket < min(found) else min(found)
        lines.append(re.sub(r"\s*@\s*[0-9a-fA-Fx]+\]", "]", line[start:]).strip())
    said = "; ".join(dict.fromkeys(lines)) or "the bytes are damaged"
    return f"The decoder refused the picture: {said}"


def still_requests(requests: Sequence[media.FrameRequest]) -> list[media.RawFrames]:
    asks: dict[tuple[str, str], media.RawFrames] = {}
    for request in requests:
        if isinstance(request, media.RawFrames) and request.moments == (STILL,):
            asks.setdefault((request.filters, request.pixel_format), request)
    kept = sorted(asks.values(), key=lambda one: one.frame_bytes)
    while kept and sum(one.frame_bytes for one in kept) > MOST_PREPARED_BYTES:
        kept.pop()
    return kept


def still_graph(requests: Sequence[media.RawFrames]) -> str:
    branches = "".join(f"[s{index}]" for index in range(len(requests)))
    chains = [f"[0:v]split={len(requests)}{branches}"]
    chains += [f"[s{index}]{one.filters}[o{index}]" for index, one in enumerate(requests)]
    return ";\n".join(chains) + "\n"


def still_args(
    source: Path,
    requests: Sequence[media.RawFrames],
    *,
    script: Path,
    workspace: Path,
    settings: Settings,
) -> list[str]:
    argv = [
        settings.ffmpeg_path,
        *media.background_flags(settings),
        "-i",
        tool_path(source),
        "-filter_complex_script",
        tool_path(script),
    ]
    for index, request in enumerate(requests):
        argv += ["-map", f"[o{index}]", "-frames:v", "1", "-pix_fmt", request.pixel_format]
        argv += ["-f", "rawvideo", str(_output(workspace, index))]
    return argv


def _output(workspace: Path, index: int) -> Path:
    return workspace / f"{index:02d}.raw"


def _collect(
    source: Path, requests: Sequence[media.RawFrames], workspace: Path
) -> media.PreparedFrames:
    frames = media.PreparedFrames()
    for index, request in enumerate(requests):
        made = _output(workspace, index)
        raw = made.read_bytes() if made.exists() else b""
        frames.put_raw(source, request, [raw if len(raw) == request.frame_bytes else None])
    return frames


async def decode_still(
    source: Path,
    requests: Sequence[media.RawFrames],
    *,
    workspace: Path,
    settings: Settings,
    time_limit: float = TIME_LIMIT_SECONDS,
) -> media.PreparedFrames:
    script = workspace / "graph.txt"
    await asyncio.to_thread(script.write_text, still_graph(requests), encoding="ascii")
    argv = still_args(source, requests, script=script, workspace=workspace, settings=settings)
    try:
        async with lanes.reading(source):
            await subprocess.capture(
                argv, time_limit=time_limit, priority=subprocess.Priority.BACKGROUND
            )
    except subprocess.SubprocessError as error:
        raise media.FFmpegError(str(error)) from error
    return await asyncio.to_thread(_collect, source, requests, workspace)


@contextlib.contextmanager
def _refusing(source: Path, words: str) -> Iterator[None]:
    token = _REFUSED.set({**(_REFUSED.get() or {}), source: words})
    try:
        yield
    finally:
        _REFUSED.reset(token)


class OnePicture:
    def __init__(self, content: ContentStore, *, settings: Settings) -> None:
        self._content = content
        self._settings = settings

    @contextlib.asynccontextmanager
    async def prepared(self, asset_id: str, passes: Sequence[PlansFrames]) -> AsyncIterator[None]:
        source, requests = await self._plan(asset_id, passes)
        if source is None or not requests:
            yield
            return
        with timing_hook("identify.decode_kept", asset_id=asset_id, asks=len(requests)):
            from sift.kernel import media_stills

            kept = await media_stills.open_still(source, requests, settings=self._settings)
        if kept is not None:
            ready = media.prepared_now()
            with media.prepared(kept if ready is None else ready.merged(kept)):
                yield
            return
        if len(requests) < 2:
            yield
            return
        with tempfile.TemporaryDirectory(prefix="sift-one-picture-") as workspace:
            try:
                with timing_hook("identify.decode_once", asset_id=asset_id, asks=len(requests)):
                    frames = await decode_still(
                        source, requests, workspace=Path(workspace), settings=self._settings
                    )
            except media.FFmpegError as error:
                if not refused_for_good(str(error)):
                    log.warning("ml.pictures.decode_refused", asset_id=asset_id, detail=str(error))
                    yield
                    return
                log.info("ml.pictures.damaged", asset_id=asset_id, detail=str(error))
                with _refusing(source, str(error)):
                    yield
                return
        ready = media.prepared_now()
        with media.prepared(frames if ready is None else ready.merged(frames)):
            yield

    async def _plan(
        self, asset_id: str, passes: Sequence[PlansFrames]
    ) -> tuple[Path | None, list[media.RawFrames]]:
        try:
            source = await media.resolve_decodable(self._content, asset_id, settings=self._settings)
        except (media.MissingAsset, media.NoReadableCopy):
            return None, []
        asset = source.asset
        if asset.media_type != "image" or not asset.width or not asset.height:
            return None, []
        facts = media.FileFacts(
            asset_id=asset_id,
            path=source.path,
            media_type=asset.media_type,
            duration_ms=0,
            width=asset.width,
            height=asset.height,
            fps=0.0,
            size_bytes=source.location.size_bytes or asset.size_bytes or 0,
        )
        requests: list[media.FrameRequest] = []
        for one in passes:
            if one.frames is not None:
                requests.extend(await one.frames(facts))
        return source.path, still_requests(requests)
