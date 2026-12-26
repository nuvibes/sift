# SPDX-License-Identifier: AGPL-3.0-or-later
"""A test process runs SQLite without its memory counter.

One lock guards the counter for the whole process, so connections that read Sift's schema together
queue on it. Without it, SQLite's memory figures and its soft heap limit say and do nothing in a
test process.
"""

from __future__ import annotations

import _sqlite3
import ctypes
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import sys
import warnings
from typing import Any

_CONFIG_MEMSTATUS = 9


def loaded_library() -> Any:
    """The SQLite library Python's own module runs on: by name on Windows, where it is already
    loaded; elsewhere through the module's own file, or the interpreter where it is built in."""
    name = "sqlite3.dll" if sys.platform == "win32" else getattr(_sqlite3, "__file__", None)
    return ctypes.CDLL(name)


def _in_use_with_one_open(used: Any) -> int:
    connection = sqlite3.connect(":memory:")
    try:
        return int(used())
    finally:
        connection.close()


def switch_off(library: Any) -> str:
    """Stop the memory counter for this process; "" once it is off, else why it was left alone."""
    try:
        used, config = library.sqlite3_memory_used, library.sqlite3_config
        shutdown, initialize = library.sqlite3_shutdown, library.sqlite3_initialize
    except AttributeError:
        return "the SQLite library Python runs on cannot be reached here"
    used.restype = ctypes.c_int64
    # The option's value is a variadic argument, which some processors pass differently.
    config.argtypes = [ctypes.c_int]
    # A shutdown under an open connection is undefined, and an open connection always holds memory.
    if used():
        return "SQLite already holds memory, so a connection may be open"
    if not _in_use_with_one_open(used):
        return "the SQLite library found is not the one Python runs on, or does not count"
    if used():
        return "SQLite kept memory after its last connection closed"
    said = (shutdown(), config(_CONFIG_MEMSTATUS, ctypes.c_int(0)), initialize())
    if any(said) or _in_use_with_one_open(used):
        return f"SQLite did not take the setting: {said}"
    return ""


def _switched_off() -> str:
    try:
        return switch_off(loaded_library())
    except OSError as refused:
        return f"the SQLite library cannot be loaded by name: {refused}"


#: Why this process still counts, or "" where it does not: decided before a test opens a connection.
LEFT_ALONE = _switched_off()
if LEFT_ALONE:
    warnings.warn(f"SQLite's memory counter stays on: {LEFT_ALONE}", stacklevel=1)
