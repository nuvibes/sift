# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any

from sift.kernel.db import Connection
from sift.kernel.ids import new_id
from sift.kernel.jobs.queue_core import ASKED_AT, Arrival, QueueCore, arrival_of
from sift.kernel.jobs.queue_rows import UnknownJobType, _check_payload, _fetch
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET, ATS
from sift.kernel.jobs.switchboard import JobSwitchedOff
from sift.kernel.jobs.tuning import (
    BACKGROUND_PRIORITY,
    BATCH_SETTLE_SECONDS,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_PRIORITY,
    MAX_ATTEMPTS_CEILING,
    PRESSED_FILE_PRIORITY,
    PRESSED_PRIORITY,
    PRIORITY_MAX,
    PRIORITY_MIN,
    SETTLE_LONGEST_SECONDS,
)
from sift.kernel.log import get_logger

log = get_logger("sift.kernel.jobs.queue")

_HELD_SETTLES: ContextVar[dict[tuple[str, str], tuple[Any, dict[str, Any]]] | None] = ContextVar(
    "jobs_held_settles", default=None
)

_Storages = Mapping[str, str | None]

HELD = ""


@asynccontextmanager
async def settles_sent_once() -> AsyncIterator[None]:
    if _HELD_SETTLES.get() is not None:
        yield
        return
    held: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {}
    token = _HELD_SETTLES.set(held)
    try:
        yield
    finally:
        _HELD_SETTLES.reset(token)
        for (job_type, _body), (queue, asked) in held.items():
            await queue.enqueue_when_settled(job_type, **asked)


_INSERT = (
    "INSERT INTO jobs (id, parent_id, type, state, priority, payload, max_attempts, "
    "run_after, created_at, updated_at, requested_by, timing, root_id, storage) "
    "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?, COALESCE("
    "(SELECT COALESCE(parent.root_id, parent.id) FROM jobs parent WHERE parent.id = ?), ?), ?)"
)
_PLACE = _INSERT + " RETURNING root_id"

SETTLE_SLACK_SECONDS = 10


PRESS = "press"
_SETTLE_HEAD = "UPDATE jobs SET state = 'done', progress = 0 WHERE id = ?"
_FORGET_HEAD = "DELETE FROM jobs WHERE id = ?"


def _under(row: tuple[Any, ...], head: str) -> tuple[Any, ...]:
    return (row[0], head, *row[2:11], head, *row[12:])


# quirk: SQLite uses a partial index only for a statement that repeats the index's condition
_PENDING_LIKE = (
    "SELECT id, priority, requested_by, timing, run_after, created_at FROM jobs"
    " WHERE type = ? AND payload = ? AND state IN ('queued', 'running', 'blocked', 'paused')"
    " AND state = 'queued' LIMIT 1"
)

_PUT_OFF = (
    "UPDATE jobs SET run_after = ?, updated_at = ?"
    " WHERE id = ? AND state = 'queued' AND run_after IS NOT NULL AND run_after < ?"
)

_RUN_NOW = (
    "UPDATE jobs SET timing = 'now', run_after = NULL, updated_at = ?"
    " WHERE id = ? AND state = 'queued'"
    " AND (COALESCE(timing, '') <> 'now' OR run_after IS NOT NULL)"
)

_WAIT_FOR_QUIET = (
    "UPDATE jobs SET timing = 'quiet', run_after = NULL, error = NULL, updated_at = ?"
    " WHERE id = ? AND state = 'queued' AND timing IS NULL"
)

_END_WAIT = (
    "UPDATE jobs SET run_after = NULL, updated_at = ?"
    " WHERE id = ? AND state = 'queued' AND run_after IS NOT NULL"
    " RETURNING type, COALESCE(root_id, id) AS family, timing, payload"
)

_FAMILY_LEFT = (
    "SELECT j.root_id AS root_id, j.payload AS payload, top.payload AS top_payload FROM jobs j"
    " LEFT JOIN jobs top ON top.id = j.root_id"
    " WHERE j.id = ? AND j.state = 'queued' AND COALESCE(top.type, '') <> 'press'"
    " AND j.root_id IS NOT (SELECT COALESCE(p.root_id, p.id) FROM jobs p WHERE p.id = ?)"
)
_ADOPT = (
    "UPDATE jobs SET parent_id = ?,"
    " root_id = (SELECT COALESCE(p.root_id, p.id) FROM jobs p WHERE p.id = ?), updated_at = ?"
    " WHERE id = ? AND state = 'queued'"
)
_WEIGHT_LEFT = "UPDATE jobs SET payload = ?, updated_at = ? WHERE id = ?"


