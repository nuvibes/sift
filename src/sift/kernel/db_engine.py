# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3

from sift.kernel.log import get_logger

log = get_logger(__name__)

Version = tuple[int, int, int]

FIXED_IN: Version = (3, 51, 3)
FIXED_ON_LINE: dict[tuple[int, int], int] = {(3, 50): 7, (3, 44): 6}
FIRST_AFFECTED: Version = (3, 7, 0)


def carries_the_fix(version: Version) -> bool:
    if version >= FIXED_IN or version < FIRST_AFFECTED:
        return True
    fixed_patch = FIXED_ON_LINE.get((version[0], version[1]))
    return fixed_patch is not None and version[2] >= fixed_patch


def running_version() -> Version:
    major, minor, patch = sqlite3.sqlite_version_info[:3]
    return (major, minor, patch)


def why_not(version: Version) -> str:
    shown = ".".join(str(part) for part in version)
    return (
        f"SQLite {shown} has the write-ahead log reset bug, which can lose part of a committed "
        "transaction. 3.51.3 or later (or 3.50.7, 3.44.6 on those lines) fixes it."
    )


def say_the_engine() -> bool:
    version = running_version()
    if carries_the_fix(version):
        return True
    log.error("sqlite.engine_affected", version=sqlite3.sqlite_version, detail=why_not(version))
    return False
