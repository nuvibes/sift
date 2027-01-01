# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from bisect import bisect_right
from collections.abc import Awaitable, Callable, Container, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import blake2b
from typing import Final, NamedTuple
from weakref import WeakKeyDictionary

from sift.kernel import when as machine
from sift.kernel.access.arrivals import STILL_HERE, Fetch
from sift.kernel.audience import Audience
from sift.kernel.changes import About, announce, telling
from sift.kernel.content.view_rule import counts_as_a_view
from sift.kernel.db import Connection, Database, Row, sole_row
from sift.kernel.ids import new_id
from sift.kernel.memo import MarkedMemo
from sift.kernel.sql_splice import splice
from sift.slices.insights.metrics import (
    ANYTHING,
    BY_HIDEABLE_THING,
    DAY_OPINION_FILES,
    DAY_PLAYS,
    DAY_RAN_ON_FILES,
    FROM_HIDDEN_VIEWS,
    FROM_WALLS,
    KEYED_BY_SITTINGS,
    METRICS,
    METRICS_VERSION,
    MINUTES,
    NEVER_HIDDEN,
    NO_SITTING,
    PER_FILE,
    WORK,
    rows_of,
    split_file_key,
    walls_of,
)
from sift.slices.insights.metrics_record import days_together

LIVE_DAYS: Final = 7


@dataclass(frozen=True)
class DayRow:
    day: str
    metric: str
    key: str
    whole: int
    hidden: int

    def shown(self, *, locked: bool) -> int:
        return self.whole - self.hidden if locked else self.whole


@dataclass(frozen=True)
class Figures:
    rows: tuple[DayRow, ...]
    live_days: tuple[str, ...]
    missing_days: tuple[str, ...]


@dataclass(frozen=True)
class RecapRow:
    id: str
    user_id: str
    period: str
    made_at: int
    seen_at: int | None
    body: str
    metrics_version: int = METRICS_VERSION
    left_out: tuple[str, ...] = ()


def local_today(now: float | None = None) -> date:
    return machine.today(now)


def day_bounds(day: date) -> tuple[int, int]:
    return machine.day_bounds(day)


def _days(day_from: date, day_to: date) -> list[date]:
    return [day_from + timedelta(days=n) for n in range((day_to - day_from).days + 1)]


_HIDDEN_FILES = splice(
    """
SELECT f.value AS asset_id
  FROM json_each(:files) f
 WHERE NOT EXISTS (SELECT 1 FROM viewer_assets va
                    WHERE va.user_id = :user AND va.asset_id = f.value AND va.concealed = 0)
   AND ({{STILL_HERE}}
        OR NOT EXISTS (SELECT 1 FROM insight_days d
                        WHERE d.user_id = :user AND d.day = :day
                          AND d.metric IN ('sittings:file', 'rated:file', 'o:file',
                                           'starred:file', 'first_file', 'last_file',
                                           'new_favourites:file', 'rediscovered:file')
                          AND substr(d.key, instr(d.key, ':') + 1) = f.value
                          AND d.hidden = 0))
""",
    STILL_HERE=STILL_HERE.format(file="f.value"),
)


_NOT_SHOWN_NOW = splice(
    """
SELECT f.value AS asset_id
  FROM json_each(:files) f
 WHERE {{STILL_HERE}}
   AND NOT EXISTS (SELECT 1 FROM viewer_assets va
                    WHERE va.user_id = :user AND va.asset_id = f.value AND va.concealed = 0)
""",
    STILL_HERE=STILL_HERE.format(file="f.value"),
)


async def not_shown_now(fetch: Fetch, user_id: str, files: Iterable[str]) -> frozenset[str]:
    wanted = sorted(set(files))
    if not wanted:
        return frozenset()
    rows = await fetch(_NOT_SHOWN_NOW, {"user": user_id, "files": json.dumps(wanted)})
    return frozenset(str(row["asset_id"]) for row in rows)


def _views(sittings: Iterable[Row]) -> list[str]:
    return [
        str(row["id"])
        for row in sittings
        if counts_as_a_view(str(row["media_type"]), row["length_ms"], int(row["watched_ms"]))
    ]


