# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repair of the open library, asked for by an admin while Sift runs: every connection closed,
`db_repair` run on the closed file, the library opened again, and Sift restarted when something
supervises it, so every part starts as on any other day."""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sift.kernel import lifecycle
from sift.kernel.log import get_logger, security_event
from sift.kernel.sizes import size_said
from sift.kernel.wiring import Part

if TYPE_CHECKING:
    from sift.kernel.db import Database

log = get_logger(__name__)

#: Seconds per gigabyte of library for each step, as an 8.95 GB library on a solid-state disk takes
#: them (114 s in all); a plain guide to the time left, never a promise.
SECONDS_PER_GB = {"copying": 2.2, "rebuilding": 6.6, "proving": 3.9, "swapping": 0.1}

State = Literal["idle", "running", "done", "failed"]

REPAIR: Part[RepairRun] = Part("library repair")


class RepairRefused(RuntimeError):
    """A repair that cannot start: one is running, nothing is damaged, or there is no room."""


@dataclass(frozen=True)
class RepairState:
    """What a screen shows of the repair."""

    state: State
    step: str | None = None
    seconds_left: int | None = None
    #: What went wrong, for a repair that failed; the room it needs, for one refused for space.
    detail: str | None = None


class RepairRun:
    """One repair at a time of the library `database` holds open."""

    def __init__(
        self,
        database: Database,
        *,
        stop_work: Callable[[], Awaitable[None]] | None = None,
        restart: Callable[[], bool] = lifecycle.ask_to_restart,
        free_bytes: Callable[[], int] | None = None,
    ) -> None:
        self._database = database
        self._stop_work = stop_work
        self._restart = restart
        self._free_bytes = free_bytes or (lambda: shutil.disk_usage(database.path.parent).free)
        self._state: State = "idle"
        self._step: str | None = None
        self._detail: str | None = None
        self._began_step = 0.0
        self._size = 0
        self._task: asyncio.Task[None] | None = None

    def state(self) -> RepairState:
        if self._state != "running" or self._step is None:
            return RepairState(self._state, self._step, None, self._detail)
        return RepairState("running", self._step, self._seconds_left(), None)

    def _seconds_left(self) -> int:
        gigabytes = self._size / 1e9
        steps = list(SECONDS_PER_GB)
        at = steps.index(self._step) if self._step in steps else 0
        this_one = SECONDS_PER_GB[steps[at]] * gigabytes - (time.monotonic() - self._began_step)
        later = sum(SECONDS_PER_GB[name] * gigabytes for name in steps[at + 1 :])
        return max(0, round(max(0.0, this_one) + later))

    def start(self, by: str) -> None:
        """Begin the repair, or raise `RepairRefused` with the sentence to show."""
        # Here, not at the top: the repair is loaded only when a damaged library asks for it.
        from sift.kernel.db_repair import room_needed

        if self._state == "running":
            raise RepairRefused("A repair is already running.")
        if not self._database.damage.writing_stopped:
            raise RepairRefused("Nothing is damaged, so there's nothing to repair.")
        needed = room_needed(self._database.path)
        if self._free_bytes() < needed:
            raise RepairRefused(
                f"The repair needs {size_said(needed)} free on the disk the library is on, and "
                "the disk has less than that. Free some space and press Repair again."
            )
        self._size = needed // 2
        security_event("library.repair_started", by=by)
        self._state, self._step, self._detail = "running", None, None
        self._task = asyncio.create_task(self._run(by), name="db.repair")

    def _reached(self, step: str) -> None:
        self._step, self._began_step = step, time.monotonic()

    async def _run(self, by: str) -> None:
        from sift.kernel.db_repair import repair_database

        database = self._database
        loop = asyncio.get_running_loop()

        def reached(name: str) -> None:
            loop.call_soon_threadsafe(self._reached, name)

        try:
            if self._stop_work is not None:
                await self._stop_work()
            # Readers were read-only and the writer refused every write since the damage: closing
            # loses nothing, and the file is then the repair's alone.
            await database.close()
            repaired = False
            try:
                done = await asyncio.to_thread(
                    repair_database,
                    database.path,
                    step=reached,
                )
                repaired = True
            finally:
                await database.connect(still_damaged=not repaired)
        except Exception as failed:
            # A proof that failed (`RepairFailed`) moved nothing: the damaged library is still in
            # place, open read-only as before.
            self._state, self._detail = "failed", str(failed)
            log.error("db.repair_failed", detail=str(failed))
            security_event("library.repair_failed", by=by)
            return
        self._state, self._step = "done", None
        log.info(
            "db.repaired",
            tables=done.tables,
            rows=done.rows,
            took_seconds=done.took_seconds,
            set_aside=done.set_aside.name,
        )
        security_event("library.repaired", by=by, set_aside=done.set_aside.name)
        # Every part starts again as on any other day; with nothing to start Sift again, the
        # library stays open and writes, and the workers wait for the next start.
        self._restart()

    async def wait(self) -> None:
        """Until the repair in flight ends. For a caller that must not go on before it."""
        if self._task is not None:
            await self._task
