# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path

VARIABLE = "MUSIC_CALIBRATION_FINGERPRINTS"

WHY_SKIPPED = f"no calibration fingerprints on this device (set {VARIABLE} to a folder of them)"


def folder() -> Path | None:
    named = os.getenv(VARIABLE, "").strip()
    return Path(named) if named and Path(named).is_dir() else None