async def views_of_the_day(fetch: Fetch, user_id: str, day: date) -> tuple[list[str], set[str]]:
    start, end = day_bounds(day)
    rows = await fetch(DAY_PLAYS, {"user": user_id, "start": start, "end": end})
    return _views(rows), {str(row["asset_id"]) for row in rows if row["asset_id"] is not None}


async def _files_beside(fetch: Fetch, base: Mapping[str, object]) -> set[str]:
    return {
        str(row["asset_id"])
        for statement in (DAY_OPINION_FILES, DAY_RAN_ON_FILES)
        for row in await fetch(statement, base)
    }


_SHOWN_FILES = """
SELECT va.asset_id FROM json_each(:files) f
 CROSS JOIN viewer_assets va ON va.user_id = :user AND va.asset_id = f.value
 WHERE va.concealed = 0 OR :hidden_too = 1
"""


async def shown_files(
    fetch: Fetch, user_id: str, files: Iterable[str], *, hidden_too: bool = False
) -> set[str]:
    wanted = sorted(set(files))
    if not wanted:
        return set()
    binds = {"user": user_id, "files": json.dumps(wanted), "hidden_too": int(hidden_too)}
    rows = await fetch(_SHOWN_FILES, binds)
    return {str(row["asset_id"]) for row in rows}


async def hidden_files(fetch: Fetch, user_id: str, day: date, files: Iterable[str]) -> list[str]:
    wanted = sorted(set(files))
    if not wanted:
        return []
    rows = await fetch(
        _HIDDEN_FILES, {"user": user_id, "day": day.isoformat(), "files": json.dumps(wanted)}
    )
    return [str(row["asset_id"]) for row in rows]


async def count_day(
    fetch: Fetch, user_id: str, day: date, metrics: Iterable[str] = METRICS
) -> list[DayRow]:
    asked = sorted(set(metrics))
    unknown = [metric for metric in asked if metric not in METRICS]
    if unknown:
        raise ValueError(f"not a metric: {', '.join(unknown)}")
    start, end = day_bounds(day)
    base = {"user": user_id, "start": start, "end": end}
    if NO_SITTING.issuperset(asked):
        return await _counted(fetch, day, asked, base)
    (anything,) = await fetch(ANYTHING, base)
    if not anything["anything"] and not await rows_of("files_added", fetch, base):
        return []
    views, files = await views_of_the_day(fetch, user_id, day)
    hidden = await hidden_files(fetch, user_id, day, files | await _files_beside(fetch, base))
    params = {**base, "views": json.dumps(views), "hidden": json.dumps(hidden)}
    if not FROM_WALLS.isdisjoint(asked):
        params["walls"] = await walls_of(fetch, params)
    return await _counted(fetch, day, asked, params)


async def _counted(
    fetch: Fetch, day: date, asked: Sequence[str], params: Mapping[str, object]
) -> list[DayRow]:
    counted: list[DayRow] = []
    iso = day.isoformat()
    for metric in asked:
        for row in await rows_of(metric, fetch, params):
            whole = int(row["whole"] or 0)
            if whole == 0 and metric not in MINUTES:
                continue
            counted.append(
                DayRow(iso, metric, str(row["key"] or ""), whole, int(row["hidden"] or 0))
            )
    return counted


HIDDEN_MARK: Final = "hidden_mark"
RAN_ON: Final = "ran_on"
_RAN_ON_METRICS: Final = frozenset({"latest_finish"})
RULE: Final = "rule"
SPLIT_RULE: Final = 3
WORK_RULE: Final = 2

