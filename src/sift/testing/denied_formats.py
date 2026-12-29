# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real files in the formats Sift keeps its tools from, made from a test pattern."""

from __future__ import annotations

import subprocess
from pathlib import Path

from sift.kernel.config import vendored_tool

#: Each by its decoder: the file's name, and the format's.
SAMPLES = {
    "cfhd": ("format CineForm.mov", "CineForm"),
    "dirac": ("format Dirac.mkv", "Dirac"),
    "v210": ("format v210.mov", "v210"),
}
_ENCODERS = {
    "cfhd": ("cfhd", "-pix_fmt", "yuv422p10le"),
    "dirac": ("vc2", "-pix_fmt", "yuv422p10le", "-strict", "-1"),
    "v210": ("v210",),
}


def make_sample(decoder: str, folder: Path) -> Path:
    """Four frames of a test pattern that only `decoder` reads, in `folder`."""
    path = folder / SAMPLES[decoder][0]
    source = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=4:duration=1"]
    argv = [vendored_tool("ffmpeg"), "-v", "error", "-y", *source]
    subprocess.run(
        [*argv, "-c:v", *_ENCODERS[decoder], path.as_posix()],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return path
