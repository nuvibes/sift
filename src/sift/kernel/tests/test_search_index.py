# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from itertools import pairwise
from pathlib import Path
from typing import cast

import pytest

from sift.kernel.access import (
    anything_unindexed,
    index_assets,
    index_new_assets,
    search_index,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import World
from sift.testing.steps import Counted
from sift.testing.writes import some_files

_ROWS = "SELECT asset_id, filename, path, tags, people, usernames FROM assets_fts ORDER BY asset_id"

_INSERT = """
INSERT INTO assets (id, identity, media_type, original_filename, added_at)
VALUES (?, ?, 'video', ?, 0)
"""


async def _index(database: Database) -> list[dict[str, object]]:
    return [dict(row) for row in await database.fetch_all(_ROWS)]


async def _ids(database: Database) -> set[str]:
    return {str(row["asset_id"]) for row in await _index(database)}


async def test_a_full_rebuild_reproduces_the_identical_index(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    built = await _index(temp_db)
    assert built

    await index_assets(temp_db, rebuild=True)

    assert await _index(temp_db) == built


async def test_reindexing_one_asset_at_a_time_gives_what_a_rebuild_would_have(
    temp_db: Database, world: World
) -> None:
    for asset_id in (world.solo, world.twin, world.loose):
        await index_assets(temp_db, asset_id=asset_id)
    incremental = await _index(temp_db)

    await index_assets(temp_db, rebuild=True)

    assert await _index(temp_db) == incremental


async def test_indexing_the_same_asset_twice_leaves_one_row(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, asset_id=world.solo)
    once = await _index(temp_db)

    await index_assets(temp_db, asset_id=world.solo)

    assert await _index(temp_db) == once


async def test_everything_an_asset_can_be_found_by_is_in_its_row(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    row = next(row for row in await _index(temp_db) if row["asset_id"] == world.solo)

    assert "tag" in str(row["tags"])
    assert "person" in str(row["people"])
    assert "handle" in str(row["usernames"])
    assert "top/mid/leaf/solo.mp4" in str(row["path"])


async def test_an_alias_is_indexed_beside_the_name_it_stands_for(
    temp_db: Database, world: World
) -> None:
    await temp_db.execute(
        "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
        (new_id(), world.person, "otherwise-known-as"),
    )
    await index_assets(temp_db, rebuild=True)

    row = next(row for row in await _index(temp_db) if row["asset_id"] == world.solo)
    assert "otherwise-known-as" in str(row["people"])


async def test_a_file_with_nothing_on_it_is_still_indexed(temp_db: Database, world: World) -> None:
    await index_assets(temp_db, rebuild=True)
    assert world.loose in await _ids(temp_db)


async def test_an_asset_that_is_gone_is_swept_out_of_the_index(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    assert world.solo in await _ids(temp_db)

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))
    await index_assets(temp_db, asset_id=world.solo)

    assert world.solo not in await _ids(temp_db)


async def test_a_library_larger_than_one_batch_is_indexed_whole(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search_index, "BATCH", 2)
    extra = [new_id() for _ in range(5)]
    for number, asset_id in enumerate(extra):
        await temp_db.execute(_INSERT, (asset_id, f"digest-extra-{number}", f"extra{number}.mp4"))

    written = await index_assets(temp_db, rebuild=True)

    assert written == 8
    assert set(extra) <= await _ids(temp_db)


async def test_a_file_indexed_by_its_own_write_during_a_rebuild_is_not_written_twice(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search_index, "BATCH", 2)
    extra = sorted(new_id() for _ in range(5))
    for number, asset_id in enumerate(extra):
        await temp_db.execute(_INSERT, (asset_id, f"digest-mid-{number}", f"mid{number}.mp4"))
    reads = 0
    read_after = search_index._read_after

    async def read_then_change(connection, after, limit):  # type: ignore[no-untyped-def]
        nonlocal reads
        reads += 1
        if reads == 2:
            await search_index.index_on(connection, [extra[-1]])
        return await read_after(connection, after, limit)

    monkeypatch.setattr(search_index, "_read_after", read_then_change)

    await index_assets(temp_db, rebuild=True)

    rows = [row["asset_id"] for row in await _index(temp_db)]
    assert rows.count(extra[-1]) == 1
    assert set(extra) <= set(rows)


async def test_a_library_that_is_exactly_one_batch_stops_without_a_second_pass(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search_index, "BATCH", 3)

    assert await index_assets(temp_db, rebuild=True) == 3


async def test_an_empty_library_indexes_to_an_empty_index(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    assert await index_assets(temp_db, rebuild=True) == 0
    assert await _ids(temp_db) == set()


async def test_a_write_naming_no_files_does_no_work_on_the_index(
    temp_db: Database, world: World
) -> None:
    _ = world
    await temp_db.execute("INSERT INTO assets_fts_rows (asset_id, fts_rowid) VALUES ('gone', 1)")
    async with temp_db.write() as connection:
        assert await search_index.index_on(connection, []) == 0
    left = await temp_db.fetch_all("SELECT asset_id FROM assets_fts_rows")
    assert [row["asset_id"] for row in left] == ["gone"]


async def test_reindexing_one_asset_leaves_the_others_alone(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    before = await _ids(temp_db)

    await index_assets(temp_db, asset_id=world.solo)

    assert await _ids(temp_db) == before


async def test_the_cheap_pass_indexes_only_what_has_no_row_yet(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    before = await _index(temp_db)
    assert before

    arrived = new_id()
    await temp_db.execute(_INSERT, (arrived, "digest-arrived", "arrived.mp4"))

    assert await index_new_assets(temp_db) == 1

    after = await _index(temp_db)
    assert arrived in await _ids(temp_db)
    assert [row for row in after if row["asset_id"] != arrived] == before


async def test_the_cheap_pass_does_nothing_when_everything_is_indexed(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    assert await index_new_assets(temp_db) == 0


async def test_the_cheap_pass_is_blind_to_edits(temp_db: Database, world: World) -> None:
    await index_assets(temp_db, rebuild=True)

    tag = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag, "brandnew")
    )
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (world.solo, tag)
    )

    assert await index_new_assets(temp_db) == 0
    row = next(row for row in await _index(temp_db) if row["asset_id"] == world.solo)
    assert "brandnew" not in str(row["tags"])

    await index_assets(temp_db, rebuild=True)
    row = next(row for row in await _index(temp_db) if row["asset_id"] == world.solo)
    assert "brandnew" in str(row["tags"])


async def test_the_cheap_pass_takes_no_more_than_it_was_asked_for(
    temp_db: Database, world: World
) -> None:
    for number in range(5):
        await temp_db.execute(_INSERT, (new_id(), f"digest-many-{number}", f"many{number}.mp4"))

    assert await index_new_assets(temp_db, limit=2) == 2
    assert await index_new_assets(temp_db, limit=2) == 2


async def test_asking_whether_anything_is_unindexed_is_a_yes_or_a_no(
    temp_db: Database, world: World
) -> None:
    assert await anything_unindexed(temp_db) is True

    await index_assets(temp_db, rebuild=True)
    assert await anything_unindexed(temp_db) is False

    await temp_db.execute(_INSERT, (new_id(), "digest-fresh", "fresh.mp4"))
    assert await anything_unindexed(temp_db) is True


async def test_a_named_set_indexes_those_assets_and_no_others(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, asset_ids=[world.solo])

    rows = await temp_db.fetch_all("SELECT asset_id FROM assets_fts")
    assert {row["asset_id"] for row in rows} == {world.solo}


async def test_an_empty_selection_writes_nothing_without_opening_a_transaction(
    temp_db: Database, world: World
) -> None:
    opened = 0
    real_write = temp_db.write

    def counting_write() -> object:
        nonlocal opened
        opened += 1
        return real_write()

    temp_db.write = counting_write  # type: ignore[method-assign,assignment]
    try:
        assert await index_assets(temp_db, asset_ids=[]) == 0
    finally:
        temp_db.write = real_write  # type: ignore[method-assign]

    assert opened == 0
    assert await temp_db.fetch_all("SELECT asset_id FROM assets_fts") == []


_KEPT = "SELECT n FROM search_unindexed WHERE id = 1"
_COUNTED = """
SELECT COUNT(*) AS n FROM assets a
 WHERE NOT EXISTS (SELECT 1 FROM assets_fts_rows m WHERE m.asset_id = a.id)
"""


async def _kept_agrees(database: Database) -> int:
    (kept,) = await database.fetch_all(_KEPT)
    (counted,) = await database.fetch_all(_COUNTED)
    assert int(kept["n"]) == int(counted["n"]), "the kept unindexed count drifted"
    assert await search_index.unindexed_count(database) == int(counted["n"])
    return int(kept["n"])


async def test_the_kept_unindexed_count_follows_every_way_the_map_and_the_library_move(
    temp_db: Database, world: World
) -> None:
    waiting = await _kept_agrees(temp_db)
    assert waiting > 0

    await index_assets(temp_db, rebuild=True)
    assert await _kept_agrees(temp_db) == 0

    fresh, never = new_id(), new_id()
    await temp_db.execute(_INSERT, (fresh, "digest-fresh", "fresh.mp4"))
    await temp_db.execute(_INSERT, (never, "digest-never", "never.mp4"))
    assert await _kept_agrees(temp_db) == 2

    await index_assets(temp_db, asset_id=fresh)
    await index_assets(temp_db, asset_id=fresh)
    assert await _kept_agrees(temp_db) == 1

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (never,))
    assert await _kept_agrees(temp_db) == 0

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))
    await index_assets(temp_db, asset_id=world.solo)
    assert await _kept_agrees(temp_db) == 0

    await index_assets(temp_db, rebuild=True)
    assert await _kept_agrees(temp_db) == 0
    assert await anything_unindexed(temp_db) is False


