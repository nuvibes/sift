# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import sys

# quirk: The thread pool numpy's libraries start on load can deadlock a later process launch
NUMERIC_THREAD_LIMITS = (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)


def _hold_numeric_libraries_to_one_thread() -> dict[str, str]:
    replaced: dict[str, str] = {}
    for name in NUMERIC_THREAD_LIMITS:
        was = os.environ.get(name)
        if was is not None and was != "1":
            replaced[name] = was
        os.environ[name] = "1"
    return replaced


NUMERIC_THREADS_REPLACED = _hold_numeric_libraries_to_one_thread()


# quirk: Python's sqlite3 gives up the interpreter once per row, so a long read queues thousands of times
GIL_SWITCH_SECONDS = 0.0005

sys.setswitchinterval(GIL_SWITCH_SECONDS)