_NOT_SHOWN = """
WITH x AS (
  SELECT p.asset_id AS about, p.started_at AS at, 1 AS sat,
         MAX(p.made_at, p.started_at + p.duration_ms / 1000) AS until
    FROM plays p
   WHERE p.user_id = :user AND p.started_at >= :start - 86400 AND p.started_at < :end + 86400
     AND p.asset_id IS NOT NULL
  UNION ALL
  SELECT o.subject_id, o.at, 0, 0
    FROM opinions o
   WHERE o.user_id = :user AND o.at >= :start AND o.at < :end AND o.subject_kind = 'asset'
  UNION ALL
  SELECT COALESCE(d.asset_id, 'download:' || d.id), d.finished_at, 0, 0
    FROM downloads d
   WHERE d.state = 'done' AND d.finished_at >= :start AND d.finished_at < :end
     AND (d.requested_by = :user OR d.requested_by IS NULL)
  UNION ALL
  SELECT s.subject_id, w.decided_at, 0, 0
    FROM workbench_decisions w
    JOIN workbench_decision_subjects s ON s.decision_id = w.id AND s.kind = 'asset'
   WHERE w.actor_id = :user AND w.actor_kind = 'user' AND w.verb = 'filed'
     AND w.decided_at >= :start AND w.decided_at < :end
)
SELECT x.about, x.at, x.sat, x.until
  FROM x
 WHERE NOT EXISTS (SELECT 1 FROM viewer_assets va
                    WHERE va.user_id = :user AND va.asset_id = x.about AND va.concealed = 0)
"""

Marks = dict[tuple[str, str], int]


def _digest(files: Iterable[str]) -> int:
    named = "\n".join(sorted(files)).encode()
    return int.from_bytes(blake2b(named, digest_size=8).digest(), signed=True)


async def hidden_marks(fetch: Fetch, user_id: str, day_from: date, day_to: date) -> Marks:
    days = _days(day_from, day_to)
    bounds = [day_bounds(day) for day in days]
    starts = [start for start, _ in bounds]
    found: dict[tuple[int, str], set[str]] = {}
    span = {"user": user_id, "start": starts[0], "end": bounds[-1][1]}
    for row in await fetch(_NOT_SHOWN, span):
        moment = int(row["at"])
        on = bisect_right(starts, moment) - 1
        for n in range(max(0, on - 2), min(len(days), on + 3)):
            start, end = bounds[n]
            if start <= moment < end or (
                row["sat"] and start - 86400 <= moment < start <= int(row["until"] or 0)
            ):
                found.setdefault((n, ""), set()).add(str(row["about"]))
            elif row["sat"] and end <= moment < end + 86400:
                found.setdefault((n, RAN_ON), set()).add(str(row["about"]))
    return {
        (day.isoformat(), key): _digest(found.get((n, key), ()))
        for n, day in enumerate(days)
        for key in ("", RAN_ON)
    }


def moved(day: str, metrics: Iterable[str], kept: Marks, now: Marks) -> frozenset[str]:
    asked = frozenset(metrics)
    if kept.get((day, "")) != now[(day, "")]:
        return asked
    ran_on = kept.get((day, RAN_ON)) != now[(day, RAN_ON)]
    return asked & (NO_SITTING | _RAN_ON_METRICS if ran_on else NO_SITTING)


def mark_rows(day: str, marks: Marks) -> list[DayRow]:
    kept = {"": marks[(day, "")], RAN_ON: marks[(day, RAN_ON)], RULE: SPLIT_RULE}
    return [DayRow(day, HIDDEN_MARK, key, whole, 0) for key, whole in kept.items()]


async def add_up(fetch: Fetch, user_id: str, day: date) -> list[DayRow]:
    marks = await hidden_marks(fetch, user_id, day, day)
    counted = await count_day(fetch, user_id, day)
    return counted + mark_rows(day.isoformat(), marks) if counted else counted


_STAMP = "SELECT cache_stamp FROM users WHERE id = ?"
_PROGRESS = "SELECT added_up_to FROM insight_progress WHERE user_id = ?"
_STORED = """
SELECT day, metric, key, whole, hidden, split_at
  FROM insight_days
 WHERE user_id = :user AND day >= :from AND day <= :to
   AND metric IN (SELECT value FROM json_each(:metrics))
"""

_STORED_NAMED = """
SELECT day, metric, key, whole, hidden, split_at
  FROM insight_days
 WHERE user_id = :user AND day >= :from AND day <= :to
   AND metric IN (SELECT value FROM json_each(:metrics))
   AND (split_at < :stamp
        OR metric IN (SELECT value FROM json_each(:whole))
        OR (metric, key) IN (SELECT n.value ->> 0, n.value ->> 1 FROM json_each(:named) n))
"""


