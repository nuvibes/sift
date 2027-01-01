# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from sift.kernel.config import Settings
from sift.slices.media_jobs import ffmpeg

pytestmark = [pytest.mark.integration]

FIXTURES = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"

LATITUDE = (51, 30, 0)
LONGITUDE = (0, 7, 0)

CAMERA_SERIAL = b"SERIAL-DO-NOT-LEAK-12345"


def _rational(numerator: int, denominator: int = 1) -> bytes:
    return struct.pack(">II", numerator, denominator)


def _exif_with_gps() -> bytes:
    gps_entries = [
        (0x0001, 2, 2, b"N\x00"),
        (0x0002, 5, 3, None),
        (0x0003, 2, 2, b"E\x00"),
        (0x0004, 5, 3, None),
    ]

    lat = b"".join(_rational(value) for value in LATITUDE)
    lon = b"".join(_rational(value) for value in LONGITUDE)

    ifd_size = 2 + len(gps_entries) * 12 + 4
    values_at = 8 + ifd_size
    lat_at, lon_at = values_at, values_at + len(lat)

    ifd = struct.pack(">H", len(gps_entries))
    for tag, kind, count, inline in gps_entries:
        if inline is not None:
            payload = inline + b"\x00" * (4 - len(inline))
        else:
            payload = struct.pack(">I", lat_at if tag == 0x0002 else lon_at)
        ifd += struct.pack(">HHI", tag, kind, count) + payload
    ifd += struct.pack(">I", 0)

    gps_block_at = 8 + (2 + 2 * 12 + 4)
    root = struct.pack(">H", 2)
    root += struct.pack(">HHI", 0x8825, 4, 1) + struct.pack(">I", gps_block_at)
    serial_at = gps_block_at + ifd_size + len(lat) + len(lon)
    root += struct.pack(">HHI", 0xA431, 2, len(CAMERA_SERIAL) + 1)
    root += struct.pack(">I", serial_at)
    root += struct.pack(">I", 0)

    tiff = b"MM\x00\x2a" + struct.pack(">I", 8) + root + ifd + lat + lon + CAMERA_SERIAL + b"\x00"
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def _tagged_jpeg(destination: Path) -> Path:
    original = (FIXTURES / "accepted.jpg").read_bytes()
    assert original[:2] == b"\xff\xd8", "the fixture is not a JPEG any more"

    app0_length = struct.unpack(">H", original[4:6])[0]
    rest = original[4 + app0_length :]
    destination.write_bytes(b"\xff\xd8" + _exif_with_gps() + rest)
    return destination


def test_the_fixture_really_carries_what_we_are_looking_for(tmp_path: Path) -> None:
    tagged = _tagged_jpeg(tmp_path / "tagged.jpg")
    raw = tagged.read_bytes()

    assert b"Exif" in raw
    assert CAMERA_SERIAL in raw

    probed = subprocess.run(
        [
            Settings(data_dir=tmp_path / "d", cache_dir=tmp_path / "c").ffprobe_path,
            "-hide_banner",
            "-show_entries",
            "format_tags",
            str(tagged),
        ],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert probed.returncode == 0, probed.stderr


@pytest.mark.regression
async def test_a_generated_thumbnail_carries_no_location_or_serial(
    tmp_path: Path, settings: object
) -> None:
    if shutil.which("ffmpeg") is None:  # pragma: no cover
        pytest.skip("ffmpeg is not installed")

    tagged = _tagged_jpeg(tmp_path / "tagged.jpg")
    thumb = tmp_path / "thumb.jpg"

    await ffmpeg.run(
        ffmpeg.thumbnail_args(tagged, thumb, timestamp_ms=0, settings=settings)  # type: ignore[arg-type]
    )

    assert thumb.exists(), "the thumbnail was not produced"
    produced = thumb.read_bytes()

    assert CAMERA_SERIAL not in produced, "the camera serial survived into the thumbnail"
    assert b"Exif" not in produced, "an EXIF block survived into the thumbnail"
    assert b"GPS" not in produced, "GPS metadata survived into the thumbnail"
