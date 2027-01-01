# SPDX-License-Identifier: AGPL-3.0-or-later
"""For a test that does one thing after another, each database call made where it is asked.

The application hands every call to its connection's thread and waits for the answer to come back,
so that a long read holds nobody up. In a test with nobody to hold up, thousands of calls spend
most of its time changing threads. A file of such tests says so with
`pytest.mark.usefixtures("calls_made_directly")`; what it asks and what it is answered are the same.

Not for a test about two things at a time: a call holds the event loop until it is done. Between
two calls every other task gets its turn, as it does in the application.
"""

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
        # Its thread has nothing to do: a connection answers only on the thread that opened it.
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
