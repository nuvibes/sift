# SPDX-License-Identifier: AGPL-3.0-or-later
"""A day whose files moved in or out of Hidden is split again from the views of its hidden files
alone, and reads exactly as if the whole day were counted again."""

from __future__ import annotations

import random
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest

from sift.slices.insights import metrics as m
from sift.slices.insights import rollup, store
from sift.slices.insights.metrics_viewing import DAY_WALLS
from sift.slices.insights.store import HIDDEN_MARK, DayRow, day_bounds
from sift.slices.insights.tests.conftest import DAY, World, at
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

MINUTE = 60_000
DAYS = [DAY + timedelta(days=n) for n in range(6)]
SAT = sorted(m.METRICS - m.NO_SITTING)


async def _file_days(world: World) -> None:
    stamp = await store.stamp_of(world.db, world.user)
    for day in DAYS:
        counted = await store.add_up(world.db.fetch_all, world.user, day)
        async with world.db.write() as connection:
            await store.write_day(connection, world.user, day, counted, stamp)


async def _kept(world: World) -> list[DayRow]:
    return [
        DayRow(*(row[name] for name in ("day", "metric", "key", "whole", "hidden")))
        for row in await world.db.fetch_all(
            "SELECT * FROM insight_days WHERE metric <> ? AND user_id = ?",
            (HIDDEN_MARK, world.user),
        )
    ]


async def _counted_whole(world: World, stored: Sequence[DayRow]) -> list[DayRow]:
    """The stored rows with the hidden part every statement gives over the whole of its day; one
    with no answer keeps its own. A day's first and last file are hidden as their files are."""
    out: list[DayRow] = []
    for day in DAYS:
        counted = {
            (row.metric, row.key): row.hidden
            for row in await store.count_day(world.db.fetch_all, world.user, day, SAT)
        }
        for row in stored:
            if row.day != day.isoformat():
                continue
            part = counted.get((row.metric, row.key), row.hidden)
            if row.metric in ("first_file", "last_file"):
                gone = await store.hidden_files(world.db.fetch_all, world.user, day, [row.key])
                part = row.whole if gone else 0
            out.append(DayRow(row.day, row.metric, row.key, row.whole, min(part, row.whole)))
    return out


async def _split_again(world: World, stored: Sequence[DayRow]) -> list[DayRow]:
    out: list[DayRow] = []
    for day in DAYS:
        of_day = [row for row in stored if row.day == day.isoformat()]
        out += await store.resplit(world.db.fetch_all, world.user, day, of_day)
    return out


def _by_where(rows: Sequence[DayRow]) -> dict[tuple[str, str, str], int]:
    return {(row.day, row.metric, row.key): row.hidden for row in rows}


async def _link(world: World, kind: str, thing: str, asset_id: str) -> None:
    if kind == "tag":
        await world.run(
            "INSERT OR IGNORE INTO tags (id, name, created_at) VALUES (?, ?, 1)", (thing, thing)
        )
        await world.run(
            "INSERT INTO asset_tags (asset_id, tag_id, decided_at) VALUES (?, ?, 1)",
            (asset_id, thing),
        )
    else:
        await world.person_on(asset_id, thing)


async def _hide_thing(world: World, kind: str, thing: str, hidden: bool) -> None:
    if kind == "person":
        await world.hide_person(thing, hidden)
    else:
        await world.run(
            "INSERT INTO tag_user_state (tag_id, user_id, hidden, updated_at) VALUES (?, ?, ?, 1)"
            " ON CONFLICT DO UPDATE SET hidden = excluded.hidden",
            (thing, world.user, int(hidden)),
        )


async def _busy_days(world: World, draw: random.Random) -> list[str]:
    """Six days of sittings in and out of Theater, some past midnight, some too short to be a view,
    over files of two people and two tags."""
    files = [await world.add_file(draw.choice(("video", "image"))) for _ in range(16)]
    for n, one in enumerate(files):
        await _link(world, "person", f"p-{n % 3}", one)
        await _link(world, "tag", f"t-{n % 2}", one)
    for n, day in enumerate(DAYS):
        for side in ("a", "b"):
            await world.wall(f"s-{n}-{side}", at(21, day=day), None, f"layout-{side}")
        for _ in range(14):
            wall = draw.choice(("a", "b", None, None, None))
            await world.sit(
                draw.choice(files),
                at(23 if wall else draw.randrange(24), draw.randrange(60), day),
                draw.choice((0, 900, 2_000, MINUTE, 40 * MINUTE)),
                screen="theater" if wall else "panel",
                theater_session=f"s-{n}-{wall}" if wall else None,
            )
    return files


