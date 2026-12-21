# SPDX-License-Identifier: AGPL-3.0-or-later
"""A shuffled page read position by position is the sorted shuffle, and costs about a page; a short
search term is tested only on the files the rest of the filter keeps."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import NO_FILTER, AllOf, AssetFilter, Repository, Where, index_assets
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.asset_facets import BY_KIND_COLUMNS
from sift.kernel.access.repository.asset_positions import (
    SHUFFLED_AT,
    shuffled_query,
    shuffled_rows,
    sorted_drive,
    walks_positions,
)
from sift.kernel.access.repository.assets import shuffle_binds
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, World


async def _shelf(database: Database, world: World, how_many: int) -> dict[str, str]:
    """Files alternating video and image, each with a copy, by id to their kind."""
    kinds: dict[str, str] = {}
    for index in range(how_many):
        asset_id = new_id()
        kind = "image" if index % 3 else "video"
        name = f"{'ab' if index % 7 == 0 else 'cd'} shelf {index}.mp4"
        await database.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, original_filename,"
            " added_at) VALUES (?, ?, 1, ?, ?, ?)",
            (asset_id, f"digest-walk-{asset_id}", kind, name, index),
        )
        await database.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            (new_id(), asset_id, world.root, name, name),
        )
        kinds[asset_id] = kind
    return kinds


async def _page(
    access: Repository,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
    *,
    walked: bool,
    asset_filter: AssetFilter = NO_FILTER,
    **asked: Any,
) -> list[str]:
    monkeypatch.setattr(read_files, "walks_positions", lambda *_: walked)
    page = await access.visible_assets(
        actors.admin, sort="random", asset_filter=asset_filter, **asked
    )
    return [item.asset.id for item in page.items]


@pytest.mark.parametrize("seed", [0, 41, 2147483646])
async def test_a_walked_shuffle_is_the_sorted_shuffle(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    seed: int,
) -> None:
    """Every file once, in the sorted order, a page at any offset or after any row, filtered or not."""
    kinds = await _shelf(temp_db, world, 45)
    every = await _page(access, actors, monkeypatch, walked=True, seed=seed, limit=200)
    assert len(every) == len(set(every)) >= len(kinds)
    assert set(kinds) <= set(every)
    assert every == await _page(access, actors, monkeypatch, walked=False, seed=seed, limit=200)

    images = AssetFilter(where=Where("media_type", ("image",)))
    for offset in (0, 7, 29):
        for asset_filter in (AssetFilter(), images):
            whole = await _page(
                access,
                actors,
                monkeypatch,
                walked=False,
                asset_filter=asset_filter,
                seed=seed,
                limit=200,
            )
            part = await _page(
                access,
                actors,
                monkeypatch,
                walked=True,
                asset_filter=asset_filter,
                seed=seed,
                limit=9,
                offset=offset,
            )
            assert part == whole[offset : offset + 9]
    shown = await _page(access, actors, monkeypatch, walked=True, asset_filter=images, seed=seed)
    assert {kinds.get(asset_id, "image") for asset_id in shown} == {"image"}
    after = await _page(
        access, actors, monkeypatch, walked=True, seed=seed, limit=9, after=every[4]
    )
    assert after == every[5:14]


def test_a_walked_page_is_put_in_its_shuffles_order_whatever_order_it_came_in() -> None:
    """The walk's statement asks the planner for no order (an ORDER BY sorts the page through a
    temporary tree on some engines): the rows are put in order by the position each was read at."""
    came = [{SHUFFLED_AT: position, "id": f"f{position}"} for position in (9, 2, 14, 3)]
    assert [row["id"] for row in shuffled_rows(came)] == ["f2", "f3", "f9", "f14"]
    assert "ORDER BY" not in shuffled_query("1 = 1").rsplit(")", 1)[-1]


def test_a_wide_wall_walks_and_a_narrow_one_sorts() -> None:
    """The library's own shape: a page of sixty of 313,000 walks; a few thousand files sort."""
    assert walks_positions(313_178, 60, 19)
    assert walks_positions(23_299, 60, 19)
    assert walks_positions(250_000, 60, 20)
    assert not walks_positions(4_000, 60, 19)
    assert not walks_positions(0, 60, 2)


