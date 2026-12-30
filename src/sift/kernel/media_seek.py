# SPDX-License-Identifier: AGPL-3.0-or-later
"""One seeked read of each moment for every consumer of a file.

Where seeking is cheaper than one decode (`media.choose_read_shape`), each moment any consumer asks
for is still read once: its seeked input split into each consumer's filters, the very chain
`media.raw_stream_args` gives each, so every consumer is handed the pixels its own seek reads.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

from sift.kernel import lanes, media, subprocess
from sift.kernel.config import Settings
from sift.kernel.log import get_logger
from sift.kernel.long_paths import tool_path
from sift.kernel.media_frames import _output_of

log = get_logger(__name__)


def seek_once_graph(
    moments: Sequence[media.Moment],
    requests: Sequence[media.RawFrames],
    *,
    stream: int = 0,
    shape: media.Shape | None = None,
) -> str:
    """Per seeked input, its first frame split once, each branch through its consumer's filters."""
    picked = media._picked(stream)
    asked = [media._step_for(request, shape) + request.filters for request in requests]
    chains: list[str] = []
    for i, moment in enumerate(moments):
        takers = [
            (r, request.moments.index(moment))
            for r, request in enumerate(requests)
            if moment in request.moments
        ]
        split = "".join(f"[s{i}_{r}]" for r, _ in takers)
        chains.append(f"[{i}:{picked}]{media._FIRST_FRAME},split={len(takers)}{split}")
        chains += [f"[s{i}_{r}]{asked[r]}[o{r}_{m}]" for r, m in takers]
    return ";\n".join(chains) + "\n"


def seek_once_args(
    source: Path,
    moments: Sequence[media.Moment],
    requests: Sequence[media.RawFrames],
    *,
    script: Path,
    workspace: Path,
    settings: Settings,
) -> list[str]:
    """Every moment of `moments` seeked once, each request's frames written under `workspace`."""
    argv = [settings.ffmpeg_path, *media.seek_flags(), *media._inputs(source, moments, settings)]
    argv += ["-filter_complex_script", tool_path(script)]
    for r, request in enumerate(requests):
        for m, moment in enumerate(request.moments):
            # A moment asked twice is read once, as its first.
            if moment in moments and request.moments.index(moment) == m:
                argv += ["-map", f"[o{r}_{m}]", "-frames:v", "1", "-fps_mode", "passthrough"]
                argv += ["-pix_fmt", request.pixel_format, "-f", "rawvideo"]
                argv.append(str(_output_of(workspace, r, m, request)))
    return argv


def _collect(
    source: Path, requests: Sequence[media.RawFrames], workspace: Path
) -> media.PreparedFrames:
    """Each ask whose every moment came back whole. Blocking, for a thread."""
    frames = media.PreparedFrames()
    for r, request in enumerate(requests):
        found: list[media.Pixels | None] = []
        for moment in request.moments:
            made = _output_of(workspace, r, request.moments.index(moment), request)
            raw = made.read_bytes() if made.exists() else b""
            found.append(raw if len(raw) == request.frame_bytes else None)
        if None not in found:
            frames.put_raw(source, request, found)
    return frames


async def seek_once(
    source: Path,
    requests: Sequence[media.RawFrames],
    *,
    workspace: Path,
    settings: Settings,
    time_limit: float,
    priority: subprocess.Priority = subprocess.Priority.BACKGROUND,
) -> media.PreparedFrames:
    """Seek each moment any request asks for once, in as few processes as the line and the memory
    allow. A request is prepared only where every one of its moments came back: the rest read as
    they would have. `FFmpegError` where a process would not run or its line is too long."""
    wanted = list(dict.fromkeys(moment for request in requests for moment in request.moments))
    size = await media.moments_per_process(source, wanted, settings=settings, priority=priority)
    reading = await media._reading_of(source, settings=settings, priority=priority)
    script = workspace / "graph.txt"
    for start in range(0, len(wanted), size):
        chunk = wanted[start : start + size]
        graph = seek_once_graph(chunk, requests, stream=reading.stream, shape=reading.shape)
        await asyncio.to_thread(script.write_text, graph, encoding="ascii")
        argv = seek_once_args(
            source, chunk, requests, script=script, workspace=workspace, settings=settings
        )
        if not media.decode_once_fits(argv):
            raise media.FFmpegError("too many moments for one command line")
        try:
            async with lanes.reading(source):
                with media._running_tool():
                    await subprocess.run(
                        argv, time_limit=time_limit, capture_stdout=False, priority=priority
                    )
        except subprocess.SubprocessError as error:
            raise media.FFmpegError(str(error)) from error
    frames = await asyncio.to_thread(_collect, source, requests, workspace)
    log.info("media.seek_once", source=str(source), moments=len(wanted), prepared=frames.count)
    return frames
