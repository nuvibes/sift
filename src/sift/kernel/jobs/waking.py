# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Sequence

Listen = Callable[[Callable[[], None]], Callable[[], None]]


WAKES_KEPT = 4

LONGEST_IDLE_SECONDS = 120.0


class Waking:
    def __init__(self, woken_by: Sequence[Listen] = ()) -> None:
        self.reconfigure = asyncio.Event()
        self._idle: list[asyncio.Event] = []
        self._kept = 0
        self._retimed = asyncio.Event()
        self._kept_workers: dict[str, asyncio.Event] = {}
        self._woken_by = tuple(woken_by)
        self._unwake: list[Callable[[], None]] = []

    def listen(self, for_work: Listen, for_anything: Listen, for_retime: Listen) -> None:
        self._unwake = [listen(self.wake) for listen in self._woken_by]
        self._unwake.append(for_work(self.work_arrived))
        self._unwake.append(for_anything(self.wake_all))
        self._unwake.append(for_retime(self.retime))

    def stop_listening(self) -> None:
        for unwake in self._unwake:
            unwake()
        self._unwake = []

    def wake(self) -> None:
        self.reconfigure.set()

    def work_arrived(self) -> None:
        self._wake_the_kept()
        if self._idle:
            self._idle.pop(0).set()
        else:
            self._kept = min(self._kept + 1, WAKES_KEPT)

    def wake_all(self) -> None:
        self._wake_the_kept()
        for idle in self._idle:
            idle.set()
        self._idle = []
        self._kept = WAKES_KEPT

    def _wake_the_kept(self) -> None:
        for kept in self._kept_workers.values():
            kept.set()

    def retime(self) -> None:
        retimed, self._retimed = self._retimed, asyncio.Event()
        retimed.set()

    @property
    def idle_workers(self) -> int:
        return len(self._idle)

    async def idle(self, stops: Iterable[asyncio.Event], within: float) -> bool:
        if self._kept:
            self._kept -= 1
            return True
        woken, retimed = asyncio.Event(), self._retimed
        self._idle.append(woken)
        try:
            await first_of((*stops, woken, retimed), within)
        finally:
            if woken in self._idle:
                self._idle.remove(woken)
        return woken.is_set() or not retimed.is_set()

    async def idle_kept(self, kept_for: str, stops: Iterable[asyncio.Event], within: float) -> None:
        woken = self._kept_workers.get(kept_for)
        if woken is None:
            woken = self._kept_workers[kept_for] = asyncio.Event()
            return
        if not woken.is_set():
            await first_of((*stops, woken, self._retimed), within)
        woken.clear()


async def first_of(events: Iterable[asyncio.Event], within: float) -> None:
    waits = [asyncio.ensure_future(event.wait()) for event in events]
    try:
        await asyncio.wait(waits, timeout=within, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for wait in waits:
            wait.cancel()
        await asyncio.gather(*waits, return_exceptions=True)