def _lighter(top_payload: str, payload: str) -> str | None:
    top, row = json.loads(top_payload), json.loads(payload)
    each = top.get("each")
    if not isinstance(each, dict):
        return None
    for key in row.get("products") or []:
        if isinstance(each.get(key), int) and each[key] > 0:
            each[key] -= 1
    return json.dumps(top)


_RAISE_PRIORITY = "UPDATE jobs SET priority = ?, updated_at = ? WHERE id = ? AND state = 'queued'"

_NAME_REQUESTER = (
    "UPDATE jobs SET requested_by = ?, updated_at = ?"
    " WHERE id = ? AND state = 'queued' AND requested_by IS NULL"
)

_WITHDRAW_WAITING = """
UPDATE jobs
   SET state = 'canceled', updated_at = ?
 WHERE type = ? AND state = 'queued' AND timing IS NULL AND parent_id IS NULL
RETURNING id
"""

_RETIME_WAITING = """
UPDATE jobs
   SET run_after = ?, updated_at = ?
 WHERE id = ? AND state = 'queued' AND timing IS NULL
RETURNING id
"""


_SET_WAITING_UNITS = (
    "UPDATE jobs SET units = ?, updated_at = ? WHERE id = ? AND state = 'queued' RETURNING id"
)


async def _place(connection: Connection, row: tuple[Any, ...]) -> str:
    rows = await _fetch(connection, _PLACE, row)
    return str(rows[0]["root_id"])


