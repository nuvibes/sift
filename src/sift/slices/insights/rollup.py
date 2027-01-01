# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from contextlib import suppress
from datetime import date, timedelta
from typing import Final

from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.kernel.when import day_of
from sift.slices.insights import store
from sift.slices.insights.metrics import NO_SITTING, PICKUP_GAP_SECONDS
from sift.slices.insights.store import HIDDEN_MARK, DayRow, Marks, day_bounds, local_today

log = get_logger(__name__)

ROLLUP_INTERVAL_SECONDS: Final = 60.0

CATCH_UP_PAUSE_SECONDS: Final = 2.0

FINISHED_AFTER_SECONDS: Final = 60 * 60

WAIT_AT_MOST_SECONDS: Final = 24 * 60 * 60

Waiting = Callable[[], Awaitable[bool]]

AfterDay = Callable[[str, date], Awaitable[object]]

_BEHIND = """
SELECT u.id AS user_id, u.created_at AS created_at, p.added_up_to AS added_up_to
  FROM users u
  LEFT JOIN insight_progress p ON p.user_id = u.id
 WHERE p.added_up_to IS NULL OR p.added_up_to < :last
 ORDER BY p.added_up_to IS NOT NULL, p.added_up_to, u.id
 LIMIT 1
"""

_FIRST_FACT = """
SELECT MIN(
         COALESCE((SELECT MIN(started_at) FROM plays WHERE user_id = :user), :made),
         COALESCE((SELECT MIN(started_at) FROM theater_sessions WHERE user_id = :user), :made),
         COALESCE((SELECT MIN(at) FROM opinions WHERE user_id = :user), :made),
         :made) AS first
"""

SETTLED_ROWS: Final = 5_000

_STALE = """
SELECT d.user_id AS user_id, u.cache_stamp AS stamp
  FROM users u
  JOIN insight_days d ON d.user_id = u.id AND d.split_at < u.cache_stamp
 LIMIT 1
"""

_STALE_DAYS = """
SELECT DISTINCT day FROM insight_days WHERE user_id = ? AND split_at < ? ORDER BY day
"""

_UNMARKED = """
SELECT d.user_id AS user_id, d.day AS day, u.cache_stamp AS stamp
  FROM insight_days d JOIN users u ON u.id = d.user_id
 GROUP BY d.user_id, d.day
HAVING MAX(d.metric = 'hidden_mark' AND d.key = 'rule' AND d.whole = ?) = 0
 LIMIT 1
"""

_DAY_ROWS = """
SELECT day, metric, key, whole, hidden FROM insight_days WHERE user_id = ? AND day = ?
"""

_STAMP = "SELECT cache_stamp FROM users WHERE id = ?"

_DIRTY = """
SELECT user_id, dirty_from, dirty_mark, added_up_to
  FROM insight_progress
 WHERE dirty_from IS NOT NULL
 LIMIT 1
"""

_STILL_GOING = """
SELECT EXISTS (SELECT 1 FROM plays p
                WHERE p.user_id = :user AND p.started_at >= :since AND p.made_at >= :recent)
       AS going
"""


def last_finished_day(now: float) -> date:
    return local_today(now - FINISHED_AFTER_SECONDS) - timedelta(days=1)


async def add_up_one_day(
    database: Database, *, now: float | None = None, after_day: Sequence[AfterDay] = ()
) -> bool:
    moment = time.time() if now is None else now
    if await add_up_again(database):
        return True
    last = last_finished_day(moment)
    behind = await database.fetch_one(_BEHIND, {"last": last.isoformat()})
    if behind is None:
        return False
    user_id = str(behind["user_id"])
    if behind["added_up_to"] is None:
        made = int(behind["created_at"] or moment)
        first = await database.fetch_one(_FIRST_FACT, {"user": user_id, "made": made})
        start = day_of(int(first["first"]) if first else made)
        async with database.write() as connection:
            await store.start_progress(connection, user_id, min(start - timedelta(days=1), last))
        return True
    day = date.fromisoformat(str(behind["added_up_to"])) + timedelta(days=1)
    opened, closed = day_bounds(day)
    waited_out = moment >= closed + WAIT_AT_MOST_SECONDS
    if not waited_out and await still_going(database, user_id, opened, moment):
        return False
    started = time.perf_counter()
    stamp_row = await database.fetch_one(_STAMP, (user_id,))
    stamp = int(stamp_row["cache_stamp"]) if stamp_row is not None else 0
    counted = await store.add_up(database.fetch_all, user_id, day)
    async with database.write() as connection:
        await store.write_day(connection, user_id, day, counted, stamp)
    log.info(
        "insights.day_added_up",
        user_id=user_id,
        day=day.isoformat(),
        rows=len(counted),
        ms=round((time.perf_counter() - started) * 1000, 1),
        behind_days=(last - day).days,
        waited_out=waited_out,
    )
    if day == last:
        for make in after_day:
            try:
                await make(user_id, day)
            except Exception:
                log.exception("insights.after_day_failed", user_id=user_id, day=day.isoformat())
    return True


async def still_going(database: Database, user_id: str, since: int, now: float) -> bool:
    row = await database.fetch_one(
        _STILL_GOING,
        {"user": user_id, "since": since, "recent": int(now) - PICKUP_GAP_SECONDS},
    )
    return bool(row is not None and row["going"])


