# SPDX-License-Identifier: AGPL-3.0-or-later
"""A stream that names a colour matrix ffmpeg's filters refuse is read with a sane one."""

from __future__ import annotations

import subprocess as system
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media, media_share
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.jobs.retrying import cannot_change
from sift.kernel.ml import pictures


def _make(settings: Settings, target: Path, *args: str, size: str = "320x180") -> Path:
    system.run(
        [
            settings.ffmpeg_path,
            *media.BASE_FLAGS,
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={size}:rate=25",
            "-t",
            "1",
            "-pix_fmt",
            "yuv420p",
            *args,
            str(target),
        ],
        check=True,
        timeout=60,
    )
    return target


def _reserved(settings: Settings, target: Path, *, size: str = "320x180") -> Path:
    """An H.264 clip whose stream names matrix 3, which H.273 reserves."""
    return _make(
        settings, target, "-c:v", "libx264", "-bsf:v", "h264_metadata=matrix_coefficients=3"
    )


def _frame_args(source: Path, settings: Settings, filters: str = "scale=32:18") -> list[str]:
    return media.raw_frame_args(
        source, pictures.STILL, filters=filters, pixel_format="rgb24", settings=settings
    )


async def test_a_reserved_matrix_is_read_as_bt601_below_hd_and_bt709_from_hd(
    tmp_path: Path, settings: Settings
) -> None:
    source = _reserved(settings, tmp_path / "reserved.mp4")
    argv = _frame_args(source, settings)
    with pytest.raises(tools.ToolFailed, match="Invalid color space") as refused:
        await tools._capture_once(argv, time_limit=60, priority=tools.Priority.BACKGROUND)

    mended = await media_share.mend_colour(argv, refused.value.said)
    assert mended is not None
    at = mended.index("-i")
    assert mended[at - 2 : at] == ["-bsf:v", "h264_metadata=matrix_coefficients=6"]
    assert len(await tools.capture(argv, time_limit=60)) == 32 * 18 * 3
    # A piped input is left as it is; a file named twice is probed one time and mended twice.
    twice = [argv[0], "-i", "pipe:0", "-i", str(source), "-i", str(source)]
    assert await media_share.mend_colour(twice, refused.value.said) == [
        argv[0],
        "-i",
        "pipe:0",
        *("-bsf:v", "h264_metadata=matrix_coefficients=6", "-i", str(source)),
        *("-bsf:v", "h264_metadata=matrix_coefficients=6", "-i", str(source)),
    ]
    assert media_share.matrix_filter("hevc", 720) == "hevc_metadata=matrix_coefficients=1"
    assert media_share.matrix_filter("mjpeg", 720) is None


async def test_a_matrix_that_changes_part_way_is_read_to_the_end(
    tmp_path: Path, settings: Settings
) -> None:
    """Two clips joined without a new encode: the second's matrix is met only part way."""
    tagged = _make(
        settings, tmp_path / "a.ts", "-c:v", "libx264", "-colorspace", "bt709", "-f", "mpegts"
    )
    reserved = _make(
        settings,
        tmp_path / "b.ts",
        "-c:v",
        "libx264",
        "-bsf:v",
        "h264_metadata=matrix_coefficients=3",
        "-f",
        "mpegts",
    )
    joined = tmp_path / "joined.ts"
    joined.write_bytes(tagged.read_bytes() + reserved.read_bytes())
    held = tmp_path / "joined.mkv"
    # By the bare tool: Sift takes no .ts file, so its own starts are not given the reader.
    copied = [settings.ffmpeg_path, "-v", "error", "-i", str(joined), "-c", "copy", str(held)]
    system.run(copied, check=True, timeout=60)
    argv = [
        settings.ffmpeg_path,
        *media.BASE_FLAGS,
        "-i",
        str(held),
        "-vf",
        "fps=2,scale=32:18",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    assert system.run(argv, check=False, capture_output=True, timeout=60).returncode != 0
    result = await tools.run(argv, time_limit=60)
    assert result.returncode == 0
    assert len(result.stdout) >= 3 * 32 * 18 * 3


async def test_the_one_decode_of_a_still_graph_is_mended_too(
    tmp_path: Path, settings: Settings
) -> None:
    source = _reserved(settings, tmp_path / "reserved.mp4")
    asks = [
        media.RawFrames(
            moments=(pictures.STILL,),
            filters=f"scale={n}:{n}",
            pixel_format="rgb24",
            frame_bytes=n * n * 3,
        )
        for n in (8, 16)
    ]
    work = tmp_path / "work"
    work.mkdir()
    prepared = await pictures.decode_still(source, asks, workspace=work, settings=settings)
    for ask in asks:
        found = prepared.raw(source, [pictures.STILL], filters=ask.filters, pixel_format="rgb24")
        assert found is not None and found[0] is not None


async def test_a_well_tagged_file_is_read_untouched_and_once(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _make(settings, tmp_path / "tagged.mp4", "-c:v", "libx264", "-colorspace", "bt709")
    launched: list[list[str]] = []
    real = tools._capture_once

    async def counted(argv: list[str], **kwargs: Any) -> bytes:
        launched.append(argv)
        return await real(argv, **kwargs)

    monkeypatch.setattr(tools, "_capture_once", counted)
    assert len(await tools.capture(_frame_args(source, settings), time_limit=60)) == 32 * 18 * 3
    assert len(launched) == 1 and "-bsf:v" not in launched[0]


async def test_what_cannot_be_mended_is_refused_once_as_broken_and_never_retried(
    tmp_path: Path, settings: Settings
) -> None:
    said = "[graph 0 input from stream 0:0 @ 0000] Invalid color space"
    argv = _frame_args(tmp_path / "x.mp4", settings)
    # Not that refusal, not ffmpeg, already mended, or no stream to look at.
    assert await media_share.mend_colour(argv, "Decode error rate 1") is None
    assert await media_share.mend_colour(["ffprobe", "-i", "x"], said) is None
    assert await media_share.mend_colour([*argv[:1], "-bsf:v", "x", *argv[1:]], said) is None
    assert await media_share.mend_colour(argv, said) is None
    assert await media_share._stream_of("tool", "x") is None
    still = tmp_path / "still.png"
    _make(settings, still, "-frames:v", "1")
    assert await media_share._stream_of(settings.ffmpeg_path, str(still)) == ("png", 180)
    assert await media_share.mend_colour(_frame_args(still, settings), said) is None
    error = media.FFmpegError(f"ffmpeg.exe failed with exit code 4294967274: {said}")
    assert media.is_broken_data(str(error)) and cannot_change(error)
    assert "Invalid color space" in pictures.damaged(str(error))