@dataclass(frozen=True)
class Named:
    figures: AbstractSet[tuple[str, str]]
    whole: AbstractSet[str]


async def stamp_of(database: Database, user_id: str) -> int:
    row = await database.fetch_one(_STAMP, (user_id,))
    return int(row["cache_stamp"]) if row is not None else 0


_FIRST_DAY = "SELECT MIN(day) AS first FROM insight_days WHERE user_id = ?"

_EVER_SAT = (
    "SELECT 1 AS sat FROM insight_days WHERE user_id = ? AND metric = 'sittings' AND whole > 0"
    " LIMIT 1"
)


async def first_day(database: Database, user_id: str) -> date | None:
    row = sole_row(await database.fetch_one(_FIRST_DAY, (user_id,)))
    return None if row["first"] is None else date.fromisoformat(str(row["first"]))


async def ever_sat(database: Database, user_id: str) -> bool:
    return await database.fetch_one(_EVER_SAT, (user_id,)) is not None


async def added_up_to(database: Database, user_id: str) -> date | None:
    row = await database.fetch_one(_PROGRESS, (user_id,))
    return date.fromisoformat(str(row["added_up_to"])) if row is not None else None


READ_SPLITS_KEPT: Final = 4096


class Fresh(NamedTuple):
    hidden: dict[tuple[str, str], int]
    shown: dict[str, dict[str, int] | None]


_READ_SPLITS: WeakKeyDictionary[Database, MarkedMemo[Fresh]] = WeakKeyDictionary()
_READ_MARKS: WeakKeyDictionary[Database, MarkedMemo[Marks]] = WeakKeyDictionary()

_HIDES_A_FILE = """
SELECT EXISTS (SELECT 1 FROM viewer_assets va WHERE va.user_id = :user AND va.concealed = 1)
    OR EXISTS (SELECT 1 FROM file_departure_viewers v
                WHERE v.user_id = :user AND v.concealed = 1) AS hides
"""


_HIDDEN_THINGS = """
SELECT k.value AS id
  FROM json_each(:things) k
 WHERE EXISTS (SELECT 1 FROM person_user_state h
                WHERE h.person_id = k.value AND h.user_id = :user AND h.hidden = 1)
    OR EXISTS (SELECT 1 FROM site_user_state h
                WHERE h.site_id = k.value AND h.user_id = :user AND h.hidden = 1)
    OR EXISTS (SELECT 1 FROM tag_user_state h
                WHERE h.tag_id = k.value AND h.user_id = :user AND h.hidden = 1)
    OR EXISTS (SELECT 1 FROM collection_user_state h
                WHERE h.collection_id = k.value AND h.user_id = :user AND h.hidden = 1)
"""


def _a_wall_may_be_hidden(sittings: Iterable[Row], hidden: Container[str], start: int) -> bool:
    touched: set[str] = set()
    shown: set[str] = set()
    for row in sittings:
        if row["wall"] is None or row["asset_id"] is None:
            continue
        if str(row["asset_id"]) in hidden:
            touched.add(str(row["wall"]))
        elif int(row["started_at"]) >= start and int(row["watched_ms"]) > 0:
            shown.add(str(row["wall"]))
    return not touched <= shown


def _rows_by_files(
    stored: Iterable[DayRow], files: Container[str], hidden: Container[str]
) -> dict[tuple[str, str], int]:
    asked = ((row, split_file_key(row.key)[1]) for row in stored if row.metric in PER_FILE)
    return {
        (row.metric, row.key): row.whole if file in hidden else 0
        for row, file in asked
        if file in files
    }


async def _unsettled(
    fetch: Fetch,
    user_id: str,
    stored: Iterable[DayRow],
    found: Mapping[tuple[str, str], int],
    *,
    sat: bool,
) -> set[str]:
    unsettled: set[str] = set()
    partly: dict[str, set[str]] = {}
    for row in stored:
        part = found.get((row.metric, row.key))
        if part is None and row.hidden and not (sat and row.metric in KEYED_BY_SITTINGS):
            unsettled.add(row.metric)
        elif row.metric in BY_HIDEABLE_THING and (part or 0) < row.whole:
            partly.setdefault(row.key, set()).add(row.metric)
    if partly:
        things = {"user": user_id, "things": json.dumps(sorted(partly))}
        for one in await fetch(_HIDDEN_THINGS, things):
            unsettled |= partly[str(one["id"])]
    return unsettled


