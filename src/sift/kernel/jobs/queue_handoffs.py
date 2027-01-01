# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from sift.kernel.db import Connection, Row, sole_row
from sift.kernel.jobs.queue_core import QueueCore, _tell
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject

log = get_logger("sift.kernel.jobs.queue")
_USER_STILL_THERE = "SELECT 1 FROM users WHERE id = ?"


_RUN_GOES_ON = """
SELECT EXISTS (
       SELECT 1 FROM job_family_tallies
        WHERE root_id = (SELECT COALESCE(root_id, id) FROM jobs WHERE id = ?)
          AND state IN ('queued', 'running', 'blocked', 'paused')
) AS going
"""


_CALLED_OFF: ContextVar[Collection[str] | None] = ContextVar("sift_called_off", default=())


@contextmanager
def calling_off(kinds: Collection[str] | None) -> Iterator[None]:
    token = _CALLED_OFF.set(kinds)
    try:
        yield
    finally:
        _CALLED_OFF.reset(token)


class HandOffs(QueueCore):
    def listen_for_stops(self, listener: Callable[[Sequence[str]], None]) -> Callable[[], None]:
        self._stop_listeners.append(listener)

        def unlisten() -> None:
            if listener in self._stop_listeners:
                self._stop_listeners.remove(listener)

        return unlisten

    def listen_for_work(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._work_listeners.append(listener)

        def unlisten() -> None:
            if listener in self._work_listeners:
                self._work_listeners.remove(listener)

        return unlisten

    def _stop_asked(self, job_ids: Sequence[str]) -> None:
        for listener in list(self._stop_listeners):
            try:
                listener(job_ids)
            except Exception:
                log.exception("job.stop_listener_failed", job_count=len(job_ids))

    def record_runs_of(
        self,
        job_type: str,
        *,
        task_id: str,
        title: str,
        pressed_title: str | None = None,
        only_what_it_did: bool = False,
    ) -> None:
        self._runs_recorded[job_type] = (task_id, title, pressed_title or title)
        if only_what_it_did:
            self._quiet_unrecorded.add(job_type)

    def listen_for_settled(
        self, job_type: str, listener: Callable[[str], Awaitable[None]], *, once: bool = False
    ) -> None:
        self._settled_listeners.setdefault(job_type, []).append((listener, once))

    @staticmethod
    def called_off(job_type: str) -> bool:
        kinds = _CALLED_OFF.get()
        return kinds is None or job_type in kinds

    def listen_for_canceled(self, job_type: str, listener: Callable[[], Awaitable[None]]) -> None:
        self._canceled_listeners.setdefault(job_type, []).append(listener)

    def listen_for_called_off(
        self, listener: Callable[[set[str], set[str]], Awaitable[None]]
    ) -> None:
        self._called_off_listeners.append(listener)

    async def _tell_called_off(
        self, rows: Sequence[Row], among: Collection[str] | None = None
    ) -> None:
        if not rows or not self._called_off_listeners:
            return
        from sift.kernel.jobs.registry import made_by

        products: set[str] = set()
        for kind, named in {(str(row["type"]), row["products"]) for row in rows}:
            products.update(await made_by(kind, json.loads(named) if named else ()))
        if among:
            products.intersection_update(among)
        for listener in self._called_off_listeners:
            try:
                await listener({str(row["type"]) for row in rows}, products)
            except Exception:
                log.exception("job.called_off_listener_failed")

    async def _tell_canceled(self, rows: Sequence[Row]) -> None:
        listeners = [
            one
            for kind in dict.fromkeys(str(row["type"]) for row in rows)
            for one in self._canceled_listeners.get(kind, ())
        ]
        for listener in dict.fromkeys(listeners):
            try:
                await listener()
            except Exception:
                log.exception("job.canceled_listener_failed")

    async def _tell_ended(self, job_id: str) -> None:
        row = await self._db.fetch_one(_RUN_GOES_ON, (job_id,))
        if not sole_row(row)["going"]:
            self._say_a_run_ended()

    async def _tell_settled(self, rows: Sequence[Row]) -> None:
        if rows:
            _tell(self._end_listeners)
        told: list[Callable[[str], Awaitable[None]]] = []
        for row in rows:
            for listener, once in self._settled_listeners.get(str(row["type"]), ()):
                if once:
                    if listener in told:
                        continue
                    told.append(listener)
                try:
                    await listener(str(row["id"]))
                except Exception:
                    log.exception("job.settled_listener_failed", job_type=row["type"])

    async def tell_settled_at_start(self) -> None:
        settled, self._settled_at_start = self._settled_at_start, []
        await self._tell_settled(settled)

    async def _record_runs(self, connection: Connection, rows: Sequence[Row], outcome: str) -> None:
        if not self._runs_recorded:
            return
        now = self._now()
        for row in rows:
            named = self._runs_recorded.get(str(row["type"]))
            if named is None or row["started_at"] is None:
                continue
            task_id, title, pressed_title = named
            actor = Actor.sift()
            requested_by = row["requested_by"]
            if requested_by is not None and await connection.execute_fetchall(
                _USER_STILL_THERE, (requested_by,)
            ):
                actor = Actor.user(str(requested_by))
                title = pressed_title
            said = row["error"] if outcome == "failed" else row["note"]
            quiet = said is None and outcome == "done" and actor.kind == "sift"
            if quiet and str(row["type"]) in self._quiet_unrecorded:
                continue
            await record_event(
                connection,
                actor=actor,
                verb="ran",
                subject=Subject("run", task_id, title),
                payload=json.dumps(
                    {
                        "task": task_id,
                        "job": str(row["id"]),
                        "outcome": outcome,
                        "seconds": max(0, now - int(row["started_at"])),
                        "said": said,
                    }
                ),
            )