async def add_up_again(database: Database) -> bool:
    dirty = await database.fetch_one(_DIRTY)
    if dirty is None:
        return False
    user_id = str(dirty["user_id"])
    day = date.fromisoformat(str(dirty["dirty_from"]))
    mark = int(dirty["dirty_mark"])
    started = time.perf_counter()
    stamp_row = await database.fetch_one(_STAMP, (user_id,))
    stamp = int(stamp_row["cache_stamp"]) if stamp_row is not None else 0
    counted = await store.add_up(database.fetch_all, user_id, day)
    async with database.write() as connection:
        await store.write_day_again(connection, user_id, day, counted, stamp, mark)
    log.info(
        "insights.day_added_up_again",
        user_id=user_id,
        day=day.isoformat(),
        rows=len(counted),
        ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return True


async def _rows_and_marks(database: Database, user_id: str, day: str) -> tuple[list[DayRow], Marks]:
    figures: list[DayRow] = []
    marks: Marks = {}
    for r in await database.fetch_all(_DAY_ROWS, (user_id, day)):
        row = DayRow(day, str(r["metric"]), str(r["key"]), int(r["whole"]), int(r["hidden"]))
        if row.metric == HIDDEN_MARK:
            marks[(day, row.key)] = row.whole
        else:
            figures.append(row)
    return figures, marks


async def split_stale_days(database: Database) -> bool:
    stale = await database.fetch_one(_STALE)
    if stale is None:
        return False
    user_id, stamp = str(stale["user_id"]), int(stale["stamp"])
    days = [str(r["day"]) for r in await database.fetch_all(_STALE_DAYS, (user_id, stamp))]
    now = await store.hidden_marks(
        database.fetch_all, user_id, date.fromisoformat(days[0]), date.fromisoformat(days[-1])
    )
    settled: dict[str, list[DayRow]] = {}
    held = 0
    first_moved: tuple[str, list[DayRow], frozenset[str]] | None = None
    for day in days:
        stored, kept = await _rows_and_marks(database, user_id, day)
        again = store.moved(day, (row.metric for row in stored), kept, now)
        if again - NO_SITTING:
            first_moved = first_moved or (day, stored, again)
            continue
        settled[day] = await _changed(database, user_id, day, stored, again)
        held += len(stored)
        if held >= SETTLED_ROWS:
            break
    if not settled and first_moved is not None:
        day, stored, again = first_moved
        changed = await _changed(database, user_id, day, stored, again)
        settled[day] = changed + store.mark_rows(day, now)
    async with database.write() as connection:
        for day, split in settled.items():
            await store.write_split(connection, user_id, date.fromisoformat(day), split, stamp)
    log.debug("insights.days_split_again", user_id=user_id, days=len(settled))
    return True


async def _changed(
    database: Database, user_id: str, day: str, stored: list[DayRow], again: frozenset[str]
) -> list[DayRow]:
    when = date.fromisoformat(day)
    split = await store.resplit(database.fetch_all, user_id, when, stored, again)
    return [new for old, new in zip(stored, split, strict=True) if new != old]


async def mark_one_day(database: Database) -> bool:
    found = await database.fetch_one(_UNMARKED, (store.SPLIT_RULE,))
    if found is None:
        return False
    user_id, day, stamp = str(found["user_id"]), str(found["day"]), int(found["stamp"])
    when = date.fromisoformat(day)
    marks = await store.hidden_marks(database.fetch_all, user_id, when, when)
    stored, _ = await _rows_and_marks(database, user_id, day)
    again = frozenset(row.metric for row in stored)
    split = await _changed(database, user_id, day, stored, again) + store.mark_rows(day, marks)
    async with database.write() as connection:
        await store.write_split(connection, user_id, when, split, stamp)
    return True


async def one_piece(
    database: Database, *, now: float | None = None, after_day: Sequence[AfterDay] = ()
) -> bool:
    if await add_up_one_day(database, now=now, after_day=after_day):
        return True
    return await split_stale_days(database)


async def keep_the_days_added_up(
    database: Database,
    stop: asyncio.Event,
    *,
    somebody_waiting: Waiting,
    after_day: Sequence[AfterDay] = (),
    interval: float = ROLLUP_INTERVAL_SECONDS,
    catch_up: float = CATCH_UP_PAUSE_SECONDS,
) -> None:
    pause = interval
    all_marked = False
    while not stop.is_set():
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=pause)
        if stop.is_set():
            return
        pause = interval
        try:
            if await somebody_waiting():
                if await split_stale_days(database):
                    pause = catch_up
                continue
            if await one_piece(database, after_day=after_day):
                pause = catch_up
            elif not all_marked:
                all_marked = not await mark_one_day(database)
                pause = interval if all_marked else catch_up
        except Exception:
            log.exception("insights.rollup_failed")


__all__ = [
    "CATCH_UP_PAUSE_SECONDS",
    "ROLLUP_INTERVAL_SECONDS",
    "add_up_again",
    "add_up_one_day",
    "day_bounds",
    "keep_the_days_added_up",
    "last_finished_day",
    "mark_one_day",
    "one_piece",
    "split_stale_days",
]