async def _sat_hidden(
    fetch: Fetch, user_id: str, day: date, stored: Iterable[DayRow], metrics: AbstractSet[str]
) -> dict[tuple[str, str], int]:
    start, end = day_bounds(day)
    base = {"user": user_id, "start": start, "end": end}
    sittings = await fetch(DAY_PLAYS, base)
    files = {str(row["asset_id"]) for row in sittings if row["asset_id"] is not None}
    files |= await _files_beside(fetch, base)
    listed = await hidden_files(fetch, user_id, day, files)
    hidden = frozenset(listed)
    views = _views(row for row in sittings if row["asset_id"] in hidden)
    params = {**base, "views": json.dumps(views), "hidden": json.dumps(listed), "walls": "[]"}
    walled = _a_wall_may_be_hidden(sittings, hidden, start)
    if walled:
        params["walls"] = await walls_of(fetch, params)
    summed = metrics & FROM_HIDDEN_VIEWS
    counted = await _counted(fetch, day, sorted(summed), params) if views or walled else []
    found = {(row.metric, row.key): row.hidden for row in counted}

    asked = [row for row in stored if row.metric in metrics]
    out = _rows_by_files(asked, files, hidden)
    sums = [row for row in asked if row.metric in summed]
    out |= {(row.metric, row.key): found.get((row.metric, row.key), 0) for row in sums}
    whole = metrics - FROM_HIDDEN_VIEWS - PER_FILE
    whole |= await _unsettled(fetch, user_id, sums, found, sat=bool(sittings))
    if whole:
        out = {where: part for where, part in out.items() if where[0] not in whole}
        params["views"] = json.dumps(_views(sittings))
        if not (walled or FROM_WALLS.isdisjoint(whole)):
            params["walls"] = await walls_of(fetch, params)
        for row in await _counted(fetch, day, sorted(whole), params):
            out[(row.metric, row.key)] = row.hidden
    return out


async def fresh_hidden(
    fetch: Fetch, user_id: str, day: date, stored: Iterable[DayRow], metrics: Iterable[str]
) -> Fresh:
    moved = frozenset(metrics) - NEVER_HIDDEN
    if not moved:
        return Fresh({}, {})
    counted = await count_day(fetch, user_id, day, moved & NO_SITTING)
    hidden = {(row.metric, row.key): row.hidden for row in counted}
    if sat := moved - NO_SITTING:
        hidden |= await _sat_hidden(fetch, user_id, day, stored, sat)
    shown: dict[str, dict[str, int] | None] = {}
    if work := moved & WORK:
        (one,) = await fetch(_HIDES_A_FILE, {"user": user_id})
        shown = {metric: {} if one["hides"] else None for metric in work}
    for row in counted:
        left = shown.get(row.metric)
        if left is not None:
            left[row.key] = row.whole - row.hidden
    return Fresh(hidden, shown)


async def resplit(
    fetch: Fetch,
    user_id: str,
    day: date,
    stored: Sequence[DayRow],
    metrics: Iterable[str] | None = None,
) -> list[DayRow]:
    again = {row.metric for row in stored} if metrics is None else metrics
    fresh = await fresh_hidden(fetch, user_id, day, stored, again)
    return _split_with(stored, fresh)


def _memo_of[T](
    memos: WeakKeyDictionary[Database, MarkedMemo[T]], database: Database
) -> MarkedMemo[T]:
    memo = memos.get(database)
    if memo is None:
        memo = memos[database] = MarkedMemo(kept=READ_SPLITS_KEPT)
    return memo


