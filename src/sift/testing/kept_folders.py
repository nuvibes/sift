# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path

READS_PAST_A_DENY = "this account reads a folder past a deny entry, as an elevated one may"


def listing_is_refused(folder: Path) -> bool:
    try:
        os.scandir(folder).close()
    except PermissionError:
        return True
    return False
