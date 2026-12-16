# SPDX-License-Identifier: AGPL-3.0-or-later
"""The threads a test run leaves behind that its exit would wait on for ever: a connection's, a
tool's pipe reader, a build no owner closed. The run names them and fails (`fixtures`)."""

from __future__ import annotations

import gc
import sys
import threading
import time
import traceback
import weakref
from concurrent.futures import Executor

#: How long the end of a run gives threads still finishing before it names them.
LET_GO_SECONDS = 5.0

#: How often the threads are looked at again meanwhile.
_LOOK_EVERY_SECONDS = 0.05


def _pool_of(thread: threading.Thread) -> Executor | bool | None:
    """The pool a pool's worker belongs to (None once it is gone), or False for any other thread."""
    for argument in getattr(thread, "_args", ()):
        if isinstance(argument, weakref.ReferenceType):
            pool = argument()
            if pool is None or isinstance(pool, Executor):
                return pool
    return False


def _holds_the_exit(thread: threading.Thread) -> bool:
    if thread is threading.main_thread() or thread.daemon or not thread.is_alive():
        return False
    pool = _pool_of(thread)
    if pool is False:
        return True
    # A worker of a pool still open waits idle, and the exit lets the pool go; a worker whose pool
    # was let go and still runs is held by its work.
    return pool is None or bool(getattr(pool, "_shutdown", False))


def threads_holding_the_exit(let_go: float = LET_GO_SECONDS) -> list[threading.Thread]:
    """The threads that would hold the exit, once those finishing have had `let_go` seconds. An
    unreachable connection is collected first: collecting it ends its thread."""
    deadline = time.monotonic() + let_go
    while True:
        # Read before the look, so the last look is always a whole one after the deadline.
        late = time.monotonic() >= deadline
        gc.collect()
        held = [one for one in threading.enumerate() if _holds_the_exit(one)]
        if not held or late:
            return held
        time.sleep(_LOOK_EVERY_SECONDS)


def described(thread: threading.Thread) -> str:
    """The thread's name, what it runs and where it stands now."""
    target = getattr(thread, "_target", None)
    runs = getattr(target, "__qualname__", repr(target))
    frame = sys._current_frames().get(thread.ident or -1)
    where = "".join(traceback.format_stack(frame, limit=6)) if frame is not None else ""
    return f"{thread.name} (runs {runs})\n{where}"
