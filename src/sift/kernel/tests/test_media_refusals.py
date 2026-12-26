# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a tool's refusal means, and that a moment lost to a failed read raises where asked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.media import FFmpegError

pytestmark = pytest.mark.anyio

REFUSED = "Error opening input: Invalid data found when processing input"


def _said(words: str) -> tools.ToolFailed:
    return tools.ToolFailed(f"'ffmpeg' failed: {words}", returncode=1, said=words)


def _wrapped(cause: tools.SubprocessError) -> FFmpegError:
    error = FFmpegError(str(cause))
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    ("error", "failed", "refused"),
    [
        (_said(REFUSED), False, True),
        (_said("Invalid NAL unit size (1 > 2)"), False, True),
        (_said(f"I/O error, then {REFUSED}"), True, False),
        (_said("Input/output error"), True, False),
        (_said("Invalid argument"), False, False),
        (tools.TookTooLong("'ffmpeg' took too long"), True, False),
        (_wrapped(tools.SubprocessError("'ffmpeg' used too much memory")), True, False),
        (_wrapped(_said(REFUSED)), False, True),
        (FFmpegError("ffmpeg failed: Permission denied"), True, False),
    ],
)
def test_a_failed_read_is_told_from_a_refusal_of_the_bytes(
    error: Exception, failed: bool, refused: bool
) -> None:
    assert media.read_failed(error) is failed
    assert media.refuses_the_bytes(str(error)) is refused


@pytest.mark.parametrize(
    ("words", "seek", "lost"),
    [
        ("I/O error", ("-ss", "1"), True),
        ("Invalid argument", ("-ss", "1"), False),
        ("Invalid argument", (), True),
        (REFUSED, (), False),
    ],
    ids=["read-failed", "past-the-end", "picture-asked-whole", "picture-refused"],
)
async def test_a_moment_lost_to_a_failed_read_raises_only_where_asked(
    words: str,
    seek: tuple[str, ...],
    lost: bool,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refused(*_args: object, **_kwargs: object) -> bytes:
        raise _said(words)

    async def first(*_args: object, **_kwargs: object) -> int:
        return 0

    monkeypatch.setattr(tools, "capture", refused)
    monkeypatch.setattr(media, "moving_stream_of", first)
    moments = [media.Moment(seek=seek)]
    how: dict[str, Any] = {
        "filters": "scale=32:32",
        "pixel_format": "gray",
        "frame_bytes": 1024,
        "settings": settings,
        "time_limit": 5,
    }
    source = tmp_path / "one.jpg"
    assert await media.raw_moments(source, moments, **how) == [None]
    if lost:
        with pytest.raises(FFmpegError, match=words):
            await media.raw_moments(source, moments, raise_unread=True, **how)
    else:
        assert await media.raw_moments(source, moments, raise_unread=True, **how) == [None]


@pytest.mark.parametrize(("words", "lost"), [("I/O error", True), (REFUSED, False)])
async def test_a_moments_file_lost_to_a_failed_read_raises_only_where_asked(
    words: str, lost: bool, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(*_args: object, **_kwargs: object) -> bytes:
        raise FFmpegError(f"ffmpeg failed: {words}")

    async def first(*_args: object, **_kwargs: object) -> int:
        return 0

    monkeypatch.setattr(media, "run", refused)
    monkeypatch.setattr(media, "moving_stream_of", first)
    how: dict[str, Any] = {
        "into": tmp_path,
        "suffix": ".bmp",
        "filters": "scale=32:32",
        "output": [],
        "settings": settings,
        "time_limit": 5,
    }
    source, moments = tmp_path / "one.mp4", [media.Moment(seek=("-ss", "1"))]
    assert await media.moments_to_files(source, moments, **how) == [None]
    if lost:
        with pytest.raises(FFmpegError, match=words):
            await media.moments_to_files(source, moments, raise_unread=True, **how)
    else:
        assert await media.moments_to_files(source, moments, raise_unread=True, **how) == [None]
