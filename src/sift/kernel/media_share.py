# SPDX-License-Identifier: AGPL-3.0-or-later
"""How background tools share the device, and the frames prepared for the task on this stack."""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
from collections.abc import Iterator
from pathlib import Path

from sift.kernel import budget, hardware, subprocess
from sift.kernel.config import Settings
from sift.kernel.media_frames import PreparedFrames
from sift.kernel.subprocess_policy import DECODERS, DENIED, FFPROBE, USUAL, decoder, kept_from

#: The most memory ffmpeg may allocate for one buffer, against a malformed file's huge ask.
MAX_ALLOC_BYTES = str(1 << 30)

#: Prepended to every invocation; without `-nostdin` ffmpeg reads the server's own input.
BASE_FLAGS: tuple[str, ...] = (
    "-hide_banner",
    "-loglevel",
    "error",
    "-nostdin",
    "-y",
    "-max_alloc",
    MAX_ALLOC_BYTES,
)


#: How many jobs the pool really runs, as the settings say; None until the pool is configured.
_jobs_at_once: int | None = None


def set_jobs_at_once(workers: int) -> bool:
    """Record how many jobs really run together. True when the number actually changed."""
    global _jobs_at_once
    if workers < 1 or workers == _jobs_at_once:
        return False
    _jobs_at_once = workers
    return True


def jobs_at_once(settings: Settings) -> int:
    """How many jobs run together: what the pool was told, or the hardware answer before it was."""
    if _jobs_at_once is not None:
        return _jobs_at_once
    return max(1, hardware.worker_concurrency(settings))


#: The workers running and the percent of the device they share, or None for the whole device.
_share: tuple[int, int] | None = None


def set_share(*, running: int, percent: int) -> bool:
    """Record the share in force: `running` workers sharing `percent` of the device.

    Below the whole device, each background tool is also held to its threads by the system.
    True when the share changed.
    """
    global _share
    share = (max(1, running), min(budget.WHOLE_DEVICE, max(1, percent)))
    if share == _share:
        return False
    _share = share
    cores = os.cpu_count() or 1
    threads = budget.tool_threads(cores, running=share[0], percent=share[1])
    held = share[1] < budget.WHOLE_DEVICE
    subprocess.hold_background(budget.processor_rate(threads, cores) if held else None)
    return True


#: Background tools running now through this module, and whether this task is one of them.
_tools_running = 0
_COUNTED: contextvars.ContextVar[bool] = contextvars.ContextVar("tool_counted", default=False)


@contextlib.contextmanager
def _running_tool() -> Iterator[None]:
    """Count a tool, or a run of them, while it runs, so the next one sizes itself by it."""
    global _tools_running
    if _COUNTED.get():
        yield
        return
    token = _COUNTED.set(True)
    _tools_running += 1
    try:
        yield
    finally:
        _tools_running -= 1
        _COUNTED.reset(token)


def tools_sharing(settings: Settings) -> int:
    """How many tools share the device with the one about to start, itself included.

    On the whole device, the tools actually running: a file read alone gets the machine rather
    than one worker's share of it. Stepped back, the share in force, which the processor rate
    each tool is held to was set from.
    """
    if _share is None:
        running, percent = jobs_at_once(settings), budget.WHOLE_DEVICE
    else:
        running, percent = _share
    if percent < budget.WHOLE_DEVICE:
        return running
    others = _tools_running - (1 if _COUNTED.get() else 0)
    return max(1, min(running, others + 1))


def background_threads(settings: Settings) -> int:
    """How many threads one background ffmpeg may use: its share of the share in force.

    Left alone ffmpeg sizes its pool from the cores, per process, and the app queues behind them.
    """
    cores = os.cpu_count() or 1
    percent = budget.WHOLE_DEVICE if _share is None else _share[1]
    return budget.tool_threads(cores, running=tools_sharing(settings), percent=percent)


def background_flags(settings: Settings) -> tuple[str, ...]:
    """`BASE_FLAGS` plus a thread cap on decoding and the filter graph; an encoder needs its own."""
    share = str(background_threads(settings))
    return (*BASE_FLAGS, "-threads", share, "-filter_threads", share)


#: What ffmpeg says when a stream names a colour matrix its filters refuse (H.273's "reserved").
COLOUR_REFUSED = "invalid color space"

