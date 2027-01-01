# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import gc
import sys
import threading
import time
import traceback
import weakref
from concurrent.futures import Executor

LET_GO_SECONDS = 5.0

_LOOK_EVERY_SECONDS = 0.05


def _pool_of(thread: threading.Thread) -> Executor | bool | None:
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
    return pool is None or bool(getattr(pool, "_shutdown", False))


def threads_holding_the_exit(let_go: float = LET_GO_SECONDS) -> list[threading.Thread]:
    deadline = time.monotonic() + let_go
    while True:
        late = time.monotonic() >= deadline
        gc.collect()
        held = [one for one in threading.enumerate() if _holds_the_exit(one)]
        if not held or late:
            return held
        time.sleep(_LOOK_EVERY_SECONDS)


def described(thread: threading.Thread) -> str:
    target = getattr(thread, "_target", None)
    runs = getattr(target, "__qualname__", repr(target))
    frame = sys._current_frames().get(thread.ident or -1)
    where = "".join(traceback.format_stack(frame, limit=6)) if frame is not None else ""
    return f"{thread.name} (runs {runs})\n{where}"