class _Counted:
    """A plain connection counting the virtual machine steps of every statement."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps: list[int] = []
        # A connection's first statement reads the whole schema, about seven steps an object:
        # read here, so no statement counted below carries it.
        self.connection.execute("SELECT COUNT(*) FROM sqlite_schema").fetchall()
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps[-1] += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        self.steps.append(0)
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _page_steps(
    database: Database, actors: Actors, asset_filter: AssetFilter, **asked: Any
) -> int:
    """The steps of the most expensive statement one page takes."""
    counted = _Counted(database.path)
    try:
        await FileReads(cast(Any, counted), cast(Any, None)).visible_assets(
            actors.admin, asset_filter=asset_filter, **asked
        )
    finally:
        counted.connection.close()
    return max(counted.steps)


async def test_a_shuffled_page_reads_about_a_page(
    actors: Actors, world: World, temp_db: Database
) -> None:
    """On a library a page is a small share of, the shuffle reads the page, not the library: its
    walk costs about what the newest page costs, where a sort reads every file."""
    await _shelf(temp_db, world, 400)
    newest = await _page_steps(temp_db, actors, AssetFilter(), sort="newest", limit=10)
    shuffled = await _page_steps(temp_db, actors, AssetFilter(), sort="random", seed=3, limit=10)
    assert shuffled < 4 * newest, (shuffled, newest)


async def test_the_walk_seeks_each_row_and_scans_none(
    access: Repository, temp_db: Database
) -> None:
    """The walk's plan reads `assets` and the verdict by key only."""
    connection = sqlite3.connect(temp_db.path)
    try:
        plan = connection.execute(
            "EXPLAIN QUERY PLAN " + shuffled_query("1"),  # nosemgrep: sift-no-string-built-sql
            {
                "viewer": "x",
                "is_admin": 1,
                "asset_id": None,
                "reveal": 0,
                "limit": 10,
                "offset": 0,
                "hidden_only": 0,
                "tag_id": None,
                "collection_id": None,
                "photo_set_id": None,
                "folder_ids_groups": None,
                "folder_depth_direct": 0,
                "text_rank": None,
                "semantic_rank": None,
                **shuffle_binds(3, 400),
            },
        ).fetchall()
    finally:
        connection.close()
    steps = [str(row[3]) for row in plan]
    assert not [step for step in steps if step.split(" ")[:2] in (["SCAN", "a"], ["SCAN", "v"])], (
        steps
    )
    assert any("rowid=?" in step for step in steps), steps
    # The page's positions come in order from the ordered walk, never from a sort of the walk:
    # a sort would read every position, and an unordered walk could put another page together.
    assert not [step for step in steps if "TEMP B-TREE" in step], steps


async def test_a_short_term_is_tested_only_on_what_the_rest_keeps(
    actors: Actors, world: World, temp_db: Database
) -> None:
    """Under a narrowing condition a short term reads the narrowed files, alone one pass; both
    answer the same files."""
    kinds = await _shelf(temp_db, world, 300)
    await index_assets(temp_db, rebuild=True)
    asked = AllOf((Where("assets", tuple(sorted(kinds)[:6])), Where("text_contains")))
    narrowed = AssetFilter(where=asked, text="ab")
    alone = AssetFilter(where=AllOf((Where("text_contains"),)), text="ab")
    sql, _ = narrowed.predicate()
    assert "r.asset_id = a.id" in sql
    assert "r.asset_id = a.id" not in alone.predicate()[0]

    counted = await _page_steps(temp_db, actors, narrowed, limit=50)
    scanned = await _page_steps(temp_db, actors, alone, limit=50)
    assert counted * 4 < scanned, (counted, scanned)


class _Texts(_Counted):
    """`_Counted`, keeping each statement's text."""

    def __init__(self, path: Any) -> None:
        super().__init__(path)
        self.texts: list[str] = []

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        self.texts.append(getattr(statement, "sql", statement))
        return await super().fetch_all(statement, params)


async def test_a_column_few_files_carry_is_read_from_its_links(
    actors: Actors, world: World, temp_db: Database
) -> None:
    """Under a kind, a column most files carry reads the kind's files; one a handful carry reads
    its own links, which the kind's list would make a walk of every file of that kind."""
    kinds = await _shelf(temp_db, world, 60)
    tag = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, 'shelf tag', 0)", (tag,)
    )
    image = next(asset_id for asset_id, kind in kinds.items() if kind == "image")
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at) VALUES (?, ?, 'manual', 0)",
        (image, tag),
    )
    images = AssetFilter(where=Where("media_type", ("image",)))
    # While the counts kept per kind are filled, the folders column reads the kind's list; once
    # they are whole, it reads those counts and no file. Its own are filled with the folder
    # column's other kinds.
    for whole in (False, True):
        await temp_db.execute("UPDATE visibility_by_media SET done = ?", (int(whole),))
        await temp_db.execute("UPDATE visibility_by_column SET done = ?", (int(whole),))
        for facet, listed in (("tags", False), ("in", not whole)):
            counted = _Texts(temp_db.path)
            try:
                await FileReads(cast(Any, counted), cast(Any, None)).facet_counts(
                    actors.admin, facet, asset_filter=images
                )
            finally:
                counted.connection.close()
            assert any("SELECT k.rowid" in text for text in counted.texts) is listed, facet
            kept = BY_KIND_COLUMNS["in"] in counted.texts
            assert kept is (whole and facet == "in"), facet


