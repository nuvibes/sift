# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel import media
from sift.kernel import subprocess as kernel_subprocess
from sift.kernel.config import Settings
from sift.slices.semantic import frames as semantic_frames
from sift.slices.semantic.embed import FRAME_SIZE
from sift.slices.semantic.frames import Reader

pytestmark = pytest.mark.unit

STRIDE = FRAME_SIZE * FRAME_SIZE * 3


class Decoder:
    def __init__(self, answers: list[bytes | Exception]) -> None:
        self.answers = answers
        self.argvs: list[list[str]] = []

    async def __call__(self, argv: list[str], **_: Any) -> bytes:
        self.argvs.append(argv)
        answer = self.answers.pop(0) if self.answers else b""
        if isinstance(answer, Exception):
            raise answer
        return answer


def one_picture(value: int = 1) -> bytes:
    return bytes([value]) * STRIDE


@pytest.fixture
def decoder(monkeypatch: pytest.MonkeyPatch) -> Decoder:
    stub = Decoder([])
    monkeypatch.setattr(semantic_frames, "subprocess_capture", stub)
    monkeypatch.setattr(kernel_subprocess, "capture", stub)
    return stub


def whole_stream(*pictures: bytes) -> bytes:
    return b"".join(pictures)


async def test_a_still_is_read_once_at_its_only_moment(
    settings: Settings, decoder: Decoder
) -> None:
    decoder.answers = [one_picture()]

    moments = await Reader(settings).read(Path("still.jpg"), media_type="image", duration_ms=0)

    assert [moment.at_ms for moment in moments] == [0]
    assert len(decoder.argvs) == 1


async def test_a_still_the_task_decoded_once_is_not_decoded_again(
    settings: Settings, decoder: Decoder
) -> None:
    from sift.kernel.ml import pictures

    path = Path("still.jpg")
    ready = media.PreparedFrames()
    ready.put_raw(
        path,
        media.RawFrames(
            moments=(pictures.STILL,),
            filters=semantic_frames.FRAME_FILTER,
            pixel_format=semantic_frames.FRAME_PIXELS,
            frame_bytes=STRIDE,
        ),
        [one_picture(7)],
    )
    with media.prepared(ready):
        moments = await Reader(settings).read(path, media_type="image", duration_ms=0)

    assert decoder.argvs == []
    assert len(moments) == 1 and int(moments[0].pixels[0, 0, 0]) == 7


async def test_a_video_is_read_at_every_moment_of_the_ladder(
    settings: Settings, decoder: Decoder
) -> None:
    wanted = semantic_frames.moments_for(5_000)
    decoder.answers = [whole_stream(*(one_picture(index + 1) for index in range(len(wanted))))]

    moments = await Reader(settings).read(Path("clip.mp4"), media_type="video", duration_ms=5_000)

    assert tuple(moment.at_ms for moment in moments) == wanted
    assert len(decoder.argvs) == 1
    assert decoder.argvs[0].count("-i") == len(wanted)


async def test_the_same_picture_twice_is_kept_once(settings: Settings, decoder: Decoder) -> None:
    wanted = semantic_frames.moments_for(5_000)
    decoder.answers = [whole_stream(*(one_picture(9) for _ in wanted))]

    moments = await Reader(settings).read(Path("clip.mp4"), media_type="video", duration_ms=5_000)

    assert len(moments) == 1


async def test_one_unreadable_moment_does_not_lose_the_file(
    settings: Settings, decoder: Decoder
) -> None:
    from sift.kernel.subprocess import SubprocessError

    wanted = semantic_frames.moments_for(5_000)
    decoder.answers = [
        whole_stream(*(one_picture(index + 1) for index in range(len(wanted) - 1))),
        SubprocessError("truncated"),
        *(one_picture(index + 1) for index in range(len(wanted) - 1)),
    ]

    moments = await Reader(settings).read(Path("clip.mp4"), media_type="video", duration_ms=5_000)

    assert len(moments) == len(wanted) - 1
    assert [moment.at_ms for moment in moments] == list(wanted[1:])


async def test_a_gif_is_read_in_one_pass_and_thinned(settings: Settings, decoder: Decoder) -> None:
    decoder.answers = [b"".join(one_picture(index + 1) for index in range(50))]

    moments = await Reader(settings).read(Path("clip.gif"), media_type="gif", duration_ms=5_000)

    assert len(decoder.argvs) == 1
    assert len(moments) == len(semantic_frames.moments_for(5_000))
    assert moments[0].at_ms == 0
    assert moments[-1].at_ms == 49


async def test_a_gif_that_decodes_to_nothing_is_no_moments(
    settings: Settings, decoder: Decoder
) -> None:
    decoder.answers = [b""]

    assert await Reader(settings).read(Path("x.gif"), media_type="gif", duration_ms=1000) == []


async def test_a_decoder_that_cannot_be_started_is_reported_as_a_decoder_failure(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.subprocess import SubprocessError

    async def refuse(argv: list[str], **_: Any) -> bytes:
        raise SubprocessError("no such tool")

    monkeypatch.setattr(semantic_frames, "subprocess_capture", refuse)

    with pytest.raises(media.FFmpegError, match="no such tool"):
        await Reader(settings).read(Path("still.jpg"), media_type="image", duration_ms=0)


async def test_the_pictures_come_back_as_the_shape_the_model_reads(
    settings: Settings, decoder: Decoder
) -> None:
    decoder.answers = [one_picture()]

    moments = await Reader(settings).read(Path("still.jpg"), media_type="image", duration_ms=0)

    assert moments[0].pixels.shape == (FRAME_SIZE, FRAME_SIZE, 3)
    assert moments[0].pixels.dtype == np.uint8
