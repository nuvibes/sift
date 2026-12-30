# SPDX-License-Identifier: AGPL-3.0-or-later
"""The three tables, and that every row about a User goes when the User does."""

from __future__ import annotations

import pytest
from structlog.testing import capture_logs

from sift.kernel.access import gone_from_hidden
from sift.kernel.db import registered_components
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.insights import metrics, schema, store
from sift.slices.insights.store import DayRow
from sift.slices.insights.tests.conftest import DAY, World

pytestmark = pytest.mark.integration


def test_the_component_is_registered_after_the_users() -> None:
    component = registered_components()[schema.COMPONENT]
    assert component.version == schema.VERSION and "identity" in component.depends_on


async def test_a_user_removed_takes_every_insights_row_with_them(world: World) -> None:
    async with world.db.write() as connection:
        await store.write_day(
            connection, world.user, DAY, [DayRow(DAY.isoformat(), "sittings", "", 3, 1)], 0
        )
    await store.write_recap(world.db, world.user, "week:2026-W11", "[]")
    await world.run("DELETE FROM users WHERE id = ?", (world.user,))
    left = await world.db.fetch_all(
        "SELECT (SELECT COUNT(*) FROM insight_days) + (SELECT COUNT(*) FROM insight_progress)"
        " + (SELECT COUNT(*) FROM recaps) AS n"
    )
    assert left[0]["n"] == 0


async def test_a_database_already_at_this_version_is_left_as_it_is(world: World) -> None:
    async with world.db.write() as connection:
        await store.start_progress(connection, world.user, DAY)
        await schema.initialize(connection, schema.VERSION)
    assert await store.added_up_to(world.db, world.user) == DAY


async def test_version_three_adds_every_day_up_again(world: World) -> None:
    """Version 3 keyed `sittings:file` by kind, so a library from before forgets how far each User
    was added up and the helper counts every day again from the first."""
    async with world.db.write() as connection:
        await store.start_progress(connection, world.user, DAY)
        await schema.initialize(connection, 2)
    assert await store.added_up_to(world.db, world.user) is None


async def test_version_four_adds_every_day_up_again(world: World) -> None:
    """Version 4 shares a sitting's time between the hours it ran through and counts the files
    rated each day, so every day is counted again by the audited statements."""
    async with world.db.write() as connection:
        await store.start_progress(connection, world.user, DAY)
        await schema.initialize(connection, 3)
    assert await store.added_up_to(world.db, world.user) is None


async def test_version_five_adds_every_day_up_again(world: World) -> None:
    """Version 5 adds the time spent on each song's files (`viewed_ms:song`), a figure every day
    can hold, so every day is counted again with it."""
    async with world.db.write() as connection:
        await store.start_progress(connection, world.user, DAY)
        await schema.initialize(connection, 4)
    assert await store.added_up_to(world.db, world.user) is None


async def test_version_seven_adds_every_day_up_again_and_dates_the_recaps_before_it(
    world: World,
) -> None:
    """Version 7 corrects the statements: every day is counted again, and a recap made before it
    says so (`metrics_version` 6), so it can be made again once and only once."""
    made = await store.write_recap(world.db, world.user, "week:2026-W11", "[]")
    assert made.metrics_version == metrics.METRICS_VERSION
    await world.run("UPDATE recaps SET metrics_version = 0")
    async with world.db.write() as connection:
        await store.start_progress(connection, world.user, DAY)
        await schema.initialize(connection, 6)
    assert await store.added_up_to(world.db, world.user) is None
    (behind,) = await store.recaps_behind(world.db, world.user)
    assert behind.metrics_version == 6
    assert await store.remake_recap(world.db, world.user, behind.id, "[1]")
    assert not await store.remake_recap(world.db, world.user, behind.id, "[2]")
    again = await store.recap(world.db, world.user, behind.id)
    assert again is not None and (again.body, again.metrics_version) == (
        "[1]",
        metrics.METRICS_VERSION,
    )
    assert await store.recaps_behind(world.db, world.user) == []


async def _departure(world: World, asset_id: str) -> tuple[int, list[str]]:
    (row,) = await world.db.fetch_all(
        "SELECT viewers_known FROM file_departures WHERE asset_id = ?", (asset_id,)
    )
    seen = await world.db.fetch_all(
        "SELECT user_id FROM file_departure_viewers WHERE asset_id = ?", (asset_id,)
    )
    return int(row["viewers_known"]), [str(one["user_id"]) for one in seen]


