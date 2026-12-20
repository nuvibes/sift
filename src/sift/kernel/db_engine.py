# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the SQLite this process runs carries the write-ahead log reset fix.

Every SQLite from 3.7.0 to 3.51.2 can lose part of a committed transaction when two connections
on one log checkpoint at the same time while a third commits (https://www.sqlite.org/wal.html, "The
WAL-Reset Bug"). Fixed in 3.51.3, and in 3.50.7 and 3.44.6 on their own lines. Sift checkpoints
from one connection only, which keeps clear of it; an engine without the fix is still said at
start-up, shown to the admin, and refused by the release gate.
"""

from __future__ import annotations

import sqlite3

from sift.kernel.log import get_logger

log = get_logger(__name__)

Version = tuple[int, int, int]

#: The first release carrying the fix, and the fixed releases on older lines.
FIXED_IN: Version = (3, 51, 3)
FIXED_ON_LINE: dict[tuple[int, int], int] = {(3, 50): 7, (3, 44): 6}
#: Before this there is no write-ahead log at all.
FIRST_AFFECTED: Version = (3, 7, 0)


def carries_the_fix(version: Version) -> bool:
    """Whether `version` is clear of the write-ahead log reset bug."""
    if version >= FIXED_IN or version < FIRST_AFFECTED:
        return True
    fixed_patch = FIXED_ON_LINE.get((version[0], version[1]))
    return fixed_patch is not None and version[2] >= fixed_patch


def running_version() -> Version:
    """The SQLite this process linked."""
    major, minor, patch = sqlite3.sqlite_version_info[:3]
    return (major, minor, patch)


def why_not(version: Version) -> str:
    """What is wrong with `version`, in a sentence for a log or a gate."""
    shown = ".".join(str(part) for part in version)
    return (
        f"SQLite {shown} has the write-ahead log reset bug, which can lose part of a committed "
        "transaction. 3.51.3 or later (or 3.50.7, 3.44.6 on those lines) fixes it."
    )


def say_the_engine() -> bool:
    """Log the engine once at start-up, as an error when it lacks the fix. True when it has it."""
    version = running_version()
    if carries_the_fix(version):
        return True
    log.error("sqlite.engine_affected", version=sqlite3.sqlite_version, detail=why_not(version))
    return False