async def test_a_pass_says_how_many_files_wait_without_counting_the_library(
    temp_db: Database, world: World
) -> None:
    async def steps() -> int:
        counted = Counted(Path(temp_db.path))
        try:
            await search_index.unindexed_count(cast(Database, counted))
            return counted.steps
        finally:
            counted.connection.close()

    few = await steps()
    async with temp_db.write() as connection:
        await connection.executemany(
            _INSERT, [(new_id(), f"digest-{n}", f"{n}.mp4") for n in range(300)]
        )

    assert await steps() == few


async def test_a_trigger_lost_with_its_table_is_put_back_and_the_count_redone(
    temp_db: Database, world: World
) -> None:
    from sift.kernel.access.schema import _keep_the_unindexed_count

    await temp_db.execute("DROP TRIGGER search_unindexed_asset_in")
    await temp_db.execute(_INSERT, (new_id(), "digest-unseen", "unseen.mp4"))
    (kept,) = await temp_db.fetch_all(_KEPT)
    (counted,) = await temp_db.fetch_all(_COUNTED)
    assert int(kept["n"]) == int(counted["n"]) - 1

    async with temp_db.write() as connection:
        await _keep_the_unindexed_count(connection)
    await _kept_agrees(temp_db)


async def _forget_steps(database: Database, gone: list[str]) -> int:
    from sift.kernel.db import StatementRun, statement_budget

    heard: list[StatementRun] = []
    statement_budget().heard = heard
    counted = Database(database.path)
    try:
        await counted.connect()
        await index_assets(counted, asset_ids=gone)
    finally:
        statement_budget().heard = None
        await counted.close()
    return sum(run.steps for run in heard if "assets_fts" in run.sql)


