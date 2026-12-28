# SPDX-License-Identifier: AGPL-3.0-or-later
"""No tool of Sift's opens a decoder with a known fault, and the refusal says the format, never
that the file is broken."""

from __future__ import annotations

import subprocess as std
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media, media_share
from sift.kernel import subprocess as tools
from sift.kernel import subprocess_confine as confine
from sift.kernel import subprocess_policy as policy
from sift.kernel.config import Settings, vendored_tool
from sift.kernel.ingress import IngressRejected, Origin, Reason, verify_decodable, verify_ingress
from sift.kernel.jobs.failure_words import VERDICT_WORDS, in_plain_words
from sift.kernel.jobs.retrying import cannot_change
from sift.kernel.media import FFmpegError
from sift.kernel.media_refusals import verdict_code
from sift.kernel.ml.pictures import damaged
from sift.testing.tools import stand_in_tool

pytestmark = pytest.mark.anyio

FFMPEG = vendored_tool("ffmpeg")
FFPROBE = vendored_tool("ffprobe")

#: Each denied format by its decoder: the encoder that makes one, its container, and its name.
SAMPLES = {
    "cfhd": (("cfhd", "-pix_fmt", "yuv422p10le"), "mov", "CineForm"),
    "dirac": (("vc2", "-pix_fmt", "yuv422p10le", "-strict", "-1"), "mkv", "Dirac"),
    "v210": (("v210",), "mov", "v210"),
}
WORDS = VERDICT_WORDS["format_not_processed"]


def _make(target: Path, *encoder: str) -> Path:
    """Four frames of a test pattern."""
    source = "testsrc=size=160x120:rate=4:duration=1"
    argv = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", source, "-c:v", *encoder]
    std.run([*argv, target.as_posix()], check=True, capture_output=True, timeout=60)
    return target


