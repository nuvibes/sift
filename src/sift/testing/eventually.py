# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long a test waits for something that will happen."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, overload

#: Only ends a hang: what a test waits for takes milliseconds on a quiet machine, and a machine
#: running the whole suite beside it may be many times slower.
EVENTUALLY_SECONDS = 30.0

#: How long a stand-in blocks for a test to let it go: longer than any wait above, so what the
#: test waits for never comes true because the block ran out.
HELD_SECONDS = 4 * EVENTUALLY_SECONDS

#: Between two looks: often enough that waiting costs a test nothing to speak of.
_LOOK_SECONDS = 0.01


@overload
async def until[T](look: Callable[[], Awaitable[T | None]], what: str = ...) -> T: ...
@overload
async def until[T](look: Callable[[], T | None], what: str = ...) -> T: ...
async def until(look: Callable[[], Any], what: str = "what the test waits for") -> Any:
    """The first true answer of `look`, plain or awaited; fails, naming `what`, when it never
    comes."""
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while True:
        # Read before the look, so the last look is a whole one after the time is up.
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
    """`until` for a test with no loop of its own, such as one asking a running app."""
    give_up = time.monotonic() + within
    while True:
        late = time.monotonic() >= give_up
        answer = look()
        if answer:
            return answer
        assert not late, f"never happened: {what}"
        time.sleep(_LOOK_SECONDS)
