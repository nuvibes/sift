# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hiding a file splits again only the days that count it: each day keeps a mark of the files it
counts that were not shown when its split was worked out, and a day whose mark stands keeps its
split."""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any, cast

import pytest

from sift.kernel.db import Database
from sift.slices.insights import rollup, store
from sift.slices.insights.metrics import DAY_PLAYS, METRICS, STATEMENTS
from sift.slices.insights.metrics_record import DECIDED, DECIDED_QUEUE
from sift.slices.insights.store import HIDDEN_MARK, DayRow
from sift.slices.insights.tests.conftest import DAY, World, at
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

MINUTE = 60_000
NEXT = DAY + timedelta(days=1)
LATER = at(12, day=DAY + timedelta(days=40))


async def _file_days(world: World, last: date = NEXT) -> None:
    """Add up every day from `DAY` to `last` the way the helper does."""
    stamp = await store.stamp_of(world.db, world.user)
    day = DAY
    while day <= last:
        counted = await store.add_up(world.db.fetch_all, world.user, day)
        async with world.db.write() as connection:
            await store.write_day(connection, world.user, day, counted, stamp)
        day += timedelta(days=1)


async def _hide(world: World, asset_id: str, hidden: bool = True) -> None:
    await world.set_hidden(asset_id, hidden)
    await world.bump_stamp()


class _Asked:
    """The database, keeping the statements asked of it."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.asked: list[str] = []
        self.bound: list[Any] = []

    async def fetch_one(self, sql: Any, params: Any = ()) -> Any:
        return await self.db.fetch_one(sql, params)

    async def fetch_all(self, sql: Any, params: Any = ()) -> Any:
        self.asked.append(sql)
        self.bound.append(params)
        return await self.db.fetch_all(sql, params)


async def _read(
    asked: _Asked | Counted, world: World, metrics: Sequence[str], last: date = NEXT
) -> dict[tuple[str, str], int]:
    found = await store.rows(cast(Database, asked), world.user, DAY, last, metrics, now=LATER)
    return {(row.day, row.metric): row.hidden for row in found.rows}


async def _opinion(world: World, asset_id: str, when: int) -> None:
    await world.run(
        "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
        " VALUES (?, ?, 'asset', ?, 'rating', NULL, 4, ?)",
        (world._id("o"), world.user, asset_id, when),
    )


async def _download(world: World, asset_id: str, when: int) -> None:
    await world.run(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at, finished_at,"
        " requested_by) VALUES (?, 'https://example.test/one', 'one', 'done', ?, ?, ?, ?)",
        (world._id("d"), asset_id, when, when, world.user),
    )


async def _filed(world: World, asset_id: str, when: int) -> None:
    decision = world._id("w")
    await world.run(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
        " verb, actor_kind, actor_id) VALUES (?, 'ledger', ?, 't', '', '{}', ?, 'filed', 'user', ?)",
        (decision, world.user, when, world.user),
    )
    await world.run(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'asset', ?)",
        (decision, asset_id),
    )


async def test_only_the_day_a_hidden_file_was_viewed_is_counted_again(world: World) -> None:
    first, second = await world.add_file("video"), await world.add_file("video")
    await world.sit(first, at(10), MINUTE)
    await world.sit(second, at(10, day=NEXT), MINUTE)
    await _file_days(world)
    await _hide(world, first)
    asked = _Asked(world.db)
    assert await _read(asked, world, ["viewed_ms"]) == {
        (DAY.isoformat(), "viewed_ms"): MINUTE,
        (NEXT.isoformat(), "viewed_ms"): 0,
    }
    assert asked.asked.count(DAY_PLAYS) == 1
    # Shown again, both days are as they were filed.
    await _hide(world, first, hidden=False)
    asked = _Asked(world.db)
    assert set((await _read(asked, world, ["viewed_ms"])).values()) == {0}
    assert asked.asked.count(DAY_PLAYS) == 0
    assert asked.asked.count(store._NOT_SHOWN) == 1


@pytest.mark.parametrize(
    ("touch", "metric"),
    [
        (_opinion, "rated"),
        (_download, "downloads"),
        (_filed, "files_filed"),
    ],
)
async def test_a_file_a_day_counts_without_a_sitting_is_marked_too(
    world: World, touch: Any, metric: str
) -> None:
    clip = await world.add_file("video")
    await touch(world, clip, at(10, day=NEXT))
    await _file_days(world)
    await _hide(world, clip)
    read = await _read(_Asked(world.db), world, [metric])
    assert read == {(NEXT.isoformat(), metric): 1}


