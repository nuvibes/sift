# SPDX-License-Identifier: AGPL-3.0-or-later
# quirk: SQLite guards its memory counter with one lock for the process, and every connection queues on it

from __future__ import annotations

import _sqlite3
import ctypes
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
from typing import Any

_CONFIG_MEMSTATUS = 9


def loaded_library() -> Any:
    name = "sqlite3.dll" if sys.platform == "win32" else getattr(_sqlite3, "__file__", None)
    return ctypes.CDLL(name)


def _in_use_with_one_open(used: Any) -> int:
    connection = sqlite3.connect(":memory:")
    try:
        return int(used())
    finally:
        connection.close()


def switch_off(library: Any) -> str:
    try:
        used, config = library.sqlite3_memory_used, library.sqlite3_config
        shutdown, initialize = library.sqlite3_shutdown, library.sqlite3_initialize
    except AttributeError:
        return "the SQLite library Python runs on can't be reached here"
    used.restype = ctypes.c_int64
    config.argtypes = [ctypes.c_int]
    if used():
        return "SQLite already holds memory, so a connection may be open"
    if not _in_use_with_one_open(used):
        return "the SQLite library found isn't the one Python runs on, or doesn't count"
    if used():
        return "SQLite kept memory after its last connection closed"
    said = (shutdown(), config(_CONFIG_MEMSTATUS, ctypes.c_int(0)), initialize())
    if any(said) or _in_use_with_one_open(used):
        return f"SQLite didn't take the setting: {said}"
    return ""


def _switched_off() -> str:
    try:
        return switch_off(loaded_library())
    except OSError as refused:
        return f"the SQLite library can't be loaded by name: {refused}"


LEFT_ALONE = _switched_off()
