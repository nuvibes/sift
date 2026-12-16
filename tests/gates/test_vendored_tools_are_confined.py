# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every program the Windows release ships is listed here by what it reads, and each one handed a
library file is planned confined: a new tool is refused until it is listed."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.subprocess_policy import plan

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "scripts" / "vendor_manifest.json"

#: Programs that read files anybody can put in a library: always planned confined.
READS_LIBRARY_FILES = frozenset({"ffmpeg", "ffprobe", "webpinfo", "anim_dump"})

#: Programs that read the internet and are not confined yet, each with what holds it instead.
NOT_CONFINED = {
    "yt-dlp": "options allow-listed, config and plugins off, every address through the tool proxy",
    "gallery-dl": "options allow-listed, config off, every address through the tool proxy",
    "qjs": "started by yt-dlp only, for a Site's challenge script",
    "wireproxy": "a tunnel Sift starts with its own settings file; it reads no media",
}


def _shipped() -> set[str]:
    """The programs the release lays out in vendor/bin, by name without `.exe`."""
    return {found.group(1).lower() for found in _IN_BIN.finditer(MANIFEST.read_text("utf-8"))}


_IN_BIN = re.compile(r'"(?:\*/)?bin/([A-Za-z0-9_-]{1,40})\.exe"')


def test_the_manifest_is_read() -> None:
    assert {"ffmpeg", "yt-dlp"} <= _shipped()


def test_every_shipped_program_is_listed_by_what_it_reads() -> None:
    unlisted = _shipped() - READS_LIBRARY_FILES - set(NOT_CONFINED)
    assert not unlisted, f"say whether these read library or internet bytes: {sorted(unlisted)}"


@pytest.mark.parametrize("name", sorted(READS_LIBRARY_FILES))
def test_a_program_reading_library_files_is_planned_confined(name: str) -> None:
    chosen = plan([rf"C:\Sift\vendor\bin\{name}.exe", r"C:\library\file"])
    assert chosen.confined
    assert chosen.processes == 1
    assert chosen.proof