@pytest.mark.parametrize("seed", range(6))
async def test_a_hide_reads_as_if_every_day_were_counted_whole(world: World, seed: int) -> None:
    """A file, a folder's files, a person with their files and one without, a tag, all of it
    hidden and shown again, a link taken away and a file deleted, the split written down between
    some of them."""
    draw = random.Random(seed)
    files = await _busy_days(world, draw)
    await _file_days(world)
    stored = await _kept(world)

    async def conceal(some: Sequence[str], hidden: bool) -> None:
        for one in some:
            await world.set_hidden(one, hidden)

    one, folder, theirs = draw.choice(files), draw.sample(files, 6), files[0::3]
    steps: list[Any] = [
        lambda: conceal([one], True),
        lambda: conceal(folder, True),
        lambda: conceal([one], False),
        lambda: _hide_thing(world, "person", "p-0", True),
        lambda: conceal(theirs, True),
        lambda: _hide_thing(world, "tag", "t-1", True),
        lambda: conceal(files, True),
        lambda: world.run("DELETE FROM asset_people WHERE person_id = 'p-1'"),
        lambda: conceal(files[2:], False),
        lambda: _hide_thing(world, "person", "p-0", False),
        lambda: world.run("DELETE FROM assets WHERE id = ?", (files[1],)),
        lambda: conceal(files[:1], False),
    ]
    moved = 0
    for step in steps:
        await step()
        again = await _split_again(world, stored)
        want = await _counted_whole(world, stored)
        assert {k: v for k, v in _by_where(again).items() if k[1] in SAT} == {
            k: v for k, v in _by_where(want).items() if k[1] in SAT
        }
        moved += again != stored
        if draw.random() < 0.6:
            stored = again
    assert moved > 5


async def test_a_day_read_again_costs_its_hidden_files_and_not_its_views(world: World) -> None:
    """Six hundred views and one of them hidden, then none: every figure from under a quarter of
    the steps of the whole day counted."""
    clips = [await world.add_file("video") for _ in range(20)]
    for n in range(600):
        await world.sit(clips[n % 19], at(9) + n * 30, 30_000)
    await world.sit(clips[19], at(20), MINUTE)
    await _file_days(world)
    stored = [row for row in await _kept(world) if row.day == DAY.isoformat()]
    asked = sorted(m.FROM_HIDDEN_VIEWS | m.PER_FILE)
    for hidden in (True, False):
        await world.set_hidden(clips[19], hidden)
        whole, again = Counted(world.db.path), Counted(world.db.path)
        await store.count_day(whole.fetch_all, world.user, DAY, asked)
        stored = await store.resplit(again.fetch_all, world.user, DAY, stored, asked)
        assert again.steps * 4 < whole.steps
        assert not (hidden and DAY_WALLS in again.texts)
    assert all(row.hidden == 0 for row in stored)


async def test_a_later_file_of_the_day_hidden_afterwards_is_not_its_first_shown_one(
    world: World,
) -> None:
    """The day's first file is in Hidden as the day is filed, so the first shown one is kept beside
    it; hidden as well since, that one's row is hidden with it."""
    first, second, third = [await world.add_file("video") for _ in range(3)]
    for hour, one in ((9, first), (10, second), (11, third)):
        await world.sit(one, at(hour), MINUTE)
    await world.set_hidden(first, True)
    await _file_days(world)
    await world.set_hidden(second, True)
    await world.bump_stamp()
    later = at(12, day=DAY + timedelta(days=40))
    read = await store.rows(world.db, world.user, DAY, DAY, ["first_file"], now=later)
    assert {row.key: row.shown(locked=True) for row in read.rows} == {first: 0, second: 0}


async def test_a_day_the_rule_before_split_wrong_is_split_again_by_the_helper(world: World) -> None:
    """The rule before left the later-hidden file's row shown beside a mark that stands, so nothing
    reads the day as moved: the helper splits it once more and writes the rule it used."""
    first, second, third = [await world.add_file("video") for _ in range(3)]
    for hour, one in ((9, first), (10, second), (11, third)):
        await world.sit(one, at(hour), MINUTE)
    await world.set_hidden(first, True)
    await _file_days(world)
    await world.set_hidden(second, True)
    await world.bump_stamp()
    while await rollup.split_stale_days(world.db):
        pass
    await world.run(
        "UPDATE insight_days SET hidden = 0 WHERE metric = 'first_file' AND key = ?", (second,)
    )
    await world.run(
        "UPDATE insight_days SET whole = 2 WHERE metric = ? AND key = ?", (HIDDEN_MARK, store.RULE)
    )
    assert not await rollup.split_stale_days(world.db)
    assert await rollup.mark_one_day(world.db) is True
    assert await rollup.mark_one_day(world.db) is False
    kept = {row.key: row for row in await _kept(world) if row.metric == "first_file"}
    assert kept[second].hidden == kept[second].whole
    later = at(12, day=DAY + timedelta(days=40))
    read = await store.rows(world.db, world.user, DAY, DAY, ["first_file"], now=later)
    assert {row.key: row.shown(locked=True) for row in read.rows} == {first: 0, second: 0}