async def test_a_file_opened_the_next_day_moves_only_the_latest_finish(world: World) -> None:
    evening, after = await world.add_file("video"), await world.add_file("video")
    await world.sit(evening, at(23, 50), MINUTE)
    await world.sit(after, at(0, 5, day=NEXT), 5 * MINUTE)
    await _file_days(world, DAY)
    await _hide(world, after)
    asked = _Asked(world.db)
    read = await _read(asked, world, ["viewed_ms", "latest_finish"], DAY)
    assert read == {(DAY.isoformat(), "viewed_ms"): 0, (DAY.isoformat(), "latest_finish"): 19}
    assert STATEMENTS["latest_finish"] in asked.asked
    assert STATEMENTS["viewed_ms"] not in asked.asked


async def test_a_sitting_past_midnight_marks_both_its_days(world: World) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(23, 50), 25 * MINUTE)
    await _file_days(world)
    await _hide(world, clip)
    assert await _read(_Asked(world.db), world, ["viewed_ms"]) == {
        (DAY.isoformat(), "viewed_ms"): 10 * MINUTE,
        (NEXT.isoformat(), "viewed_ms"): 15 * MINUTE,
    }


async def test_a_file_only_imported_that_day_counts_in_its_figure_and_no_other(
    world: World,
) -> None:
    viewed, imported = await world.add_file("video"), await world.add_file("video")
    await world.sit(viewed, at(10), MINUTE)
    await _file_days(world, DAY)
    await _hide(world, imported)
    asked = _Asked(world.db)
    read = await _read(asked, world, ["viewed_ms", "files_added"], DAY)
    assert read == {(DAY.isoformat(), "viewed_ms"): 0, (DAY.isoformat(), "files_added"): 1}
    assert DAY_PLAYS not in asked.asked


async def test_a_day_filed_without_its_marks_is_counted_again(world: World) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(10), MINUTE)
    await _file_days(world, DAY)
    await world.run("DELETE FROM insight_days WHERE metric = ?", (HIDDEN_MARK,))
    await world.bump_stamp()
    asked = _Asked(world.db)
    await _read(asked, world, ["viewed_ms"], DAY)
    assert asked.asked.count(DAY_PLAYS) == 1


async def test_a_file_hidden_while_its_day_is_counted_leaves_a_mark_that_does_not_stand(
    world: World,
) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(10), MINUTE)
    hidden = False

    async def fetch(sql: Any, params: Any = ()) -> Any:
        nonlocal hidden
        if sql == STATEMENTS["viewed_ms"] and not hidden:
            hidden = True
            await world.set_hidden(clip, True)
        return await world.db.fetch_all(sql, params)

    counted = await store.add_up(fetch, world.user, DAY)
    async with world.db.write() as connection:
        await store.write_day(connection, world.user, DAY, counted, 0)
    await world.bump_stamp()
    assert await _read(_Asked(world.db), world, ["viewed_ms"], DAY) == {
        (DAY.isoformat(), "viewed_ms"): MINUTE
    }


async def test_a_day_with_nothing_in_it_is_filed_without_marks(world: World) -> None:
    assert await store.add_up(world.db.fetch_all, world.user, DAY) == []


async def test_a_hide_costs_the_days_it_touched(world: World) -> None:
    """Twelve days of sittings and one file of one day hidden: under a third of the steps of
    counting every day again."""
    days = [DAY + timedelta(days=n) for n in range(12)]
    clips = [await world.add_file("video") for _ in days]
    for clip, day in zip(clips, days, strict=True):
        for minute in range(0, 60, 3):
            await world.sit(clip, at(10, minute, day), MINUTE)
    await _file_days(world, days[-1])
    asked = ["viewed_ms", "viewed_ms:kind", "viewed_ms:hour", "sittings", "sittings:file"]
    await _hide(world, clips[5])
    one = Counted(world.db.path)
    read = await _read(one, world, asked, days[-1])
    assert {day for (day, _), hidden in read.items() if hidden} == {days[5].isoformat()}
    await world.run("DELETE FROM insight_days WHERE metric = ?", (HIDDEN_MARK,))
    assert await _read(_Asked(world.db), world, asked, days[-1]) == read
    every = Counted(world.db.path)
    for day in days:
        await store.count_day(every.fetch_all, world.user, day, asked)
    assert one.steps * 3 < every.steps


