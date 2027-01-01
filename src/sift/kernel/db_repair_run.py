# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sift.kernel import lifecycle
from sift.kernel.log import get_logger, security_event
from sift.kernel.refused import Answered
from sift.kernel.sizes import size_said
from sift.kernel.wiring import Part

if TYPE_CHECKING:
    from sift.kernel.db import Database

log = get_logger(__name__)

SECONDS_PER_GB = {"copying": 2.2, "rebuilding": 6.6, "proving": 3.9, "swapping": 0.1}

State = Literal["idle", "running", "done", "failed"]

REPAIR: Part[RepairRun] = Part("library repair")


class RepairRefused(Answered, RuntimeError):
    status = 409


@dataclass(frozen=True)
class RepairState:
    state: State
    step: str | None = None
    seconds_left: int | None = None
    detail: str | None = None


class RepairRun:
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
        from sift.kernel.db_repair import room_needed

        if self._state == "running":
            raise RepairRefused("Sift is already repairing this library.")
        if not self._database.damage.writing_stopped:
            raise RepairRefused("This library isn't damaged, so there's nothing to repair.")
        needed = room_needed(self._database.path)
        if self._free_bytes() < needed:
            raise RepairRefused(
                f"The repair needs {size_said(needed)} of free disk space. Free up disk space,"
                " then click Repair again."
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
        self._restart()

    async def wait(self) -> None:
        if self._task is not None:
            await self._task
