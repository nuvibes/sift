# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a deny entry on a folder holds this account: an elevated one may read past it."""

from __future__ import annotations

import os
from pathlib import Path

#: Why a test of a refusal is skipped where the system refuses nothing.
READS_PAST_A_DENY = "this account reads a folder past a deny entry, as an elevated one may"


def listing_is_refused(folder: Path) -> bool:
    """Whether the system refuses this process the folder's listing."""
    try:
        os.scandir(folder).close()
    except PermissionError:
        return True
    return False