async def _counts(
    database: Database, actors: Actors, asset_filter: AssetFilter, **asked: Any
) -> tuple[int, int, int]:
    """A page's total and bytes, and how many count statements it took."""
    counted = _Texts(database.path)
    try:
        page = await FileReads(cast(Any, counted), cast(Any, None)).visible_assets(
            actors.admin, asset_filter=asset_filter, **asked
        )
    finally:
        counted.connection.close()
    counts = sum(1 for text in counted.texts if "COUNT(*) AS total_count" in text)
    return page.total, page.total_bytes, counts


async def test_a_short_first_page_is_its_own_total(
    actors: Actors, world: World, temp_db: Database
) -> None:
    """A first page that comes back short counts nothing more, and says what a count says; a page
    asked for no total counts nothing at all."""
    kinds = await _shelf(temp_db, world, 45)
    await temp_db.execute("UPDATE assets SET size_bytes = rowid * 10")
    chosen = tuple(asset_id for asset_id, kind in kinds.items() if kind == "video")
    videos = AssetFilter(where=Where("assets", chosen))
    shown = len(chosen)
    full = await _counts(temp_db, actors, videos, limit=shown)
    short = await _counts(temp_db, actors, videos, limit=shown + 5)
    assert full[2] == 1 and short[2] == 0
    assert full[:2] == short[:2] == (shown, full[1]) and full[1] > 0
    assert (await _counts(temp_db, actors, videos, limit=3, count_total=False))[::2] == (3, 0)


async def test_a_column_of_most_kinds_is_the_whole_less_the_rest(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stills, most of the shelf: their people and folders read as every file's less the videos'
    say what the stills' own count says, ties in the same order; with the videos left out alone."""
    kinds = await _shelf(temp_db, world, 60)
    folders = []
    for name in ("alpha", "Alpha", "beta"):
        folder = new_id()
        await temp_db.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
            (folder, world.root, f"{name}-{folder}", name),
        )
        folders.append(folder)
    people = []
    for name in ("Robin Vale", "Ines Marrow", "Odile Marchant"):
        person = new_id()
        await temp_db.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person, name)
        )
        people.append(person)
    # The stills split evenly, the videos all on one side: a tie the whole column does not have.
    stills_first = sorted(kinds, key=lambda asset_id: (kinds[asset_id] != "image", asset_id))
    for n, asset_id in enumerate(stills_first):
        side = n % 2 if kinds[asset_id] == "image" else 0
        await temp_db.execute(
            "UPDATE asset_locations SET folder_id = ? WHERE asset_id = ?",
            (folders[side], asset_id),
        )
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, 'manual', 0)",
            (asset_id, people[side if n % 5 else 2]),
        )
    stills = AssetFilter(where=Where("media_type", ("image",)))
    # The whole less the rest is how the people column of most kinds is read while the counts
    # kept per kind are filled; once whole, those counts answer, the same. The folder column's
    # whole is filled with its counts per kind, so meanwhile it is walked, the same.
    await temp_db.execute("UPDATE visibility_by_media SET done = 0")
    await temp_db.execute("UPDATE visibility_by_column SET done = 0")
    taken = 0
    original = read_files.FileReads._by_complement

    async def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal taken
        taken += 1
        return await original(*args, **kwargs)

    monkeypatch.setattr(read_files.FileReads, "_by_complement", counted)
    for facet in ("people", "in"):
        whole = await access.facet_counts(actors.admin, facet, asset_filter=stills, limit=200)
        cut = await access.facet_counts(actors.admin, facet, asset_filter=stills, limit=2)

        async def nothing(*_: Any, **__: Any) -> None:
            return None

        with monkeypatch.context() as direct:
            direct.setattr(read_files.FileReads, "_others", nothing)
            assert whole == await access.facet_counts(
                actors.admin, facet, asset_filter=stills, limit=200
            )
            assert cut == await access.facet_counts(
                actors.admin, facet, asset_filter=stills, limit=2
            )
    assert taken == 2
    await temp_db.execute("UPDATE visibility_by_media SET done = 1")
    await temp_db.execute("UPDATE visibility_by_column SET done = 1")
    for facet in ("people", "in"):
        kept = await access.facet_counts(actors.admin, facet, asset_filter=stills, limit=200)

        async def none(*_: Any, **__: Any) -> None:
            return None

        with monkeypatch.context() as direct:
            direct.setattr(read_files.FileReads, "_others", none)
            direct.setattr(read_files.FileReads, "_by_kind", none)
            assert kept == await access.facet_counts(
                actors.admin, facet, asset_filter=stills, limit=200
            )
    assert taken == 2