async def test_a_departure_never_claims_viewers_it_could_not_read(world: World) -> None:
    """SQLite runs a delete's triggers newest first, and the verdict's own trigger takes the file's
    verdict rows away. Made newer than the departure's (as a later verdict step does), it runs
    first: the departure then says its viewers are unknown and counts for an admin, rather than
    keeping nobody. The version 7 step makes the departure's trigger the newer again, and marks
    the departures kept with nobody as unknown."""
    first = await world.add_file("video")
    second = await world.add_file("video")
    (made,) = await world.db.fetch_all(
        "SELECT sql FROM sqlite_master WHERE name = 'vis_assets_delete_before'"
    )
    await world.run("DROP TRIGGER vis_assets_delete_before")
    await world.run(str(made["sql"]))
    await world.run("DELETE FROM assets WHERE id = ?", (first,))
    assert await _departure(world, first) == (0, [])
    (ended,) = await world.db.fetch_all(
        "SELECT ended_at FROM file_departures WHERE asset_id = ?", (first,)
    )
    params = {"user": world.user, "start": ended["ended_at"], "end": ended["ended_at"] + 1}
    (removed,) = await metrics.rows_of("files_removed", world.db.fetch_all, params)
    assert removed["whole"] == 1
    await world.run("UPDATE file_departures SET viewers_known = 1 WHERE asset_id = ?", (first,))
    async with world.db.write() as connection:
        await schema.initialize(connection, 6)
    assert await _departure(world, first) == (0, [])
    await world.run("DELETE FROM assets WHERE id = ?", (second,))
    assert await _departure(world, second) == (1, [world.user])


async def test_a_library_just_made_keeps_who_could_see_a_file_that_goes(world: World) -> None:
    gone = await world.add_file("video")
    await world.run("DELETE FROM assets WHERE id = ?", (gone,))
    assert await _departure(world, gone) == (1, [world.user])


async def test_every_start_puts_the_departure_first_again_after_the_verdict_s_triggers_are_rewritten(
    world: World,
) -> None:
    """A later verdict step, or its repair at a start, writes its triggers again and so makes
    them the newer. The start's own check then makes the departure's the newest once more."""
    gone = await world.add_file("video")
    (made,) = await world.db.fetch_all(
        "SELECT sql FROM sqlite_master WHERE name = 'vis_assets_delete_before'"
    )
    await world.run("DROP TRIGGER vis_assets_delete_before")
    await world.run(str(made["sql"]))
    with capture_logs() as said:
        async with world.db.write() as connection:
            await schema.keep_departures_first(connection)
            # Already the newer: left as it is.
            await schema.keep_departures_first(connection)
    again = [one for one in said if one["event"] == "insights.departures_first_again"]
    assert len(again) == 1
    await world.run("DELETE FROM assets WHERE id = ?", (gone,))
    assert await _departure(world, gone) == (1, [world.user])


async def _behind(world: World) -> list[str]:
    """Each trigger that writes down what goes, and is not the newest beside the verdict's."""
    async with world.db.write() as connection:
        every = {**schema._DEPARTS, **gone_from_hidden.TRIGGERS}
        return await gone_from_hidden.not_first(connection, every)


async def test_every_table_whose_rows_go_writes_down_first_whose_hidden_held_them(
    world: World,
) -> None:
    """Whatever wrote the verdict's triggers again, on any of the tables."""
    assert await _behind(world) == []
    verdicts = await world.db.fetch_all(
        "SELECT name, tbl_name, sql FROM sqlite_master"
        " WHERE type = 'trigger' AND name LIKE 'vis!_%' ESCAPE '!'"
    )
    wanted = {table for table, _ddl in gone_from_hidden.TRIGGERS.values()}
    again = {str(one["tbl_name"]): one for one in verdicts if str(one["tbl_name"]) in wanted}
    for one in again.values():
        # nosemgrep: sift-no-string-built-sql (a trigger's name off the schema itself)
        await world.run(f"DROP TRIGGER {one['name']}")
        await world.run(str(one["sql"]))
    # A file's delete has two of them: what Insights keeps of it, and whose Hidden held it.
    assert len(await _behind(world)) == len(again) + 1 > 2
    async with world.db.write() as connection:
        await schema.keep_departures_first(connection)
        await gone_from_hidden.keep_true(connection)
    assert await _behind(world) == []


