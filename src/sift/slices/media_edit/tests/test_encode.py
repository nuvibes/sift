# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.media import HDR_TO_SDR
from sift.slices.media_edit import encode, tuning


def _args(settings: Settings, *, at_ms: int) -> list[str]:
    return encode.sample_args(
        Path("/in.mkv"), Path("/out.mp4"), rung=tuning.RUNGS[0], at_ms=at_ms, settings=settings
    )


def test_a_sample_from_partway_in_seeks_there(settings: Settings) -> None:
    argv = _args(settings, at_ms=90_000)
    assert "-ss" in argv
    assert argv.index("-ss") < argv.index("-i")


def test_a_sample_from_the_very_start_does_not_seek_at_all(settings: Settings) -> None:
    assert "-ss" not in _args(settings, at_ms=0)


def test_the_sound_is_copied_unless_the_container_cannot_carry_it(settings: Settings) -> None:
    copied = encode.compress_args(
        Path("/in.mkv"), Path("/out.mp4"), rung=tuning.RUNGS[0], settings=settings
    )
    assert copied[copied.index("-c:a") + 1] == "copy"

    rebuilt = encode.compress_args(
        Path("/in.mkv"),
        Path("/out.mp4"),
        rung=tuning.RUNGS[0],
        settings=settings,
        convert_audio=True,
    )
    assert rebuilt[rebuilt.index("-c:a") + 1] == tuning.FALLBACK_ACODEC


def test_a_rewrap_never_re_encodes_the_picture(settings: Settings) -> None:
    argv = encode.rewrap_args(Path("/in.mkv"), Path("/out.mp4"), settings=settings)
    assert argv[argv.index("-c:v") + 1] == "copy"
    assert "-crf" not in argv


def test_the_chain_is_nothing_at_all_when_the_picture_is_left_as_it_is() -> None:
    assert encode.video_filters(height=None, fps=None) is None


def test_a_rung_scales_on_the_free_axis_and_never_scales_a_small_source_UP() -> None:
    chain = encode.video_filters(height=720, fps=None)
    assert chain == "scale=-2:min(720\\,ih)"


def test_the_rate_is_set_where_the_rung_asks_for_one() -> None:
    assert encode.video_filters(height=None, fps=30) == "fps=30"
    assert encode.video_filters(height=None, fps=29.97) == "fps=29.97"


def test_an_HDR_SOURCE_IS_TONE_MAPPED_IN_FRONT_OF_EVERYTHING_ELSE() -> None:
    chain = encode.video_filters(height=720, fps=30, hdr=True)

    assert chain is not None
    assert chain.startswith(HDR_TO_SDR), "the tone map is not in front of the chain"
    assert chain == f"{HDR_TO_SDR},scale=-2:min(720\\,ih),fps=30"
    assert HDR_TO_SDR not in (encode.video_filters(height=720, fps=30) or "")