async def test_forgetting_files_costs_the_same_steps_in_a_larger_library(
    temp_db: Database, world: World
) -> None:
    _ = world
    small = [new_id() for _ in range(3)]
    large = [new_id() for _ in range(3)]
    for number, asset_id in enumerate([*small, *large]):
        await temp_db.execute(_INSERT, (asset_id, f"digest-gone-{number}", f"IMG_{number}.mp4"))
    await index_assets(temp_db, rebuild=True)
    await temp_db.execute("DELETE FROM assets WHERE id IN (?, ?, ?)", small)
    at_small = await _forget_steps(temp_db, small)

    for number in range(400):
        await temp_db.execute(_INSERT, (new_id(), f"digest-more-{number}", f"VID_{number}.mp4"))
    await index_assets(temp_db, rebuild=True)
    await temp_db.execute("DELETE FROM assets WHERE id IN (?, ?, ?)", large)
    at_large = await _forget_steps(temp_db, large)

    assert at_small > 0
    assert at_large <= at_small + 64, f"{at_small} steps grew to {at_large} with the library"
    assert not set(small + large) & await _ids(temp_db)


async def test_the_index_after_removals_and_renames_equals_a_fresh_build(
    temp_db: Database, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    on_site = [
        str(row["asset_id"])
        for row in await temp_db.fetch_all(
            "SELECT au.asset_id FROM asset_usernames au JOIN usernames u ON u.id = au.username_id"
        )
    ]
    assert on_site
    await temp_db.execute("DELETE FROM usernames")
    await index_assets(temp_db, asset_ids=on_site)
    await temp_db.execute("DELETE FROM assets WHERE id IN (?, ?)", (world.loose, world.twin))
    await index_assets(temp_db, asset_ids=[world.loose, world.twin])
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))
    await index_assets(temp_db, asset_id=world.solo)
    named = await _index(temp_db)
    mapped = await temp_db.fetch_all("SELECT COUNT(*) AS n FROM assets_fts_rows")
    assert not {world.loose, world.twin, world.solo} & {row["asset_id"] for row in named}

    await index_assets(temp_db, rebuild=True)

    assert named == await _index(temp_db)
    assert int(mapped[0]["n"]) == len(named)
    assert all("handle" not in str(row["usernames"]) for row in named)