async def test_version_eleven_holds_what_went_before_as_not_known_and_says_how_much(
    world: World,
) -> None:
    """Of a file that went, what was kept of its viewers stands: held from whoever hid it, and no
    row for whoever was shown it. Of everything else gone, a row for each User, held from those
    with a PIN. The line in the log counts them, and one statement takes them all away."""
    other = await world.add_user("u-other")
    shown, hidden = await world.add_file(), await world.add_file(hidden=True)
    unplaced = await world.add_file()
    await world.run("DELETE FROM viewer_assets WHERE asset_id = ?", (unplaced,))
    for gone in (shown, hidden):
        await world.run("DELETE FROM assets WHERE id = ?", (gone,))
    async with world.db.write() as connection:
        for kind, thing in (
            *(("person", "p-gone"), ("folder", "f-gone"), ("asset", "a-gone")),
            # Named in History too, and who saw each was kept.
            *(("asset", shown), ("asset", hidden)),
        ):
            await record_event(
                connection,
                actor=Actor.user(world.user),
                verb="edited",
                subject=Subject(kind=kind, id=thing, name="Quillmere"),  # type: ignore[arg-type]
                object=Object(kind="tag", id="t-gone", name="harbor"),
            )
        await connection.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (world.user,))
        await connection.execute("DROP TABLE gone_from_hidden")
        with capture_logs() as said:
            await gone_from_hidden.initialize(connection, 0)
            await schema.initialize(connection, 10)

    rows = await world.db.fetch_all(
        "SELECT user_id, kind, thing_id, known, held FROM gone_from_hidden"
    )
    kept = {tuple(row): None for row in rows}
    unknown = [("person", "p-gone"), ("folder", "f-gone"), ("tag", "t-gone"), ("asset", "a-gone")]
    unknown += [("skipped_before", "removed_from_sift")]
    expected = {(world.user, "asset", hidden, 1, 1)}
    expected |= {(world.user, *one, 0, 1) for one in unknown}
    # Nobody kept anything of the two files for the other User, who has no PIN.
    files = [("asset", shown), ("asset", hidden)]
    expected |= {(other, *one, 0, 0) for one in unknown + files}
    expected |= {(user, "asset", unplaced, 0, 0) for user in (world.user, other)}
    assert set(kept) == expected

    (line,) = [one for one in said if one["event"] == "insights.gone_not_known"]
    not_known = [one for one in expected if one[3] == 0]
    assert (line["users"], line["files"], line["things"], line["rows"]) == (2, 4, 3, len(not_known))
    await world.run("DELETE FROM gone_from_hidden WHERE known = 0")
    (left,) = await world.db.fetch_all("SELECT COUNT(*) AS n FROM gone_from_hidden")
    assert left["n"] == 1


async def test_a_thing_put_in_is_sought_by_its_key_once_for_each_user(world: World) -> None:
    """The table is led by the User, so what a thing coming back takes away names each."""
    plan = await world.db.fetch_all(
        "EXPLAIN QUERY PLAN DELETE FROM gone_from_hidden"
        " WHERE user_id IN (SELECT id FROM users) AND kind = 'tag' AND thing_id = 'one'"
    )
    said = " | ".join(str(one["detail"]) for one in plan)
    assert "SEARCH gone_from_hidden USING PRIMARY KEY (user_id=? AND kind=? AND thing_id=?)" in said


async def test_a_repair_before_the_table_is_there_keeps_nothing(world: World) -> None:
    async with world.db.write() as connection:
        await connection.execute("DROP TABLE gone_from_hidden")
        await gone_from_hidden.keep(connection, "person", "p-one")


async def test_version_seven_adds_a_column_a_database_from_before_lacks(world: World) -> None:
    await world.run("ALTER TABLE recaps DROP COLUMN metrics_version")
    async with world.db.write() as connection:
        await schema.initialize(connection, 6)
    columns = await world.db.fetch_all("SELECT name FROM pragma_table_info('recaps')")
    assert "metrics_version" in {str(one["name"]) for one in columns}


async def test_version_twelve_counts_a_file_cleared_after_its_folder_as_its_hidden_had_it(
    world: World,
) -> None:
    """And adds up again, for whoever hid it, the days that counted it as shown."""
    other = await world.add_user("u-other")
    held, shown = await world.add_file(hidden=True), await world.add_file()
    for gone in (held, shown):
        await world.run("DELETE FROM assets WHERE id = ?", (gone,))
    await world.run("DELETE FROM file_departure_viewers")
    await world.run("UPDATE file_departures SET viewers_known = 0")
    async with world.db.write() as connection:
        for user in (world.user, other):
            await store.start_progress(connection, user, DAY)
        await schema.initialize(connection, 11)

    rows = await world.db.fetch_all("SELECT * FROM file_departure_viewers")
    assert [tuple(row) for row in rows] == [(world.user, held, 1)]
    dirty = await world.db.fetch_all(
        "SELECT user_id FROM insight_progress WHERE dirty_from IS NOT NULL AND dirty_mark = 1"
    )
    assert [row["user_id"] for row in dirty] == [world.user]