async def test_a_person_taken_off_a_hidden_file_since_keeps_their_time_hidden(world: World) -> None:
    clip = await world.add_file("video")
    await world.person_on(clip, "p-1")
    await world.sit(clip, at(10), MINUTE)
    await world.set_hidden(clip, True)
    await _file_days(world)
    await world.run("DELETE FROM asset_people")
    stored = [row for row in await _kept(world) if row.metric == "viewed_ms:person"]
    for hidden in (True, False):
        await world.set_hidden(clip, hidden)
        again = await store.resplit(world.db.fetch_all, world.user, DAY, stored)
        assert [(row.key, row.shown(locked=True)) for row in again] == [("p-1", 0)]


async def test_a_day_whose_sittings_were_cleared_keeps_what_was_hidden_of_it(world: World) -> None:
    clip = await world.add_file("video")
    await world.sit(clip, at(10), MINUTE)
    await world.set_hidden(clip, True)
    await _file_days(world)
    await world.run("DELETE FROM plays")
    stored = [row for row in await _kept(world) if row.metric in ("viewed_ms", "sittings:file")]
    again = await store.resplit(world.db.fetch_all, world.user, DAY, stored)
    assert sorted((row.metric, row.shown(locked=True)) for row in again) == [
        ("sittings:file", 0),
        ("viewed_ms", 0),
    ]


async def _wall(world: World, cells: Sequence[tuple[str, int, int]]) -> tuple[Counted, int, int]:
    """One wall of cells (file, start, ms), filed with nothing hidden: what the split asked once
    the first cell's file is hidden, and the wall's time and hidden part."""
    await world.wall("s-1", cells[0][1], None)
    for file, start, ms in cells:
        await world.sit(file, start, ms, screen="theater", theater_session="s-1")
    await _file_days(world)
    await world.set_hidden(cells[0][0], True)
    stored = [row for row in await _kept(world) if row.day == DAY.isoformat()]
    counted = Counted(world.db.path)
    split = await store.resplit(counted.fetch_all, world.user, DAY, stored, ["viewed_ms"])
    ((whole, hidden),) = [(row.whole, row.hidden) for row in split if row.metric == "viewed_ms"]
    return counted, whole, hidden


async def test_a_wall_a_shown_file_played_on_is_not_read(world: World) -> None:
    hidden, shown = await world.add_file("video"), await world.add_file("video")
    counted, _, part = await _wall(
        world, [(hidden, at(21), 5 * MINUTE), (shown, at(21, 1), MINUTE)]
    )
    assert part == 0
    assert DAY_WALLS not in counted.texts


async def test_a_wall_whose_shown_file_played_the_day_before_is_hidden(world: World) -> None:
    """The shown cell ran out before midnight, so what is left of the wall this day is hidden; one
    that never played counts for nothing either."""
    hidden, shown = await world.add_file("video"), await world.add_file("video")
    start, _ = day_bounds(DAY)
    cells = [
        (hidden, start - 60, 3 * MINUTE),
        (shown, start - 60, MINUTE),
        (shown, start + 30, 0),
    ]
    counted, whole, part = await _wall(world, cells)
    assert (whole, part) == (2 * MINUTE, 2 * MINUTE)
    assert DAY_WALLS in counted.texts


def test_which_figures_the_hidden_views_give() -> None:
    """A figure held to them reads the day's views; those keyed by a thing a User can hide are the
    ones that ask whether they have."""
    texts = {name: str(one) for name, one in m.STATEMENTS.items()}
    assert {name for name in m.FROM_HIDDEN_VIEWS if ":views" not in texts[name]} == set()
    assert m.FROM_WALLS | m.KEYED_BY_SITTINGS | m.BY_HIDEABLE_THING <= m.FROM_HIDDEN_VIEWS
    assert not m.FROM_HIDDEN_VIEWS & (m.PER_FILE | m.NO_SITTING | m.NEVER_HIDDEN)
    asks = {name for name, text in texts.items() if "_user_state h" in text and ":views" in text}
    assert asks == m.BY_HIDEABLE_THING