@pytest.fixture(params=sorted(SAMPLES))
def denied(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[Path, str]:
    """A real file in a denied format, which decodes with nothing in the way, and its name."""
    encoder, container, name = SAMPLES[request.param]
    path = _make(tmp_path / f"clip.{container}", *encoder)
    bare = [FFMPEG, "-v", "verbose", "-i", str(path), "-f", "null", "-"]
    said = std.run(bare, check=True, capture_output=True, timeout=60).stderr
    assert b"4 frames decoded" in said
    return path, name


# --- the arguments ---------------------------------------------------------------------------------


def test_the_list_is_every_decoder_the_tool_names_but_the_denied() -> None:
    listed = "Decoders:\n V..... = Video\n ------\n" + "".join(
        f" VFS..D {name:<20} words\n" for name in ("h264", "cfhd", "dirac", "v210", "v210x")
    )
    assert policy.allowed(listed) == "h264"
    found = confine.decoders_of(FFMPEG).split(",")
    assert len(found) > 100 and {"h264", "aac", "subrip", "webp"} <= set(found)
    assert policy.DENIED.keys().isdisjoint(found)
    assert policy.DENIED.keys().isdisjoint(policy.USUAL.split(","))


def test_a_command_too_long_for_the_whole_list_gets_the_usual_ones_on_every_input() -> None:
    whole = "x" * 4000
    short = policy.whitelisted(["ffmpeg", "-i", "a", "o"], whole)
    assert short[short.index(policy.DECODERS) + 1] == whole
    many = policy.whitelisted(["ffmpeg", *(["-i", "a"] * 40), "o"], whole)
    lists = [many[at + 1] for at, one in enumerate(many) if one == policy.DECODERS]
    assert lists == [policy.USUAL] * 40
    assert sum(len(one) + 3 for one in many) < 32_767


@pytest.mark.parametrize("before", [True, False], ids=["before the input", "after it"])
@pytest.mark.parametrize("tool", ["ffmpeg", "ffprobe"])
@pytest.mark.parametrize(
    ("option", "value"),
    [
        (policy.DECODERS, "h264,cfhd"),
        (policy.DECODERS, "h264, CFHD"),
        (policy.DECODERS, "ALL"),
        (policy.DECODERS, ""),
        (f"{policy.DECODERS}:v", "h264"),
        ("-/codec_whitelist", "list.txt"),
        ("--codec_whitelist", "h264"),
        (policy.READERS, f"{policy.CONTAINERS},hls"),
        (policy.WHITELIST, "file,pipe,http"),
    ],
)
async def test_a_command_with_a_looser_list_of_its_own_is_never_started(
    tool: str, option: str, value: str, before: bool
) -> None:
    """The tools take the last list they are given, so one after Sift's would undo it."""
    own, read = [option, value], ["-i", "a"]
    argv = [tool, *own, *read, "o"] if before else [tool, *read, *own, "o"]
    with pytest.raises(policy.LooserGuard, match="more than Sift allows"):
        policy.whitelisted(argv)
    with pytest.raises(policy.LooserGuard):
        await tools.run(argv, time_limit=5)
    with pytest.raises(policy.LooserGuard):
        await tools.capture(argv, time_limit=5)


def test_a_list_no_looser_than_sifts_stands() -> None:
    for option, value in (
        (policy.DECODERS, "h264"),
        (policy.READERS, policy.STREAM_CONTAINERS),
        (policy.WHITELIST, policy.PROTOCOLS),
    ):
        argv = policy.whitelisted(["ffmpeg", option, value, "-i", "a", "o"])
        assert argv.count(option) == 1 and argv[argv.index(option) + 1] == value


def test_a_tool_that_will_not_say_its_decoders_gets_the_usual_ones(tmp_path: Path) -> None:
    mute = stand_in_tool(tmp_path, "ffmpeg", "print('no answer')")
    assert confine.decoders_of(mute) == "" == confine.decoders_of(mute)
    assert confine.decoders_of(str(tmp_path / "nowhere" / "ffmpeg.exe")) == ""


# --- the tools, on real files ----------------------------------------------------------------------


async def test_the_decoder_is_never_opened(denied: tuple[Path, str]) -> None:
    """Nor as the file is looked over before any decoding: only a decoder says its pixels."""
    path, name = denied
    looked = [FFMPEG, "-hide_banner", "-i", str(path)]
    bare = std.run(looked, check=False, capture_output=True, timeout=60).stderr
    assert b", yuv422p10le" in bare
    assert b", yuv422p10le" not in (await tools.run(looked, time_limit=60)).stderr
    probe = [FFPROBE, "-v", "error", "-show_streams", str(path)]
    probed = await tools.run(probe, time_limit=60)
    assert probed.returncode != 0
    decoded = await tools.run(
        [FFMPEG, "-v", "verbose", "-i", str(path), "-f", "null", "-"], time_limit=60
    )
    assert decoded.returncode != 0 and b"frames decoded" not in decoded.stderr
    for said in (probed.stderr.decode(), decoded.stderr.decode()):
        assert policy.refused_format(said) == name
        assert len(said) < 4000, "the list is left out of what is kept"


@pytest.mark.parametrize("name", ["clip.asf", "list.m3u8", "clip.mpd", "list.ffconcat", "a.spc"])
async def test_a_reader_sift_has_no_use_for_is_never_given_the_file(
    name: str, tmp_path: Path
) -> None:
    """Each of these the bare tool opens, the last four without a word from the protocol guard."""
    _make(tmp_path / "inner.mkv", "libx264")
    path = tmp_path / name
    if name == "a.spc":
        path.write_bytes(b"SNES-SPC700 Sound File Data v0.30\x1a\x1a\x1a\x1e" + bytes(66_000))
    elif name == "list.ffconcat":
        path.write_text("ffconcat version 1.0\nfile inner.mkv\n")
    else:
        _make(path, *(("wmv2",) if name == "clip.asf" else ("libx264",)))
    guard = [policy.WHITELIST, policy.PROTOCOLS]
    bare = [FFPROBE, "-v", "error", *guard, "-show_entries", "format=format_name", str(path)]
    std.run([*bare[:-1], name], check=True, capture_output=True, timeout=60, cwd=tmp_path)
    probed = await tools.run([FFPROBE, "-v", "error", str(path)], time_limit=60)
    decoded = await tools.run([FFMPEG, "-i", str(path), "-f", "null", "-"], time_limit=60)
    for ended in (probed, decoded):
        said = ended.stderr.decode()
        assert ended.returncode != 0 and "Format not on whitelist" in said
        assert media.refuses_the_bytes(said) and in_plain_words(said) == WORDS


async def test_a_jpeg_xl_picture_is_never_decoded(tmp_path: Path) -> None:
    """Its reader is not on the list; asked for by name through one that is, its decoder is not."""
    picture = _make(tmp_path / "a.jxl", "libjxl", "-frames:v", "1")
    out = ["-f", "null", "-"]
    std.run([FFMPEG, "-f", "image2", "-i", str(picture), *out], check=True, timeout=60)
    found = await tools.run([FFMPEG, "-i", str(picture), *out], time_limit=60)
    named = await tools.run([FFMPEG, "-f", "image2", "-i", str(picture), *out], time_limit=60)
    assert found.returncode != 0 and named.returncode != 0
    assert policy.refused_format(found.stderr.decode()) == "jpegxl_pipe"
    assert policy.refused_format(named.stderr.decode()) == "JPEG XL"


async def test_the_teletext_decoder_is_not_opened_even_by_name(tmp_path: Path) -> None:
    words = tmp_path / "a.srt"
    words.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
    held = tmp_path / "a.mkv"
    std.run([FFMPEG, "-v", "error", "-i", str(words), str(held)], check=True, timeout=60)
    argv = [FFMPEG, "-c:s", "libzvbi_teletextdec", "-i", str(held), "-c:s", "srt", "-f", "null"]
    asked = await tools.run([*argv, "-"], time_limit=60)
    assert asked.returncode != 0
    assert policy.refused_format(asked.stderr.decode()) == "Teletext"


async def test_the_gate_refuses_the_format_by_name(
    denied: tuple[Path, str], settings: Settings
) -> None:
    path, name = denied
    result = verify_ingress(path, origin=Origin.SCAN, settings=settings)
    with pytest.raises(IngressRejected) as refused:
        await verify_decodable(result, settings=settings)
    assert refused.value.reason is Reason.FORMAT_NOT_PROCESSED
    assert refused.value.detected == name


async def test_a_read_of_moments_raises_the_format_and_is_never_tried_again(
    denied: tuple[Path, str], settings: Settings, tmp_path: Path
) -> None:
    path, name = denied
    moments = [media.Moment(seek=("-ss", at)) for at in ("0", "0.5")]
    how: dict[str, Any] = {"settings": settings, "time_limit": 60}
    pixels: dict[str, Any] = {"filters": "scale=32:32", "pixel_format": "gray", "frame_bytes": 1024}
    files: dict[str, Any] = {"into": tmp_path, "suffix": ".bmp", "filters": "null", "output": []}
    stills: dict[str, Any] = {
        "into": tmp_path,
        "still_filters": "null",
        "still_output": [],
        "level_filters": "scale=32:32",
        "level_bytes": 1024,
    }
    reads: list[Callable[[int], Any]] = [
        lambda count: media.raw_moments(path, moments[:count], **pixels, **how),
        lambda count: media.moments_to_files(path, moments[:count], **files, **how),
        lambda count: media.moments_to_stills(path, moments[:count], **stills, **how),
    ]
    for read in reads:
        for count in (1, 2):
            with pytest.raises(FFmpegError) as refused:
                await read(count)
            said = str(refused.value)
            assert policy.refused_format(said) == name
            assert cannot_change(refused.value) and not media.is_broken_data(said)
            assert in_plain_words(said) == WORDS
            assert damaged(said) == WORDS


async def test_a_long_command_still_reads_a_format_outside_the_usual_ones(
    settings: Settings, tmp_path: Path
) -> None:
    """Forty inputs carry the short list; the refusal names the decoder, which is then added."""
    clip = _make(tmp_path / "clip.mkv", "ffv1")
    moments = [media.Moment(seek=("-ss", f"{at / 60:.2f}")) for at in range(40)]
    argv = media.raw_stream_args(
        clip, moments, filters="scale=32:32", pixel_format="gray", settings=settings
    )
    assert "ffv1" not in policy.USUAL
    raw = await tools.capture(argv, time_limit=60)
    assert len(raw) == 40 * 1024


async def test_only_a_decoder_that_is_not_denied_is_added() -> None:
    def said(name: str) -> str:
        return f"[{name} @ 01] Codec ({name}) not on whitelist"

    mend = media_share.mend_decoders
    assert await mend(["ffmpeg", "-i", "a", "o"], said("ffv1")) == [
        "ffmpeg", policy.DECODERS, f"{policy.USUAL},ffv1", "-i", "a", "o",
    ]  # fmt: skip
    assert await mend(["ffprobe", "a"], said("ffv1")) == [
        "ffprobe", policy.DECODERS, f"{policy.USUAL},ffv1", "a",
    ]  # fmt: skip
    assert await mend(["ffmpeg", "-i", "a", "o"], said("ffv1") + said("cfhd")) is None
    assert await mend(["ffmpeg", policy.DECODERS, "h264", "-i", "a", "o"], said("ffv1")) is None
    assert await mend(["ffmpeg", "-i", "a", "o"], "Invalid argument") is None


def test_a_file_given_up_on_carries_the_formats_code_or_its_callers() -> None:
    said = "[cfhd @ 01] Codec (cfhd) not on whitelist"
    assert verdict_code(said, "no_frame") == "format_not_processed"
    assert verdict_code("Invalid NAL unit size", "no_frame") == "no_frame"
