# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from sift.kernel.jobs.families import Family, ModelsOf
from sift.kernel.jobs.quiet_hours import AT_QUIET
from sift.kernel.jobs.schedules import is_a_when
from sift.kernel.log import get_logger
from sift.kernel.when import stamp

log = get_logger(__name__)


class JobSwitchedOff(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Switch:
    key: str
    refusal: str
    on: Callable[[], Awaitable[bool]]

    @property
    def is_a_when(self) -> bool:
        return is_a_when(self.key)


@dataclass(frozen=True, slots=True)
class Readiness:
    ready: bool
    problem: str | None = None
    part: bool = False
    lacks: ModelsOf | None = None


Ask = Callable[[], Awaitable[Readiness]]

Opens = Callable[[], Awaitable[str | None]]


@dataclass(frozen=True, slots=True)
class QuietHold:
    open: bool = True
    types: frozenset[str] = frozenset()
    opens_at: int | None = None

    def until(self, job_type: str, timing: str | None) -> int | None:
        held = timing == AT_QUIET or (timing is None and job_type in self.types)
        return self.opens_at if held and not self.open else None

    @property
    def hour(self) -> str | None:
        return None if self.opens_at is None else stamp(self.opens_at, "%H:%M")


NOTHING_HELD = QuietHold()

AskQuiet = Callable[[], Awaitable[QuietHold]]

AskRoom = Callable[[], Awaitable[bool]]


@dataclass(slots=True)
class OneReading:
    values: dict[str, str] | None = None


_READING: ContextVar[OneReading | None] = ContextVar("switchboard_reading", default=None)


def one_reading_now() -> OneReading | None:
    return _READING.get()


@asynccontextmanager
async def one_reading() -> AsyncIterator[None]:
    if _READING.get() is not None:
        yield
        return
    token = _READING.set(OneReading())
    try:
        yield
    finally:
        _READING.reset(token)


class Switchboard:
    def __init__(self) -> None:
        self._switches: dict[str, Switch] = {}
        self._shown: dict[str, Callable[[], Awaitable[bool]]] = {}
        self._asks: dict[Family, Ask] = {}
        self._windows: dict[Family, Opens] = {}
        self._quiet: AskQuiet | None = None
        self._room: AskRoom | None = None
        self._asking: asyncio.Future[dict[Family, Readiness]] | None = None

    def declare(self, switch: Switch, *job_types: str) -> None:
        for job_type in job_types:
            self._switches[job_type] = switch

    def declare_shown(self, on: Callable[[], Awaitable[bool]], *job_types: str) -> None:
        for job_type in job_types:
            self._shown[job_type] = on

    async def shown_off(self, job_type: str) -> bool:
        if await self.switched_off(job_type):
            return True
        ask = self._shown.get(job_type)
        if ask is None:
            return False
        try:
            async with one_reading():
                return not await ask()
        except Exception as exc:
            log.warning("switchboard.unreadable", job_type=job_type, error=str(exc))
            return False

    async def switched_off(self, job_type: str) -> bool:
        switch = self._switches.get(job_type)
        if switch is None or switch.is_a_when:
            return False
        return await self.refusal(job_type) is not None

    def switch_of(self, job_type: str) -> Switch | None:
        return self._switches.get(job_type)

    def switches(self) -> dict[str, Switch]:
        return dict(self._switches)

    async def refusal(self, job_type: str, *, pressed: bool = False) -> str | None:
        switch = self._switches.get(job_type)
        if switch is None or pressed:
            return None
        try:
            async with one_reading():
                on = await switch.on()
        except Exception as exc:
            log.warning("switchboard.unreadable", job_type=job_type, key=switch.key, error=str(exc))
            return None
        return None if on else switch.refusal

    def declare_ready(self, family: Family, ask: Ask) -> None:
        self._asks[family] = ask

    async def readiness(self) -> dict[Family, Readiness]:
        if self._asking is None or self._asking.get_loop() is not asyncio.get_running_loop():
            self._asking = asyncio.ensure_future(self._ask_every_family())
            self._asking.add_done_callback(self._asked)
        return dict(await asyncio.shield(self._asking))

    def _asked(self, done: asyncio.Future[dict[Family, Readiness]]) -> None:
        if self._asking is done:
            self._asking = None

    async def _ask_every_family(self) -> dict[Family, Readiness]:
        answers: dict[Family, Readiness] = {}
        async with one_reading():
            for family, ask in self._asks.items():
                try:
                    answers[family] = await ask()
                except Exception as exc:
                    log.warning("switchboard.readiness_failed", family=family.value, error=str(exc))
        return answers

    def declare_window(self, family: Family, opens: Opens) -> None:
        self._windows[family] = opens

    def declare_quiet_hours(self, ask: AskQuiet) -> None:
        self._quiet = ask

    async def quiet_hold(self) -> QuietHold:
        if self._quiet is None:
            return NOTHING_HELD
        try:
            async with one_reading():
                return await self._quiet()
        except Exception as exc:
            log.warning("switchboard.quiet_unreadable", error=str(exc))
            return NOTHING_HELD

    def declare_room(self, ask: AskRoom) -> None:
        self._room = ask

    async def room(self) -> bool:
        if self._room is None:
            return True
        try:
            return await self._room()
        except Exception as exc:
            log.warning("switchboard.room_unreadable", error=str(exc))
            return True

    async def unpressed_hold(self) -> QuietHold:
        quiet = await self.quiet_hold()
        if await self.room():
            return quiet
        from sift.kernel.jobs.worker_pool import registered_families

        return QuietHold(open=False, types=quiet.types | frozenset(registered_families()))

    async def window_opens(self, family: Family) -> str | None:
        opens = self._windows.get(family)
        if opens is None:
            return None
        try:
            async with one_reading():
                answer = await opens()
        except Exception as exc:
            log.warning("switchboard.window_unreadable", family=family.value, error=str(exc))
            return None
        return (answer or "").strip() or None
