# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import pytest

from sift.kernel import chromaprint, media
from sift.kernel.config import Settings

pytestmark = [pytest.mark.integration]


def _tone(settings: Settings, into: Path, *, seconds: int = 12) -> Path:
    made = into / "tone.m4a"
    subprocess.run(
        [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:a",
            "aac",
            str(made),
        ],
        check=True,
        capture_output=True,
    )
    return made


def _silent_picture(settings: Settings, into: Path) -> Path:
    made = into / "still.png"
    subprocess.run(
        [
            settings.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=64x64:d=1",
            "-frames:v",
            "1",
            str(made),
        ],
        check=True,
        capture_output=True,
    )
    return made


def test_the_launch_is_the_whole_track(tmp_path: Path) -> None:
    settings = Settings()
    argv = chromaprint.args(Path("in.mp4"), Path("out.raw"), settings=settings)
    assert "-t" not in argv
    assert "-ss" not in argv
    assert argv[-1] == "out.raw"
    assert "-vn" in argv
    assert argv[argv.index("-map") + 1] == "0:a:0"
    assert argv[argv.index("-f") + 1] == "chromaprint"
    assert argv[argv.index("-fp_format") + 1] == chromaprint.FP_FORMAT_RAW
    assert argv[argv.index("-algorithm") + 1] == str(chromaprint.ALGORITHM)


def test_the_values_are_little_endian_32_bit_integers() -> None:
    raw = struct.pack("<3I", 1, 2, 4_000_000_000)
    assert chromaprint.parse(raw) == (1, 2, 4_000_000_000)


def test_a_truncated_read_is_refused_rather_than_rounded_down() -> None:
    with pytest.raises(ValueError, match="whole number"):
        chromaprint.parse(struct.pack("<3I", 1, 2, 3) + b"\x00")


def test_how_much_audio_the_values_cover() -> None:
    assert chromaprint.covers_ms(0) == 0
    assert 7_900 <= chromaprint.covers_ms(64) <= 8_000


@pytest.mark.asyncio
async def test_a_real_file_is_read_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings()
    monkeypatch.setattr(chromaprint, "_TOOL", None)
    made = _tone(settings, tmp_path)
    fingerprint = await chromaprint.read_whole_track(made, settings=settings)

    assert not fingerprint.empty
    assert fingerprint.algorithm == chromaprint.ALGORITHM
    assert fingerprint.offset_ms == 0
    assert fingerprint.tool.startswith("ffmpeg version")
    assert len(fingerprint.blob) == len(fingerprint.values) * 4
    assert 8_000 <= fingerprint.duration_ms <= 12_000


@pytest.mark.asyncio
async def test_a_file_with_no_audio_comes_back_empty_rather_than_raising(tmp_path: Path) -> None:
    settings = Settings()
    fingerprint = await chromaprint.read_whole_track(
        _silent_picture(settings, tmp_path), settings=settings
    )
    assert fingerprint.empty
    assert fingerprint.duration_ms == 0
    assert fingerprint.blob == b""


@pytest.mark.asyncio
async def test_a_file_that_is_not_there_comes_back_empty(tmp_path: Path) -> None:
    settings = Settings()
    fingerprint = await chromaprint.read_whole_track(tmp_path / "nothing.mp4", settings=settings)
    assert fingerprint.empty


@pytest.mark.asyncio
async def test_the_version_line_is_read_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings()
    monkeypatch.setattr(chromaprint, "_TOOL", None)
    first = await chromaprint.tool_version(settings)
    assert first.startswith("ffmpeg version")
    broken = Settings(ffmpeg_path=str(tmp_path / "not-a-tool"))
    assert await chromaprint.tool_version(broken) == first


@pytest.mark.asyncio
async def test_a_tool_that_will_not_answer_its_version_is_still_a_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chromaprint, "_TOOL", None)
    broken = Settings(ffmpeg_path=str(tmp_path / "not-a-tool"))
    assert await chromaprint.tool_version(broken) == "ffmpeg"


@pytest.mark.asyncio
async def test_unreadable_bytes_come_back_empty(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    settings = Settings()
    await chromaprint.tool_version(settings)

    async def ran(argv: list[str], **kwargs: object) -> bytes:
        Path(argv[-1]).write_bytes(b"\x01\x02\x03")
        return b""

    monkeypatch.setattr(media, "run", ran)
    fingerprint = await chromaprint.read_whole_track(tmp_path / "x.mp4", settings=settings)
    assert fingerprint.empty