#: Per codec, the bitstream filter that rewrites the matrix a stream says it was coded with.
MATRIX_FILTERS: dict[str, str] = {
    "h264": "h264_metadata",
    "hevc": "hevc_metadata",
    "mpeg2video": "mpeg2_metadata",
    "av1": "av1_metadata",
}

#: The matrix such a stream is read with instead: BT.709 from HD up, BT.601 below (H.273 codes).
HD_HEIGHT = 720
BT709_MATRIX = 1
BT601_MATRIX = 6

#: How long the look at a refused file's stream may take, in seconds.
_LOOK_SECONDS = 30.0


def matrix_filter(codec: str, height: int) -> str | None:
    """The input filter that gives a stream of `codec` a matrix ffmpeg accepts, or None."""
    name = MATRIX_FILTERS.get(codec)
    if name is None:
        return None
    matrix = BT709_MATRIX if height >= HD_HEIGHT else BT601_MATRIX
    return f"{name}=matrix_coefficients={matrix}"


async def _stream_of(ffmpeg: str, source: str) -> tuple[str, int] | None:
    """The codec and height of `source`'s first video stream, asked of the ffprobe beside
    `ffmpeg`; None where it cannot be asked."""
    tool = Path(ffmpeg)
    probe = tool.with_name(tool.name.replace("ffmpeg", "ffprobe"))
    if probe == tool:
        return None
    argv = [str(probe), "-v", "error", "-select_streams", "v:0"]
    argv += ["-show_entries", "stream=codec_name,height", "-of", "json", source]
    try:
        said = json.loads(await subprocess.capture(argv, time_limit=_LOOK_SECONDS))
        stream = said["streams"][0]
        return str(stream["codec_name"]), int(stream.get("height") or 0)
    except (subprocess.SubprocessError, ValueError, LookupError, TypeError):
        return None


async def mend_colour(argv: list[str], said: str) -> list[str] | None:
    """An ffmpeg command refused for its input's colour matrix, with each file input read as
    `matrix_filter` says; None where it is not that refusal or nothing can be mended.

    The matrix is checked as the filter graph takes its first frame, and a stream may change it
    part way, so no filter inside the graph can mend it: only the stream itself, before decoding.
    """
    if COLOUR_REFUSED not in said.lower() or "ffmpeg" not in Path(argv[0]).name.lower():
        return None
    if "-bsf:v" in argv:
        return None
    looks: dict[str, str | None] = {}
    mended: list[str] = []
    for index, word in enumerate(argv):
        source = argv[index + 1] if word == "-i" and index + 1 < len(argv) else None
        if source is not None and not source.startswith("pipe:"):
            if source not in looks:
                found = await _stream_of(argv[0], source)
                looks[source] = None if found is None else matrix_filter(*found)
            if looks[source] is not None:
                mended += ["-bsf:v", str(looks[source])]
        mended.append(word)
    return mended if any(looks.values()) else None


async def mend_decoders(argv: list[str], said: str) -> list[str] | None:
    """An ffmpeg command given only the usual decoders (`subprocess_policy.USUAL`), with the ones
    it was refused added; None where one is denied, or nothing was refused."""
    named = kept_from(said)
    if not named or not DENIED.keys().isdisjoint(named) or DECODERS in argv:
        return None
    listed = ",".join([USUAL, *sorted(named)])
    if decoder(argv) == FFPROBE:
        return [argv[0], DECODERS, listed, *argv[1:]]
    mended: list[str] = []
    for word in argv:
        mended += [DECODERS, listed, word] if word == "-i" else [word]
    return mended


subprocess.mends_refusals(mend_colour)
subprocess.mends_refusals(mend_decoders)


#: The frames prepared for the task on this stack, unknown to the consumers three features deep.
_PREPARED: contextvars.ContextVar[PreparedFrames | None] = contextvars.ContextVar(
    "prepared_frames", default=None
)


def prepared_now() -> PreparedFrames | None:
    """The frames prepared for the task on this stack, if any."""
    return _PREPARED.get()


@contextlib.contextmanager
def prepared(frames: PreparedFrames) -> Iterator[None]:
    """Hand these frames to every `raw_moments` and `moments_to_files` call inside."""
    token = _PREPARED.set(frames)
    try:
        yield
    finally:
        _PREPARED.reset(token)