async def _read_marks(database: Database, user_id: str, stale: set[str], stamp: int) -> Marks:
    if not stale:
        return {}
    first, last = date.fromisoformat(min(stale)), date.fromisoformat(max(stale))
    return await _memo_of(_READ_MARKS, database).get(
        (user_id, first, last),
        str(stamp),
        lambda: hidden_marks(database.fetch_all, user_id, first, last),
    )


async def _read_split(
    database: Database,
    fetch: Fetch,
    user_id: str,
    day: date,
    stamp: int,
    stored: Sequence[DayRow],
    metrics: frozenset[str],
) -> list[DayRow]:
    fresh = await _memo_of(_READ_SPLITS, database).get(
        (user_id, day.isoformat(), metrics),
        str(stamp),
        lambda: fresh_hidden(fetch, user_id, day, stored, metrics),
    )
    return _split_with(stored, fresh)


def _split_with(stored: Sequence[DayRow], fresh: Fresh) -> list[DayRow]:
    out: list[DayRow] = []
    for row in stored:
        where = (row.metric, row.key)
        if row.metric not in fresh.shown:
            hidden = fresh.hidden.get(where, row.hidden)
        elif (left := fresh.shown[row.metric]) is None:
            hidden = fresh.hidden.get(where, 0)
        else:
            hidden = max(0, row.whole - left.get(row.key, 0))
        out.append(DayRow(row.day, row.metric, row.key, row.whole, min(hidden, row.whole)))
    return out


async def _split_now(
    database: Database,
    user_id: str,
    stamp: int,
    by_day: Mapping[str, list[DayRow]],
    stale: set[str],
    kept: Marks,
) -> list[DayRow]:
    marks = await _read_marks(database, user_id, stale, stamp)
    again: dict[str, frozenset[str]] = {}
    for day, rows_of_day in by_day.items():
        asked = frozenset(row.metric for row in rows_of_day)
        if day in stale:
            again[day] = moved(day, asked, kept, marks)
        elif kept.get((day, RULE), 0) < WORK_RULE:
            again[day] = asked & WORK
    split = [day_bounds(date.fromisoformat(day)) for day in sorted(again) if again[day]]
    fetch = days_together(database.fetch_all, split)
    out: list[DayRow] = []
    for day, rows_of_day in sorted(by_day.items()):
        if metrics := again.get(day):
            when = date.fromisoformat(day)
            out += await _read_split(database, fetch, user_id, when, stamp, rows_of_day, metrics)
        else:
            out += rows_of_day
    return out


async def rows(
    database: Database,
    user_id: str,
    day_from: date,
    day_to: date,
    metrics: Iterable[str],
    named: Named | None = None,
    *,
    now: float | None = None,
) -> Figures:
    asked = sorted(set(metrics))
    unknown = [metric for metric in asked if metric not in METRICS]
    if unknown:
        raise ValueError(f"not a metric: {', '.join(unknown)}")
    today = local_today(now)
    day_to = min(day_to, today)
    if day_to < day_from:
        return Figures((), (), ())
    stamp = await stamp_of(database, user_id)
    reached = await added_up_to(database, user_id)
    span: dict[str, object] = {
        "user": user_id,
        "from": day_from.isoformat(),
        "to": min(day_to, reached).isoformat() if reached is not None else "",
        "metrics": json.dumps([*asked, HIDDEN_MARK]),
    }
    if named is not None:
        span["stamp"] = stamp
        span["whole"] = json.dumps(sorted({*named.whole, HIDDEN_MARK}))
        span["named"] = json.dumps(sorted(named.figures))
    stored = await database.fetch_all(_STORED if named is None else _STORED_NAMED, span)
    by_day: dict[str, list[DayRow]] = {}
    stale: set[str] = set()
    kept: Marks = {}
    for row in stored:
        day = str(row["day"])
        if row["metric"] == HIDDEN_MARK:
            kept[(day, str(row["key"]))] = int(row["whole"])
            continue
        by_day.setdefault(day, []).append(
            DayRow(day, str(row["metric"]), str(row["key"]), int(row["whole"]), int(row["hidden"]))
        )
        if int(row["split_at"]) < stamp:
            stale.add(day)
    out = await _split_now(database, user_id, stamp, by_day, stale, kept)
    live: list[str] = []
    missing: list[str] = []
    for when in _days(day_from, day_to):
        if reached is not None and when <= reached:
            continue
        if (today - when).days < LIVE_DAYS:
            out.extend(await count_day(database.fetch_all, user_id, when, asked))
            live.append(when.isoformat())
        else:
            missing.append(when.isoformat())
    return Figures(tuple(out), tuple(live), tuple(missing))