@pytest.mark.parametrize("seed", range(4))
async def test_every_figure_reads_as_if_every_day_were_counted_again(
    world: World, seed: int
) -> None:
    """Files hidden and shown at random over days of sittings, walls, opinions, downloads and
    filings, a person hidden and a file deleted among them: every hidden part is the one the whole
    day counted again gives, and the helper writes the same down."""
    draw = random.Random(seed)
    days = [DAY + timedelta(days=n) for n in range(5)]
    files = [await world.add_file(draw.choice(("video", "image"))) for _ in range(14)]
    for one in files[:3]:
        await world.person_on(one, "p-1")
    for n, day in enumerate(days):
        await world.wall(f"s-{n}", at(21, day=day), None)
        for _ in range(8):
            wall = draw.random() < 0.3
            await world.sit(
                draw.choice(files),
                at(23 if wall else draw.randrange(24), draw.randrange(60), day),
                draw.choice((2_000, MINUTE, 40 * MINUTE)),
                screen="theater" if wall else "panel",
                theater_session=f"s-{n}" if wall else None,
            )
        for touch in (_opinion, _download, _filed):
            await touch(world, draw.choice(files), at(draw.randrange(24), day=day))
    await _file_days(world, days[-1])

    async def stored() -> list[DayRow]:
        return [
            DayRow(*(row[name] for name in ("day", "metric", "key", "whole", "hidden")))
            for row in await world.db.fetch_all(
                "SELECT * FROM insight_days WHERE metric <> ? ORDER BY day, metric, key",
                (HIDDEN_MARK,),
            )
        ]

    async def whole_days() -> list[DayRow]:
        kept = await stored()
        return [
            row
            for day in days
            for row in await store.resplit(
                world.db.fetch_all, world.user, day, [r for r in kept if r.day == day.isoformat()]
            )
        ]

    concealed: set[str] = set()
    for turn in range(8):
        if turn == 4:
            await world.hide_person("p-1", True)
            await world.bump_stamp()
        elif turn == 6:
            # A day's stored rows decide what a gone file was, so the helper settles them first.
            while await rollup.split_stale_days(world.db):
                pass
            assert await stored() == await whole_days()
            await world.run("DELETE FROM assets WHERE id = ?", (files.pop(),))
            await world.bump_stamp()
        else:
            one = draw.choice(files)
            concealed ^= {one}
            await _hide(world, one, one in concealed)
        read = await store.rows(world.db, world.user, DAY, days[-1], METRICS, now=LATER)
        assert sorted(read.rows, key=lambda r: (r.day, r.metric, r.key)) == await whole_days()
    while await rollup.split_stale_days(world.db):
        pass
    assert await stored() == await whole_days()


async def _marks(world: World) -> dict[tuple[str, str], int]:
    return {
        (str(row["day"]), str(row["key"])): int(row["whole"])
        for row in await world.db.fetch_all(
            "SELECT day, key, whole FROM insight_days WHERE metric = ?", (HIDDEN_MARK,)
        )
    }


async def _stale_days(world: World) -> set[str]:
    return {
        str(row["day"])
        for row in await world.db.fetch_all(
            "SELECT d.day AS day FROM insight_days d JOIN users u ON u.id = d.user_id"
            " WHERE d.split_at < u.cache_stamp"
        )
    }


async def test_the_helper_settles_every_day_nothing_moved_in_together(world: World) -> None:
    days = [DAY + timedelta(days=n) for n in range(4)]
    clips = [await world.add_file("video") for _ in days]
    for clip, day in zip(clips, days, strict=True):
        await world.sit(clip, at(10, day=day), MINUTE)
    await _file_days(world, days[-1])
    before = await _marks(world)
    await _hide(world, clips[2])

    # The first day imported every file, so its files added move and nothing else of it does. The
    # day before the hidden file's has it among the files its evening could run on into.
    assert await rollup.split_stale_days(world.db) is True
    moved = {day.isoformat() for day in days[1:3]}
    assert await _stale_days(world) == moved
    assert await _marks(world) == before
    row = await world.db.fetch_one("SELECT hidden FROM insight_days WHERE metric = 'files_added'")
    assert row is not None and row["hidden"] == 1

    assert await rollup.split_stale_days(world.db) is True
    assert await _stale_days(world) == {days[2].isoformat()}
    assert await rollup.split_stale_days(world.db) is True
    assert await _stale_days(world) == set()
    assert {key for key, mark in (await _marks(world)).items() if before[key] != mark} == {
        (days[1].isoformat(), store.RAN_ON),
        (days[2].isoformat(), ""),
    }
    assert await rollup.split_stale_days(world.db) is False


