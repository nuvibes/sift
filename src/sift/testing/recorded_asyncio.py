# SPDX-License-Identifier: AGPL-3.0-or-later
"""A module's `asyncio`, recording every sleep and bounded wait it asks for: what the code chose
to wait, read from the code rather than from a clock a busy machine slows."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any


class RecordedAsyncio:
    """Put in place of a module's `asyncio` (`monkeypatch.setattr(module, "asyncio", ...)`)."""

    def __init__(self) -> None:
        #: The seconds of every `sleep`, and the bound of every `wait_for`, in order.
        self.slept: list[float] = []
        self.bounds: list[float] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)

    async def sleep[T](self, seconds: float, result: T = None) -> T:  # type: ignore[assignment]
        self.slept.append(seconds)
        return await asyncio.sleep(seconds, result)

    async def wait_for[T](self, waited: Awaitable[T], bound: float | None) -> T:
        if bound is not None:
            self.bounds.append(bound)
        return await asyncio.wait_for(waited, bound)