async def test_a_shuffle_walked_while_the_library_passes_a_power_of_two_is_one_permutation(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A walk continued from its last row with the width its first page said brings every file
    there when it began, each once, however many arrive between its pages; read by a reader that
    never saw the walk begin, as after a restart."""
    await _shelf(temp_db, world, 12)
    (library,) = await temp_db.fetch_all("SELECT MAX(rowid) AS n FROM assets")
    assert int(library["n"]) < 16
    there = {str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM assets")}
    began = await access.visible_assets(actors.admin, sort="random", seed=41, limit=5)
    assert began.shuffle_width == 4
    seen = [item.asset.id for item in began.items]
    for index in range(10):
        asset_id = new_id()
        await temp_db.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'video', 0)",
            (asset_id, "digest-late-" + asset_id),
        )
        await temp_db.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            (new_id(), asset_id, world.root_two, f"IMG_{index}.mp4", f"IMG_{index}.mp4"),
        )
    while True:
        page = await FileReads(temp_db, cast(Any, None)).visible_assets(
            actors.admin,
            sort="random",
            seed=41,
            limit=5,
            after=seen[-1],
            shuffle_width=began.shuffle_width,
        )
        assert page.shuffle_width == began.shuffle_width
        seen += [item.asset.id for item in page.items]
        if len(page.items) < 5:
            break
    assert len(seen) == len(set(seen))
    assert there <= set(seen)


async def test_a_deep_page_begins_at_its_first_row_and_walks_only_itself(
    actors: Actors, world: World, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deep in a wall a shuffled page is the same page however it is found, and where its first
    row sits is keyed in memory: the walk reads about a page, where sorting or walking from the top
    reads every file before it."""
    await _shelf(temp_db, world, 400)
    images = AssetFilter(where=Where("media_type", ("image",)))
    reads = FileReads(temp_db, cast(Any, None))
    for asset_filter in (AssetFilter(), images):
        for offset in (120, 250, 380):
            asked: dict[str, Any] = {"sort": "random", "seed": 7, "limit": 10, "offset": offset}
            started = await reads.visible_assets(actors.admin, asset_filter=asset_filter, **asked)
            with monkeypatch.context() as patched:
                patched.setattr(read_files, "starts_in_memory", lambda *_: False)
                walked = await reads.visible_assets(
                    actors.admin, asset_filter=asset_filter, **asked
                )
                cost_walked = await _page_steps(temp_db, actors, asset_filter, **asked)
            assert [one.asset.id for one in started.items] == [one.asset.id for one in walked.items]
            if asset_filter is images:
                continue
            cost_started = await _page_steps(temp_db, actors, asset_filter, **asked)
            assert 3 * cost_started < cost_walked, (offset, cost_started, cost_walked)


async def test_a_place_counted_in_memory_settles_a_shared_key_by_the_id(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """With a width carried from before the library passed a power of two, files past it share a
    key with one inside it, and the order puts them by id: a place counted in memory agrees with
    the order sorted by the engine, file for file."""
    await _shelf(temp_db, world, 40)
    every = [str(row["id"]) for row in await temp_db.fetch_all("SELECT id FROM assets")]
    asked: dict[str, Any] = {"sort": "random", "seed": 3, "shuffle_width": 4}
    with_ties = await access.visible_assets(actors.admin, limit=200, **asked)
    order = [one.asset.id for one in with_ties.items]
    assert sorted(order) == sorted(every)
    for place, asset_id in enumerate(order):
        assert await access.position_of(actors.admin, asset_id, **asked) == place


async def test_a_viewer_who_sees_a_small_part_sorts_from_their_own_verdicts(
    world: World, temp_db: Database
) -> None:
    """Where no index holds the order, a read of every kept file walks the side it starts from
    whole: the viewer's verdicts when they see a small part of the library, never the library."""
    assert sorted_drive(7_000, 313_000) == "verdict"
    assert sorted_drive(313_000, 313_000) == "library"
    assert sorted_drive(70_000, 313_000) == "verdict"
    assert sorted_drive(90_000, 313_000) == "library"
