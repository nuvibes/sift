# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

LOOP_ANSWERS_WITHIN_SECONDS = 10.0


def answered_while[**P, R](
    work: Callable[P, R], loop: asyncio.AbstractEventLoop, heard: list[bool]
) -> Callable[P, R]:
    on_loop = threading.get_ident()

    def checked(*args: P.args, **kwargs: P.kwargs) -> R:
        answered = threading.Event()
        if threading.get_ident() != on_loop:
            loop.call_soon_threadsafe(answered.set)
            answered.wait(LOOP_ANSWERS_WITHIN_SECONDS)
        heard.append(answered.is_set())
        return work(*args, **kwargs)

    return checked
