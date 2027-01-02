# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import subprocess
import sys

import pytest

pytestmark = [pytest.mark.gate, pytest.mark.unit]

NEVER_AT_START = {
    "PIL",
    "bs4",
    "chardet",
    "onnxruntime",
    "pillow_heif",
    "sentencepiece",
    "sqlite_vec",
}

_IMPORTED = "import sys, sift.main; print(*{name.partition('.')[0] for name in sys.modules})"


def test_no_runtime_of_later_work_is_imported_at_the_start() -> None:
    done = subprocess.run(
        [sys.executable, "-c", _IMPORTED],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=120,
    )
    imported = set(done.stdout.split())
    assert "sift" in imported
    early = sorted(imported & NEVER_AT_START)
    assert early == [], f"{', '.join(early)} imported before the backend listens"
