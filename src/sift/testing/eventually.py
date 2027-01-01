# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, overload

EVENTUALLY_SECONDS = 30.0

HELD_SECONDS = 4 * EVENTUALLY_SECONDS

_LOOK_SECONDS = 0.01


@overload
async def until[T](look: Callable[[], Awaitable[T | None]], what: str = ...) -> T: ...
@overload
async def until[T](look: Callable[[], T | None], what: str = ...) -> T: ...
async def until(look: Callable[[], Any], what: str = "what the test waits for") -> Any:
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while True:
        late = time.monotonic() >= give_up
        found = look()
        answer = await found if isinstance(found, Awaitable) else found
        if answer:
            return answer
        assert not late, f"never happened: {what}"
        await asyncio.sleep(_LOOK_SECONDS)


def until_here[T](
    look: Callable[[], T | None],
    what: str = "what the test waits for",
    *,
    within: float = EVENTUALLY_SECONDS,
) -> T:
    give_up = time.monotonic() + within
    while True:
        late = time.monotonic() >= give_up
        answer = look()
        if answer:
            return answer
        assert not late, f"never happened: {what}"
        time.sleep(_LOOK_SECONDS)