async def test_a_settling_write_is_bounded_by_its_rows(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = await world.add_file("video")
    for n in range(3):
        await world.sit(clip, at(10, day=DAY + timedelta(days=n)), MINUTE)
    await _file_days(world, DAY + timedelta(days=2))
    await world.bump_stamp()
    monkeypatch.setattr(rollup, "SETTLED_ROWS", 1)
    left = []
    while await rollup.split_stale_days(world.db):
        left.append(len(await _stale_days(world)))
    assert left == [2, 1, 0]


async def test_the_helper_gives_an_older_day_its_marks_once(world: World) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(10), MINUTE)
    await world.sit(clip, at(10, day=NEXT), MINUTE)
    await _file_days(world)
    marks = await _marks(world)
    await world.run("DELETE FROM insight_days WHERE metric = ?", (HIDDEN_MARK,))
    await world.run("UPDATE insight_days SET hidden = 9 WHERE metric = 'viewed_ms'")
    await world.run("DELETE FROM insight_progress")
    asked: list[bool] = []
    stop = asyncio.Event()
    looked = 0
    found_one = rollup.mark_one_day

    async def looking(database: Database) -> bool:
        nonlocal looked
        looked += 1
        return await found_one(database)

    async def waiting() -> bool:
        asked.append(True)
        if len(asked) == 6:
            stop.set()
        return False

    async def nothing(*_: Any, **__: Any) -> bool:
        return False

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rollup, "mark_one_day", looking)
        patch.setattr(rollup, "add_up_one_day", nothing)
        await rollup.keep_the_days_added_up(
            world.db, stop, somebody_waiting=waiting, interval=0.01, catch_up=0.01
        )
    assert await _marks(world) == marks
    rows = await world.db.fetch_all("SELECT hidden FROM insight_days WHERE metric = 'viewed_ms'")
    assert [row["hidden"] for row in rows] == [0, 0]
    # Two days marked, the third look finds none, and no turn after it looks again.
    assert looked == 3


async def test_the_decisions_of_every_day_are_read_once(world: World) -> None:
    """A decision on each of six days, about two files in turn: hiding one leaves its days'
    decisions out, day by day, from one read of them all."""
    days = [DAY + timedelta(days=n) for n in range(6)]
    kept, private = await world.add_file("image"), await world.add_file("image")
    for n, day in enumerate(days):
        await _filed(world, (kept, private)[n % 2], at(11, day=day))
    await world.run("UPDATE workbench_decisions SET queue = 'shoots', verb = 'decided'")
    await _file_days(world, days[-1])
    await _hide(world, private)
    await _file_days(world, days[2])
    await world.run("UPDATE insight_progress SET added_up_to = ?", (days[-1].isoformat(),))
    asked = _Asked(world.db)
    read = await _read(asked, world, ["decided", "decided:queue"], days[-1])
    assert read == {
        (day.isoformat(), metric): n % 2
        for n, day in enumerate(days)
        for metric in ("decided", "decided:queue")
    }
    assert [asked.asked.count(one) for one in (DECIDED, DECIDED_QUEUE)] == [1, 1]
    # A day split since the hide is not asked about again.
    assert [len(json.loads(p["days"])) for p in asked.bound if "days" in p] == [3, 3]


async def test_the_files_that_arrived_on_every_day_are_read_once(world: World) -> None:
    """A file on each of six days, one of them hidden since: its day alone counts one hidden, from
    one read of them all."""
    days = [DAY + timedelta(days=n) for n in range(6)]
    files = [await world.add_file("image") for _ in days]
    for file, day in zip(files, days, strict=True):
        await world.run("UPDATE assets SET added_at = ? WHERE id = ?", (at(9, day=day), file))
    await _file_days(world, days[-1])
    await _hide(world, files[4])
    asked = _Asked(world.db)
    read = await _read(asked, world, ["files_added", "files_added:site"], days[-1])
    assert read == {(day.isoformat(), "files_added"): int(n == 4) for n, day in enumerate(days)}
    assert sum("ix_assets_added_id" in sql for sql in asked.asked) == 1


async def test_a_reader_of_named_figures_is_given_no_other_of_a_day_that_stands(
    world: World,
) -> None:
    """A day whose split is behind gives every row, since they are split again together."""
    file = await world.add_file("image")
    for person in ("p-one", "p-two"):
        await world.person_on(file, person)
    await world.set_hidden(file, False)
    for day in (DAY, NEXT):
        await world.sit(file, at(10, day=day), MINUTE)
    await _file_days(world)
    metrics = ("viewed_ms:person", "sittings")
    named = store.Named({("viewed_ms:person", "p-one")}, {"sittings"})

    async def keys() -> list[tuple[str, str, int]]:
        found = await store.rows(world.db, world.user, DAY, NEXT, metrics, named, now=LATER)
        return sorted((row.day[-2:], row.key, row.hidden) for row in found.rows)

    first, second = DAY.isoformat()[-2:], NEXT.isoformat()[-2:]
    assert await keys() == [
        (first, "", 0),
        (first, "p-one", 0),
        (second, "", 0),
        (second, "p-one", 0),
    ]
    await _hide(world, file)
    assert await keys() == sorted(
        (day, key, part)
        for day in (first, second)
        for key, part in (("", 1), ("p-one", MINUTE), ("p-two", MINUTE))
    )
