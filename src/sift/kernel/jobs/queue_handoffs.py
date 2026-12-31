# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who hears about a job: the listeners told of stops and settles, and each task run's history line."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from sift.kernel.db import Connection, Row
from sift.kernel.jobs.queue_core import QueueCore, _tell
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject

log = get_logger("sift.kernel.jobs.queue")
# A declared task's run, taken back from the row that just settled, for its History line.
_USER_STILL_THERE = "SELECT 1 FROM users WHERE id = ?"


#: Whether anything of the run this job belongs to is still to do or being done: its row on Activity
#: ends with the last of them.
_RUN_GOES_ON = """
SELECT EXISTS (
       SELECT 1 FROM job_family_tallies
        WHERE root_id = (SELECT COALESCE(root_id, id) FROM jobs WHERE id = ?)
          AND state IN ('queued', 'running', 'blocked', 'paused')
) AS going
"""


#: The kinds of work the stop being told of named itself (None: every kind).
_CALLED_OFF: ContextVar[Collection[str] | None] = ContextVar("sift_called_off", default=())


@contextmanager
def calling_off(kinds: Collection[str] | None) -> Iterator[None]:
    """Around telling the listeners of a stop that named these kinds, or everything (None)."""
    token = _CALLED_OFF.set(kinds)
    try:
        yield
    finally:
        _CALLED_OFF.reset(token)


class HandOffs(QueueCore):
    """The queue's hand-offs to the rest of the process: stop and settle listeners, run records."""

    def listen_for_stops(self, listener: Callable[[Sequence[str]], None]) -> Callable[[], None]:
        """Be told the ids of jobs just asked to stop, so a handler hears it immediately rather than at
        its next heartbeat; the row stays the truth. Returns the way to stop hearing. Called after
        the commit; a listener must not block, and one that raises is logged."""
        self._stop_listeners.append(listener)

        def unlisten() -> None:
            if listener in self._stop_listeners:
                self._stop_listeners.remove(listener)

        return unlisten

    def listen_for_work(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Be told that a job was just queued, so an idle worker claims it immediately rather than at
        its next poll. Called after the commit; a listener must not block, and one that raises is
        logged. Returns the way to stop hearing."""
        self._work_listeners.append(listener)

        def unlisten() -> None:
            if listener in self._work_listeners:
                self._work_listeners.remove(listener)

        return unlisten

    def _stop_asked(self, job_ids: Sequence[str]) -> None:
        """Tell every listener these jobs were just asked to stop; never called with none."""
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
        """Write a line in the history for every run of this type, as a run of this task.

        Written in the transaction that settles the row, the only place the line is exact. Its
        subject is the task, so the task's history is one read. Only a run that STARTED writes a
        line; a pass made of pages has its run written by the ledger instead. A run a person
        pressed is named `pressed_title` where the task has one. With `only_what_it_did`, a run
        nobody pressed that finished without a note writes no line.
        """
        self._runs_recorded[job_type] = (task_id, title, pressed_title or title)
        if only_what_it_did:
            self._quiet_unrecorded.add(job_type)

    def listen_for_settled(
        self, job_type: str, listener: Callable[[str], Awaitable[None]], *, once: bool = False
    ) -> None:
        """Be told the id of each job of this type that settles: done, failed for good, cancelled.

        After the commit, from the call that settled it: how a timed task's scheduler places its
        next run without any handler queueing one. A listener that raises is logged. With `once`
        it hears of one job where a cancel took many, of however many of its types.
        """
        self._settled_listeners.setdefault(job_type, []).append((listener, once))

    @staticmethod
    def called_off(job_type: str) -> bool:
        """For a settle listener: whether the cancel it hears of took this kind of work by name, a
        pass's Cancel or Cancel all, so that the listener does not queue it again."""
        kinds = _CALLED_OFF.get()
        return kinds is None or job_type in kinds

    def listen_for_canceled(self, job_type: str, listener: Callable[[], Awaitable[None]]) -> None:
        """Be told that work of this type was canceled, waiting or running: once a cancel, however
        many rows it took and of how many of the listener's types. After the last of them has
        landed. A listener that raises is logged."""
        self._canceled_listeners.setdefault(job_type, []).append(listener)

    def listen_for_called_off(
        self, listener: Callable[[set[str], set[str]], Awaitable[None]]
    ) -> None:
        """Be told the job types and the products a person's Cancel of a run, a pass or everything
        took, after it landed. One file's Cancel tells nobody. A listener that raises is logged."""
        self._called_off_listeners.append(listener)

    async def _tell_called_off(
        self, rows: Sequence[Row], among: Collection[str] | None = None
    ) -> None:
        """`among` is the products the stop named: a step making others beside them kept those."""
        if not rows or not self._called_off_listeners:
            return
        # Looked up as it is asked: the registry loads this package.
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
        """Tell every admin's Activity that a run ended, where this job was the last of it."""
        row = await self._db.fetch_one(_RUN_GOES_ON, (job_id,))
        if row is not None and not row["going"]:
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
        """Tell the listeners of the jobs the start itself failed: a restart was their last try, and
        they settled before anything was listening. Once, before the workers start."""
        settled, self._settled_at_start = self._settled_at_start, []
        await self._tell_settled(settled)

    async def _record_runs(self, connection: Connection, rows: Sequence[Row], outcome: str) -> None:
        """The history line for each settled row that is a declared task's run. See `record_runs_of`."""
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