class Enqueuing(QueueCore):
    async def enqueue(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        priority: int | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        parent_id: str | None = None,
        run_after: int | None = None,
        require_handler: bool = True,
        dedupe: bool = False,
        requested_by: str | None = None,
        at: str | None = None,
        settling: bool = False,
        with_row: tuple[str, tuple[Any, ...]] | None = None,
    ) -> str:
        priority, timing = await self._admit(
            job_type,
            priority=priority,
            max_attempts=max_attempts,
            requested_by=requested_by,
            at=at,
            parent_id=parent_id,
            require_handler=require_handler,
            held_to_urgency=not settling,
        )
        job_id, row, serialized = self._row(
            job_type,
            payload,
            priority=priority,
            max_attempts=max_attempts,
            parent_id=parent_id,
            run_after=run_after,
            requested_by=requested_by,
            timing=timing,
            storages=await self._storages([payload]),
        )

        if dedupe:
            placed, family = await self._enqueue_collapsing(
                job_type,
                serialized,
                row,
                priority=priority,
                requested_by=requested_by,
                timing=timing,
                settle_at=run_after if settling else None,
                with_row=with_row,
            )
            if family is None:
                return placed
        else:
            async with self._writing() as connection:
                family = await _place(connection, row)
                if with_row is not None:
                    await connection.execute(with_row[0], (job_id, *with_row[1]))

        log.info("job.enqueued", job_id=job_id, job_type=job_type, parent_id=parent_id)
        self._work_arrived([arrival_of(job_type, family, timing, run_after, serialized)])
        return job_id

    async def enqueue_children(
        self,
        parent_id: str,
        children: Sequence[tuple[str, Mapping[str, Any]]],
        *,
        priority: int = DEFAULT_PRIORITY,
        at: str | None = None,
        beside: tuple[str, tuple[Any, ...]] | None = None,
    ) -> list[str]:
        placing = []
        storages = await self._storages([payload for _, payload in children])
        for job_type, payload in children:
            urgency, timing = await self._admit(
                job_type,
                priority=priority,
                max_attempts=DEFAULT_MAX_ATTEMPTS,
                requested_by=None,
                at=at,
                parent_id=parent_id,
                require_handler=True,
            )
            job_id, row, serialized = self._row(
                job_type,
                payload,
                priority=urgency,
                max_attempts=DEFAULT_MAX_ATTEMPTS,
                parent_id=parent_id,
                run_after=None,
                requested_by=None,
                timing=timing,
                storages=storages,
            )
            placing.append((job_type, serialized, row, urgency, timing))
        if not placing:
            return []
        arrivals, placed = [], []
        async with self._writing() as connection:
            if beside is not None:
                await connection.execute(*beside)
            for job_type, serialized, row, urgency, timing in placing:
                job_id, family = await self._collapse_or_insert(
                    connection,
                    job_type,
                    serialized,
                    row,
                    priority=urgency,
                    requested_by=None,
                    timing=timing,
                )
                placed.append(job_id)
                if family is not None:
                    arrivals.append(Arrival(job_type, family, timing, None))
                    log.info("job.enqueued", job_id=job_id, job_type=job_type, parent_id=parent_id)
        self._work_arrived(arrivals)
        return placed

    async def enqueue_many(
        self,
        job_type: str,
        payloads: Sequence[Mapping[str, Any]],
        *,
        priority: int | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        require_handler: bool = True,
        dedupe: bool = False,
        requested_by: str | None = None,
        at: str | None = None,
        title: str | None = None,
        adopt_into: str | None = None,
        adopted: list[str] | None = None,
    ) -> list[str]:
        if not payloads:
            return []
        priority, timing = await self._admit(
            job_type,
            priority=priority,
            max_attempts=max_attempts,
            requested_by=requested_by,
            at=at,
            parent_id=None,
            require_handler=require_handler,
            pressed=PRESSED_FILE_PRIORITY,
        )
        storages = await self._storages(payloads)
        rows = [
            self._row(
                job_type,
                payload,
                priority=priority,
                max_attempts=max_attempts,
                parent_id=None,
                run_after=None,
                requested_by=requested_by,
                timing=timing,
                storages=storages,
            )
            for payload in payloads
        ]
        placed: list[str] = []
        families: list[str] = []
        async with self._writing() as connection:
            head = None if requested_by is None else await self._press_head(connection, rows, title)
            for job_id, written, serialized in rows:
                row = written if head is None else _under(written, head)
                if dedupe:
                    one, family = await self._collapse_or_insert(
                        connection,
                        job_type,
                        serialized,
                        row,
                        priority=priority,
                        requested_by=requested_by,
                        timing=timing,
                    )
                    placed.append(one)
                    taken = adopt_into is not None and family is None
                    if taken and await self._adopt(connection, one, str(adopt_into)):
                        adopted = [] if adopted is None else adopted
                        adopted.append(one)
                else:
                    family = await _place(connection, row)
                    placed.append(job_id)
                if family is not None:
                    families.append(family)
            new = sorted(set(placed) & {one[0] for one in rows})
            if head is not None and not new:
                await connection.execute(_FORGET_HEAD, (head,))
        for job_id in new:
            log.info("job.enqueued", job_id=job_id, job_type=job_type, parent_id=head)
        self._work_arrived(Arrival(job_type, family, timing, None) for family in families)
        return placed

    async def _adopt(self, connection: Connection, job_id: str, into: str) -> bool:
        left = await _fetch(connection, _FAMILY_LEFT, (job_id, into))
        if not left:
            return False
        now = self._now()
        await connection.execute(_ADOPT, (into, into, now, job_id))
        old = left[0]
        if old["top_payload"] is not None and old["root_id"] != job_id:
            lighter = _lighter(str(old["top_payload"]), str(old["payload"]))
            if lighter is not None:
                await connection.execute(_WEIGHT_LEFT, (lighter, now, old["root_id"]))
        return True

    async def _press_head(
        self,
        connection: Connection,
        rows: Sequence[tuple[str, tuple[Any, ...], str]],
        title: str | None,
    ) -> str:
        head = new_id()
        first = rows[0][1]
        body = json.dumps({**json.loads(rows[0][2]), **({"title": title} if title else {})})
        await connection.execute(
            _INSERT, (head, None, PRESS, first[3], body, *first[5:11], None, head, None)
        )
        await connection.execute(_SETTLE_HEAD, (head,))
        return head

    async def _admit(
        self,
        job_type: str,
        *,
        priority: int | None,
        max_attempts: int,
        requested_by: str | None,
        at: str | None,
        parent_id: str | None,
        require_handler: bool,
        held_to_urgency: bool = True,
        pressed: int = PRESSED_PRIORITY,
    ) -> tuple[int, str | None]:
        from sift.kernel.jobs.worker_pool import registered_handlers, registered_urgency

        if at is not None and at not in ATS:
            raise ValueError(f"at must be one of {', '.join(ATS)}")
        timing = at if at is not None else (AT_NOW if requested_by is not None else None)
        if priority is None:
            is_press = requested_by is not None and timing == AT_NOW
            priority = pressed if is_press else DEFAULT_PRIORITY

        ceiling = registered_urgency(job_type)
        if held_to_urgency and ceiling is not None and priority < ceiling:
            log.info("job.urgency_held", job_type=job_type, asked=priority, urgency=ceiling)
            priority = ceiling

        if require_handler and job_type not in registered_handlers():
            raise UnknownJobType(
                f"no handler is registered for job type {job_type!r}. Register one with "
                "register_handler() before enqueuing it."
            )
        refused = await self._switchboard.refusal(job_type, pressed=timing is not None)
        if refused is not None:
            log.info("job.switched_off", job_type=job_type, parent_id=parent_id)
            raise JobSwitchedOff(refused)
        if not 1 <= max_attempts <= MAX_ATTEMPTS_CEILING:
            raise ValueError(f"max_attempts must be between 1 and {MAX_ATTEMPTS_CEILING}")
        if not PRIORITY_MIN <= priority <= PRIORITY_MAX:
            raise ValueError(f"priority must be between {PRIORITY_MIN} and {PRIORITY_MAX}")

        return priority, timing

    def _row(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None,
        *,
        priority: int,
        max_attempts: int,
        parent_id: str | None,
        run_after: int | None,
        requested_by: str | None,
        timing: str | None,
        storages: _Storages,
    ) -> tuple[str, tuple[Any, ...], str]:
        body = dict(payload or {})
        _check_payload(body)
        serialized = json.dumps(body)
        storage = storages.get(str(body.get("asset_id")))

        job_id = new_id()
        now = self._now()
        row = (
            job_id,
            parent_id,
            job_type,
            priority,
            serialized,
            max_attempts,
            run_after,
            now,
            now,
            requested_by,
            timing,
            parent_id,
            job_id,
            storage,
        )
        return job_id, row, serialized

    async def _storages(self, payloads: Iterable[Mapping[str, Any] | None]) -> _Storages:
        named = {str((one or {}).get("asset_id") or "") for one in payloads} - {""}
        if self.storages_of is None or not named:
            return {}
        try:
            return await self.storages_of(sorted(named))
        except Exception:
            log.exception("jobs.storages_unknown", assets=len(named))
            return {}

    async def _enqueue_collapsing(
        self,
        job_type: str,
        serialized: str,
        row: tuple[Any, ...],
        *,
        priority: int,
        requested_by: str | None,
        timing: str | None,
        settle_at: int | None,
        with_row: tuple[str, tuple[Any, ...]] | None,
    ) -> tuple[str, str | None]:
        async with self._writing() as connection:
            placed, family = await self._collapse_or_insert(
                connection,
                job_type,
                serialized,
                row,
                priority=priority,
                requested_by=requested_by,
                timing=timing,
                settle_at=settle_at,
            )
            if with_row is not None:
                await connection.execute(with_row[0], (placed, *with_row[1]))
        return placed, family

    async def _collapse_or_insert(
        self,
        connection: Connection,
        job_type: str,
        serialized: str,
        row: tuple[Any, ...],
        *,
        priority: int,
        requested_by: str | None,
        timing: str | None,
        settle_at: int | None = None,
    ) -> tuple[str, str | None]:
        now = row[7]
        waiting = list(await connection.execute_fetchall(_PENDING_LIKE, (job_type, serialized)))
        if waiting:
            already = str(waiting[0]["id"])
            if int(waiting[0]["priority"]) > priority:
                await connection.execute(_RAISE_PRIORITY, (priority, now, already))
                log.info(
                    "job.enqueue_deduped_raised",
                    job_type=job_type,
                    job_id=already,
                    priority=priority,
                )
            if requested_by is not None and waiting[0]["requested_by"] is None:
                await connection.execute(_NAME_REQUESTER, (requested_by, now, already))
            if timing == AT_NOW and (
                waiting[0]["timing"] != AT_NOW or waiting[0]["run_after"] is not None
            ):
                await connection.execute(_RUN_NOW, (now, already))
                self._work_arrived([arrival_of(job_type, already, AT_NOW, None, serialized)])
            elif timing == AT_QUIET and waiting[0]["timing"] is None:
                await connection.execute(_WAIT_FOR_QUIET, (now, already))
                self._work_arrived([arrival_of(job_type, already, AT_QUIET, None, serialized)])
            elif settle_at is not None:
                latest = int(waiting[0]["created_at"]) + SETTLE_LONGEST_SECONDS
                later = min(settle_at, latest)
                await connection.execute(_PUT_OFF, (later, now, already, later))
            log.info("job.enqueue_deduped", job_type=job_type, job_id=already)
            return already, None
        return str(row[0]), await _place(connection, row)

    async def enqueue_when_settled(
        self,
        job_type: str,
        payload: Mapping[str, Any] | None = None,
        *,
        delay: int = BATCH_SETTLE_SECONDS,
        priority: int | None = None,
        requested_by: str | None = None,
    ) -> str:
        from sift.kernel.jobs.worker_pool import keeps_its_urgency, registered_urgency

        held = _HELD_SETTLES.get()
        if held is not None:
            asked = {
                "payload": payload,
                "delay": delay,
                "priority": priority,
                "requested_by": requested_by,
            }
            held[(job_type, json.dumps(dict(payload or {}), sort_keys=True))] = (self, asked)
            return HELD
        if priority is None:
            priority = DEFAULT_PRIORITY if requested_by is None else PRESSED_PRIORITY
        asking = ASKED_AT.get()
        ceiling = registered_urgency(job_type) or PRIORITY_MIN
        if asking is not None and not keeps_its_urgency(job_type):
            priority = min(priority, asking)
        elif asking is not None:
            priority = max(min(priority, asking), ceiling)
        elif priority < ceiling:
            log.info("job.urgency_held", job_type=job_type, asked=priority, urgency=ceiling)
            priority = ceiling
        if requested_by is None:
            waiting = await self._settle_still_waiting(job_type, payload, delay, priority)
            if waiting is not None:
                return waiting
        return await self.enqueue(
            job_type,
            payload,
            run_after=self._now() + delay,
            dedupe=True,
            priority=priority,
            requested_by=requested_by,
            settling=True,
        )

    async def _settle_still_waiting(
        self, job_type: str, payload: Mapping[str, Any] | None, delay: int, priority: int
    ) -> str | None:
        urgency, _ = await self._admit(
            job_type,
            priority=priority,
            max_attempts=DEFAULT_MAX_ATTEMPTS,
            requested_by=None,
            at=None,
            parent_id=None,
            require_handler=True,
            held_to_urgency=False,
        )
        body = dict(payload or {})
        _check_payload(body)
        row = await self._db.fetch_one(_PENDING_LIKE, (job_type, json.dumps(body)))
        if row is None or int(row["priority"]) > urgency:
            return None
        if row["run_after"] is None:
            return str(row["id"])
        wanted = min(self._now() + delay, int(row["created_at"]) + SETTLE_LONGEST_SECONDS)
        if int(row["run_after"]) < wanted - SETTLE_SLACK_SECONDS:
            return None
        return str(row["id"])

    async def settle_into(
        self, job_types: Sequence[str], *, priority: int = BACKGROUND_PRIORITY
    ) -> None:
        for job_type in job_types:
            try:
                await self.enqueue_when_settled(job_type, priority=priority)
            except JobSwitchedOff:
                log.info("job.settling_skipped", job_type=job_type, reason="switched off")

    async def retime_waiting(self, job_id: str, run_after: int) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _RETIME_WAITING, (run_after, self._now(), job_id))
        if rows:
            log.info("job.retimed", job_id=job_id, run_after=run_after)
        return bool(rows)

    async def bring_forward(
        self, job_type: str, payload: Mapping[str, Any], *, priority: int
    ) -> str | None:
        serialized = json.dumps(dict(payload))
        async with self._writing() as connection:
            waiting = list(await connection.execute_fetchall(_PENDING_LIKE, (job_type, serialized)))
            if not waiting or (waiting[0]["timing"] == AT_NOW and waiting[0]["run_after"] is None):
                return None
            job_id, now = str(waiting[0]["id"]), self._now()
            if int(waiting[0]["priority"]) > priority:
                await connection.execute(_RAISE_PRIORITY, (priority, now, job_id))
            await connection.execute(_RUN_NOW, (now, job_id))
        log.info("job.brought_forward", job_type=job_type, job_id=job_id)
        self._work_arrived([arrival_of(job_type, job_id, AT_NOW, None, serialized)])
        return job_id

    async def end_wait(self, job_id: str) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(connection, _END_WAIT, (self._now(), job_id))
        for row in rows:
            self._work_arrived(
                [arrival_of(row["type"], row["family"], row["timing"], None, row["payload"])]
            )
        return bool(rows)

    async def set_waiting_units(self, job_id: str, units: int) -> bool:
        async with self._writing() as connection:
            rows = await _fetch(
                connection, _SET_WAITING_UNITS, (max(0, units), self._now(), job_id)
            )
        return bool(rows)

    async def withdraw_waiting(self, job_type: str) -> list[str]:
        async with self._writing() as connection:
            rows = await _fetch(connection, _WITHDRAW_WAITING, (self._now(), job_type))
        ids = [str(row["id"]) for row in rows]
        if ids:
            log.info("job.withdrawn", job_type=job_type, job_count=len(ids))
        return ids