async def today(
    database: Database,
    user_id: str,
    metrics: Iterable[str] = METRICS,
    *,
    now: float | None = None,
) -> list[DayRow]:
    return await count_day(database.fetch_all, user_id, local_today(now), metrics)


_FORGET_DAY = "DELETE FROM insight_days WHERE user_id = ? AND day = ?"
_WRITE_ROW = (
    "INSERT INTO insight_days (user_id, day, metric, key, whole, hidden, split_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)
_ADVANCE = (
    "INSERT INTO insight_progress (user_id, added_up_to) VALUES (?, ?)"
    " ON CONFLICT(user_id) DO UPDATE SET added_up_to = excluded.added_up_to"
)
_RESPLIT_ROW = (
    "UPDATE insight_days SET hidden = ?, split_at = ?"
    " WHERE user_id = ? AND day = ? AND metric = ? AND key = ?"
)
_MARK_DAY = (
    "INSERT INTO insight_days (user_id, day, metric, key, whole, hidden, split_at)"
    " VALUES (?, ?, 'hidden_mark', ?, ?, 0, ?)"
    " ON CONFLICT DO UPDATE SET whole = excluded.whole, split_at = excluded.split_at"
)
# quirk: SQLite passes over an index on a column written with a unary plus
_RESTAMP_DAY = (
    "UPDATE insight_days SET split_at = ? WHERE user_id = ? AND day = ? AND +split_at < ?"
)


async def write_day(
    connection: Connection, user_id: str, day: date, counted: Sequence[DayRow], stamp: int
) -> None:
    iso = day.isoformat()
    await connection.execute(_FORGET_DAY, (user_id, iso))
    await connection.executemany(
        _WRITE_ROW,
        [(user_id, iso, row.metric, row.key, row.whole, row.hidden, stamp) for row in counted],
    )
    await connection.execute(_ADVANCE, (user_id, iso))


_PAST_DIRTY = (
    "UPDATE insight_progress"
    " SET dirty_from = CASE WHEN :next <= added_up_to THEN :next END"
    " WHERE user_id = :user AND dirty_mark = :mark"
)


async def write_day_again(
    connection: Connection,
    user_id: str,
    day: date,
    counted: Sequence[DayRow],
    stamp: int,
    mark: int,
) -> None:
    iso = day.isoformat()
    await connection.execute(_FORGET_DAY, (user_id, iso))
    await connection.executemany(
        _WRITE_ROW,
        [(user_id, iso, row.metric, row.key, row.whole, row.hidden, stamp) for row in counted],
    )
    await connection.execute(
        _PAST_DIRTY,
        {"next": (day + timedelta(days=1)).isoformat(), "user": user_id, "mark": mark},
    )


async def start_progress(connection: Connection, user_id: str, day: date) -> None:
    await connection.execute(_ADVANCE, (user_id, day.isoformat()))


async def write_split(
    connection: Connection, user_id: str, day: date, split: Sequence[DayRow], stamp: int
) -> None:
    iso = day.isoformat()
    await connection.executemany(
        _RESPLIT_ROW,
        [
            (row.hidden, stamp, user_id, iso, row.metric, row.key)
            for row in split
            if row.metric != HIDDEN_MARK
        ],
    )
    await connection.executemany(
        _MARK_DAY,
        [(user_id, iso, row.key, row.whole, stamp) for row in split if row.metric == HIDDEN_MARK],
    )
    await connection.execute(_RESTAMP_DAY, (stamp, user_id, iso, stamp))


_WRITE_RECAP = (
    "INSERT INTO recaps (id, user_id, period, made_at, seen_at, body, metrics_version)"
    " VALUES (?, ?, ?, ?, NULL, ?, ?)"
    " ON CONFLICT(user_id, period) DO NOTHING"
)
_RECAP_OF_PERIOD = "SELECT * FROM recaps WHERE user_id = ? AND period = ?"
_RECAPS_OF = "SELECT * FROM recaps WHERE user_id = ? ORDER BY made_at DESC, id DESC"
_RECAP = "SELECT * FROM recaps WHERE user_id = ? AND id = ?"
_MARK_SEEN = "UPDATE recaps SET seen_at = ? WHERE user_id = ? AND id = ? AND seen_at IS NULL"
_LEAVE_OUT = "UPDATE recaps SET left_out = ? WHERE user_id = ? AND id = ?"


def _recap(row: Row) -> RecapRow:
    return RecapRow(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        period=str(row["period"]),
        made_at=int(row["made_at"]),
        seen_at=None if row["seen_at"] is None else int(row["seen_at"]),
        body=str(row["body"]),
        metrics_version=int(row["metrics_version"]),
        left_out=_ids(row["left_out"]),
    )


def _ids(stored: object) -> tuple[str, ...]:
    try:
        held = json.loads(str(stored))
    except ValueError:
        return ()
    return tuple(str(one) for one in held) if isinstance(held, list) else ()


async def write_recap(
    database: Database, user_id: str, period: str, body: str, *, made_at: int | None = None
) -> RecapRow:
    async with telling(database, Audience.of_user(user_id), About.MINE) as connection:
        await connection.execute(
            _WRITE_RECAP,
            (
                new_id(),
                user_id,
                period,
                int(time.time()) if made_at is None else made_at,
                body,
                METRICS_VERSION,
            ),
        )
        (row,) = await connection.execute_fetchall(_RECAP_OF_PERIOD, (user_id, period))
    return _recap(row)


_RECAPS_BEHIND = (
    "SELECT * FROM recaps WHERE user_id = ? AND metrics_version < ? ORDER BY made_at, id"
)
_REMAKE_RECAP = (
    "UPDATE recaps SET body = ?, made_at = ?, metrics_version = ?"
    " WHERE user_id = ? AND id = ? AND metrics_version < ?"
)


async def recaps_behind(database: Database, user_id: str) -> list[RecapRow]:
    return [
        _recap(row) for row in await database.fetch_all(_RECAPS_BEHIND, (user_id, METRICS_VERSION))
    ]


async def remake_recap(
    database: Database,
    user_id: str,
    recap_id: str,
    body: str,
    *,
    made_at: int | None = None,
    then: Callable[[Connection], Awaitable[object]] | None = None,
) -> bool:
    async with telling(database, Audience.of_user(user_id), About.MINE) as connection:
        cursor = await connection.execute(
            _REMAKE_RECAP,
            (
                body,
                int(time.time()) if made_at is None else made_at,
                METRICS_VERSION,
                user_id,
                recap_id,
                METRICS_VERSION,
            ),
        )
        if cursor.rowcount > 0 and then is not None:
            await then(connection)
        return cursor.rowcount > 0


async def recaps_of(database: Database, user_id: str) -> list[RecapRow]:
    return [_recap(row) for row in await database.fetch_all(_RECAPS_OF, (user_id,))]


async def recap(database: Database, user_id: str, recap_id: str) -> RecapRow | None:
    row = await database.fetch_one(_RECAP, (user_id, recap_id))
    return None if row is None else _recap(row)


async def mark_seen(
    database: Database, user_id: str, recap_id: str, *, at: int | None = None
) -> bool:
    async with database.write() as connection:
        cursor = await connection.execute(
            _MARK_SEEN, (int(time.time()) if at is None else at, user_id, recap_id)
        )
        if cursor.rowcount > 0:
            announce(Audience.of_user(user_id), About.MINE)
        return cursor.rowcount > 0


async def leave_out(database: Database, user_id: str, recap_id: str, ids: Sequence[str]) -> bool:
    async with telling(database, Audience.of_user(user_id), About.MINE) as connection:
        cursor = await connection.execute(
            _LEAVE_OUT, (json.dumps(sorted(set(ids))), user_id, recap_id)
        )
        return cursor.rowcount > 0
