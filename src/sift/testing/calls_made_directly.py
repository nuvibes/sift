# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import aiosqlite.core
import pytest


async def _made(
    self: aiosqlite.core.Connection, call: Callable[..., Any], *args: Any, **more: Any
) -> Any:
    await asyncio.sleep(0)
    if not self._running or not self._connection:
        raise ValueError("Connection closed")
    return call(*args, **more)


async def _opened(self: aiosqlite.core.Connection) -> aiosqlite.core.Connection:
    if self._connection is None:
        self._tx.put_nowait((None, lambda: aiosqlite.core._STOP_RUNNING_SENTINEL))
        self._connection = self._connector()
    return self


def _stopped(self: aiosqlite.core.Connection) -> None:
    self._running = False
    if self._connection is not None:
        self._connection.close()
        self._connection = None


@pytest.fixture
def calls_made_directly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aiosqlite.core.Connection, "_execute", _made)
    monkeypatch.setattr(aiosqlite.core.Connection, "_connect", _opened)
    monkeypatch.setattr(aiosqlite.core.Connection, "stop", _stopped)
