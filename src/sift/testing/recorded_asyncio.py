# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any


class RecordedAsyncio:
    def __init__(self) -> None:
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
