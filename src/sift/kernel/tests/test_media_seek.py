# SPDX-License-Identifier: AGPL-3.0-or-later
"""One seeked read of each moment for every consumer of a file."""

from __future__ import annotations

import subprocess as system
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media, media_seek
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings


def _clip(settings: Settings, target: Path) -> Path:
    system.run(
        [
            settings.ffmpeg_path,
            *media.BASE_FLAGS,
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x120:rate=15",
            "-t",
            "5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        check=True,
        timeout=60,
    )
    return target


def _ask(filters: str, side: int, *seconds: float) -> media.RawFrames:
    return media.RawFrames(
        moments=tuple(media.Moment(seek=("-ss", f"{one:.3f}")) for one in seconds),
        filters=filters,
        pixel_format="rgb24",
        frame_bytes=side * side * 3,
    )


async def test_each_ask_gets_its_own_seeks_pixels_from_one_read(
    tmp_path: Path, settings: Settings
) -> None:
    clip = _clip(settings, tmp_path / "clip.mp4")
    small = _ask("scale=16:16", 16, 1.0, 2.0)
    large = _ask("scale=32:32:flags=bilinear", 32, 2.0, 3.0)
    work = tmp_path / "work"
    work.mkdir()
    made = await media_seek.seek_once(
        clip, [small, large], workspace=work, settings=settings, time_limit=60
    )
    for ask in (small, large):
        alone = await media.raw_moments(
            clip,
            ask.moments,
            filters=ask.filters,
            pixel_format="rgb24",
            frame_bytes=ask.frame_bytes,
            settings=settings,
            time_limit=60,
        )
        assert made.raw(clip, ask.moments, filters=ask.filters, pixel_format="rgb24") == alone


async def test_only_whole_asks_are_prepared_and_a_refusal_is_said(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A moment past the end leaves its ask to read alone; an ask naming a moment twice reads it
    once; a line past the budget and a tool that will not run are refusals."""
    clip = _clip(settings, tmp_path / "clip.mp4")
    whole = _ask("scale=16:16", 16, 1.0, 1.0)
    past = _ask("scale=8:8", 8, 1.0, 35.0)
    made = await media_seek.seek_once(
        clip, [whole, past], workspace=tmp_path, settings=settings, time_limit=60
    )
    assert made.holds(clip, whole) and not made.holds(clip, past)

    monkeypatch.setattr(media, "decode_once_fits", lambda _argv: False)
    with pytest.raises(media.FFmpegError, match="too many moments"):
        await media_seek.seek_once(
            clip, [whole], workspace=tmp_path, settings=settings, time_limit=60
        )
    monkeypatch.undo()

    async def will_not_run(*_args: Any, **_kwargs: Any) -> Any:
        raise tools.SubprocessError("could not run it")

    monkeypatch.setattr(tools, "run", will_not_run)
    with pytest.raises(media.FFmpegError, match="could not run it"):
        await media_seek.seek_once(
            clip, [whole], workspace=tmp_path, settings=settings, time_limit=60
        )


@pytest.mark.parametrize("moments", [(1.0, 2.0), (1.0,)])
async def test_a_tool_refused_as_a_launcher_is_not_a_moment_that_went_missing(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch, moments: tuple[float, ...]
) -> None:
    """Any other refusal leaves a moment empty; this one is the tool's, so it reaches the task."""
    refused = tools._launcher("ffmpeg")

    async def capture(*_: Any, **__: Any) -> bytes:
        raise refused

    monkeypatch.setattr(tools, "capture", capture)
    ask = _ask("scale=16:16", 16, *moments)
    with pytest.raises(tools.ToolIsALauncher):
        await media.raw_moments(
            tmp_path / "clip.mp4",
            ask.moments,
            filters=ask.filters,
            pixel_format="rgb24",
            frame_bytes=ask.frame_bytes,
            settings=settings,
            time_limit=60,
        )
