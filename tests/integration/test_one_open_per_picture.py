# SPDX-License-Identifier: AGPL-3.0-or-later
"""A picture whose faces, meaning and watermark are all wanted is opened once by its task."""

from __future__ import annotations

import subprocess as system
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.log import JobCost, costing
from sift.kernel.ml import pictures
from sift.slices.faces import frames as face_frames
from sift.slices.faces.models import Box
from sift.slices.semantic import frames as meaning_frames
from sift.slices.watermarks import frames as mark_frames

WIDTH, HEIGHT = 1920, 1080


class _Plans:
    def __init__(self, frames: Any) -> None:
        self.frames = frames


async def test_every_pass_of_a_picture_reads_the_one_decode(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    still = tmp_path / "still.jpg"
    system.run(
        [
            settings.ffmpeg_path,
            *media.BASE_FLAGS,
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={WIDTH}x{HEIGHT}",
            "-frames:v",
            "1",
            str(still),
        ],
        check=True,
        timeout=60,
    )
    asset = SimpleNamespace(media_type="image", width=WIDTH, height=HEIGHT, size_bytes=1)
    source = SimpleNamespace(path=still, asset=asset, location=SimpleNamespace(size_bytes=None))

    async def resolve(*_args: Any, **_kwargs: Any) -> Any:
        return source

    async def faces(facts: media.FileFacts) -> list[media.FrameRequest]:
        return face_frames.frame_requests(facts, density=1.0)

    monkeypatch.setattr(media, "resolve_decodable", resolve)
    passes = [
        _Plans(faces),
        _Plans(meaning_frames.frame_requests),
        _Plans(mark_frames.frame_requests),
    ]
    cost = JobCost()
    with costing(cost):
        async with pictures.OnePicture(None, settings=settings).prepared("a", passes):  # type: ignore[arg-type]
            reader = face_frames.Reader(settings)
            seen = [
                one
                async for one in reader.stream(
                    still, media_type="image", width=WIDTH, height=HEIGHT, timestamps=[0]
                )
            ]
            closer = await reader.windows(
                still,
                media_type="image",
                width=WIDTH,
                height=HEIGHT,
                wanted=[(0, Box(x=10, y=10, width=40, height=40))],
            )
            described = await meaning_frames.Reader(settings).read(
                still, media_type="image", duration_ms=0
            )
            mark = await mark_frames.read(
                still,
                media_type="image",
                width=WIDTH,
                height=HEIGHT,
                duration_ms=0,
                settings=settings,
            )
    assert seen and closer[0] is not None and described and mark is not None
    assert cost.opens == 1
