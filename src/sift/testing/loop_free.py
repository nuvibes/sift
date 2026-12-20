# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether the event loop still answers while a piece of work runs: "done off the loop" asked of
the loop itself, not of a clock that a busy machine slows as well."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

#: Only ends a hang: a free loop answers in microseconds.
LOOP_ANSWERS_WITHIN_SECONDS = 10.0


def answered_while[**P, R](
    work: Callable[P, R], loop: asyncio.AbstractEventLoop, heard: list[bool]
) -> Callable[P, R]:
    """`work`, recording in `heard` whether `loop` ran a callback while it ran. Made on the loop."""
    on_loop = threading.get_ident()

    def checked(*args: P.args, **kwargs: P.kwargs) -> R:
        answered = threading.Event()
        if threading.get_ident() != on_loop:
            loop.call_soon_threadsafe(answered.set)
            answered.wait(LOOP_ANSWERS_WITHIN_SECONDS)
        heard.append(answered.is_set())
        return work(*args, **kwargs)

    return checked