async def test_the_sweep_takes_out_orphans_a_window_at_a_time(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search_index, "SWEEP_FIRST_PAGE", 1)
    monkeypatch.setattr(search_index, "SWEEP_MOST_PAGE", 1)
    await index_assets(temp_db, rebuild=True)
    before = await _ids(temp_db)
    await temp_db.execute("DELETE FROM assets WHERE id IN (?, ?)", (world.solo, world.loose))

    await search_index.sweep_orphans(temp_db)

    assert await _ids(temp_db) == before - {world.solo, world.loose}
    mapped = await temp_db.fetch_all("SELECT asset_id FROM assets_fts_rows")
    assert {str(row["asset_id"]) for row in mapped} == before - {world.solo, world.loose}

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.twin,))
    await index_assets(temp_db, rebuild=True)
    assert world.twin not in await _ids(temp_db)


async def test_the_deletes_of_a_named_set_seek_the_map_by_its_key(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    for statement in (search_index._DELETE_ROWS, search_index._FORGET_ROWS):
        plan = await temp_db.fetch_all(
            "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
            ('["x"]',),
        )
        details = " / ".join(str(row["detail"]) for row in plan)
        assert "SCAN assets_fts_rows" not in details, details
        assert "assets_fts_rows" in details, details


async def test_the_words_of_a_few_files_cost_the_same_in_a_library_of_any_size(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    files = await some_files(temp_db, 200)
    counted = Counted(temp_db.path)

    async def steps(named: list[str]) -> int:
        counted.steps = 0
        await counted.fetch_all(search_index._TEXT_OF_NAMED, {"asset_ids": json.dumps(named)})
        return counted.steps

    await steps([new_id()])
    few = [await steps([new_id()]), await steps(files[:2])]
    await some_files(temp_db, 2_000)

    assert [await steps([new_id()]), await steps(files[:2])] == few


async def _many(database: Database, count: int) -> list[str]:
    ids = [new_id() for _ in range(count)]
    async with database.write() as connection:
        await connection.executemany(
            _INSERT, [(one, f"digest-many-{n}", f"many{n}.mp4") for n, one in enumerate(ids)]
        )
    return ids


@pytest.mark.parametrize("rebuild", [True, False], ids=["a rebuild", "a catch-up"])
async def test_a_long_pass_begins_small_and_is_sized_by_what_its_writes_held(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch, rebuild: bool
) -> None:
    ids = await _many(temp_db, 120)
    sizes: list[int] = []
    write_page = search_index._write_page

    async def counted(connection, rows, **how):  # type: ignore[no-untyped-def]
        sizes.append(len(rows))
        await write_page(connection, rows, **how)

    monkeypatch.setattr(search_index, "_write_page", counted)

    if rebuild:
        await index_assets(temp_db, rebuild=True)
    else:
        await index_new_assets(temp_db)

    pages = [size for size in sizes if size]
    assert pages[0] == search_index.NAMED_FIRST_PAGE
    assert all(later <= 2 * page for page, later in pairwise(pages))
    assert sum(pages) == len(ids) + 3
    assert set(ids) <= await _ids(temp_db)


async def test_a_file_indexed_while_a_catch_up_runs_is_not_written_twice(
    temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    index_named = search_index._index_named

    async def after_another(database: Database, named: Sequence[str]) -> int:
        await index_named(database, [world.solo])
        return await index_named(database, named)

    monkeypatch.setattr(search_index, "_index_named", after_another)

    await index_new_assets(temp_db)

    assert [row["asset_id"] for row in await _index(temp_db)].count(world.solo) == 1
