# SPDX-License-Identifier: AGPL-3.0-or-later
"""A sorted wall of files is read, for anybody but an admin, off their own kept keys: the keys
stay true through every write, the order is the library's own, and the work of a page or a place
never follows the files they are not shown."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pytest
import structlog

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    Where,
    viewer_orders,
)
from sift.kernel.access.repository.asset_orders import ORDER_INDEXES, SEEKABLE_SORTS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors, create_user
from sift.testing.steps import Counted

_SHOWN, _KEPT, _PAGE = 80, 20, 10

#: The orders an index walks, the Edited order, and three a mark of the viewer's own leads, whose
#: unmarked files follow by the date or the id.
_INDEXED = (*sorted(ORDER_INDEXES), "edited")
_SORTS = (*_INDEXED, "rating", "viewed", "o_count")

_FILTERS: dict[str, AssetFilter] = {
    "nothing": AssetFilter(),
    "a kind": AssetFilter(where=AllOf((Where("media_type", ("video",)),))),
    "a file's own row": AssetFilter(where=AllOf((Where("container", ("mp4",)),))),
}

_KEYS = (
    "UPDATE assets SET added_at = ?, filename_sort = ?, duration_ms = ?, size_bytes = ?,"
    " container = 'mp4' WHERE id = ?"
)
_EDITED = (
    "INSERT INTO asset_edits (asset_id, edited_at) VALUES (?, ?)"
    " ON CONFLICT (asset_id) DO UPDATE SET edited_at = excluded.edited_at"
)
_MARKED = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, o_count, last_viewed_at,"
    " view_count, pinned, updated_at) VALUES (?, ?, 0, ?, ?, ?, ?, 0, 0)"
)
_HELD = "SELECT COUNT(*) AS n FROM viewer_order_keys WHERE user_id = ?"


async def _file(db: Database, root: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
        (asset_id, f"digest-{asset_id}", _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root, asset_id, "f.mp4", _EPOCH, _EPOCH),
    )
    return asset_id


async def _keyed(db: Database, files: list[str], spread: int, start: int = 0) -> None:
    """Each file given keys of its own, `spread` apart, every seventh with no size or length
    and every third edited: the orders then differ from one another and hold empty keys."""
    for n, asset_id in enumerate(files, start):
        at = _EPOCH + n * spread
        bare = n % 7 == 0
        keys = (at, f"name {n * spread:06d}", None if bare else 1000 + n * spread)
        await db.execute(_KEYS, (*keys, None if bare else 5000 + (n * spread) % 977, asset_id))
        if n % 3 == 0:
            await db.execute(_EDITED, (asset_id, at + 5))


@pytest.fixture
async def library(access: Repository, actors: Actors, temp_db: Database) -> dict[str, list[str]]:
    """Eighty files shared with the guest, one in four marked by them, beside twenty kept ones
    with no keys of their own yet."""
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, "root", "/library", _EPOCH),
    )
    shown = [await _file(temp_db, root) for _ in range(_SHOWN)]
    kept = [await _file(temp_db, root) for _ in range(_KEPT)]
    await _keyed(temp_db, shown, 100, 1)
    for n, asset_id in enumerate(shown):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        if n % 4 == 0:
            marks = (1 + n % 5, n % 3, _EPOCH + n, 1 + n % 6)
            await temp_db.execute(_MARKED, (asset_id, actors.guest.id, *marks))
    return {"shown": shown, "kept": kept, "root": [root]}


async def _differences(db: Database) -> list[tuple[object, ...]]:
    async with db.write() as connection:
        return await viewer_orders.differences(connection)


async def _held(db: Database, viewer: Viewer) -> int:
    row = await db.fetch_one(_HELD, (viewer.id,))
    assert row is not None
    return int(row["n"])


async def test_the_keys_are_a_row_per_verdict_of_anybody_but_an_admin(
    actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    assert await _held(temp_db, actors.guest) == _SHOWN
    assert await _held(temp_db, actors.admin) == 0
    assert await _differences(temp_db) == []


async def test_the_keys_follow_every_write_that_moves_one(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    shown, kept = library["shown"], library["kept"]
    first, second, third = shown[:3]

    # A file's own keys, each alone, on a shared file and on a kept one.
    for column, value in (
        ("added_at", _EPOCH - 9),
        ("filename_sort", "aaa"),
        ("original_filename", "zzz.mp4"),
        ("duration_ms", 7),
        ("size_bytes", None),
    ):
        for asset_id in (first, kept[0]):
            # The column is one of the five named above; the value is bound.
            # nosemgrep: sift-no-string-built-sql
            await temp_db.execute(f"UPDATE assets SET {column} = ? WHERE id = ?", (value, asset_id))  # noqa: S608
        assert await _differences(temp_db) == [], column
    await temp_db.execute("UPDATE assets SET filename_sort = NULL WHERE id = ?", (first,))
    assert await _differences(temp_db) == []

    # Its last edit: made, moved, taken away.
    await temp_db.execute(_EDITED, (second, _EPOCH + 1))
    assert await _differences(temp_db) == []
    await temp_db.execute(_EDITED, (second, _EPOCH + 2))
    assert await _differences(temp_db) == []
    await temp_db.execute("DELETE FROM asset_edits WHERE asset_id = ?", (second,))
    assert await _differences(temp_db) == []

    # What the viewer is shown: a share given, taken back, a file removed.
    await access.grant(ObjectType.ITEM, kept[1], actors.guest.id, Effect.SHARE)
    assert await _held(temp_db, actors.guest) == _SHOWN + 1
    assert await _differences(temp_db) == []
    await access.revoke(ObjectType.ITEM, kept[1], actors.guest.id, Effect.SHARE)
    assert await _held(temp_db, actors.guest) == _SHOWN
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (third,))
    assert await _held(temp_db, actors.guest) == _SHOWN - 1
    assert await _differences(temp_db) == []


async def test_the_keys_follow_who_is_an_admin(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    other = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.ITEM, library["shown"][0], other.id, Effect.SHARE)
    assert await _held(temp_db, other) == 1

    await temp_db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (other.id,))
    assert await _held(temp_db, other) == 0
    assert await _differences(temp_db) == []

    await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (other.id,))
    assert await _held(temp_db, other) > 0
    assert await _differences(temp_db) == []

    # The same with the verdict left as it stands: the keys follow the role by themselves.
    await temp_db.execute("DROP TRIGGER vis_users_role")
    await temp_db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (actors.guest.id,))
    assert await _held(temp_db, actors.guest) == 0
    await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (actors.guest.id,))
    assert await _held(temp_db, actors.guest) == _SHOWN
    assert await _differences(temp_db) == []

    await temp_db.execute("DELETE FROM users WHERE id = ?", (other.id,))
    assert await _held(temp_db, other) == 0
    assert await _differences(temp_db) == []


async def test_keys_that_fell_out_of_step_are_written_again_at_the_next_start(
    actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    await temp_db.execute("DROP TRIGGER viewer_orders_file")
    await temp_db.execute(
        "UPDATE assets SET filename_sort = 'moved' WHERE id = ?", (library["shown"][0],)
    )
    assert await _differences(temp_db) != []

    async with temp_db.write() as connection:
        await viewer_orders.keep_true(connection)
    assert await _differences(temp_db) == []

    await temp_db.execute(
        "DELETE FROM viewer_order_keys WHERE asset_id = ?", (library["shown"][1],)
    )
    async with temp_db.write() as connection:
        await viewer_orders.keep_true(connection)
    assert await _differences(temp_db) == []


async def _walls(
    db: Database, viewer: Viewer, asked: AssetFilter, places: list[str]
) -> dict[str, tuple[int, object]]:
    """Each order's steps and answer for a first page, a page far in, a page continued from a
    row and the place of each of `places`."""
    found: dict[str, tuple[int, object]] = {}
    counted = Counted(db.path)

    async def read(name: str, **more: Any) -> list[str]:
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        page = await reads.visible_assets(viewer, limit=_PAGE, asset_filter=asked, **more)
        ids = [item.asset.id for item in page.items]
        found[name] = (counted.steps - began, (ids, page.total))
        return ids

    try:
        for sort in _SORTS:
            first = await read(f"{sort}, a page", sort=sort)
            await read(f"{sort}, far in", sort=sort, offset=3 * _PAGE)
            if sort in SEEKABLE_SORTS and first:
                await read(f"{sort}, continued", sort=sort, after=first[-1])
            for n, place in enumerate(places):
                reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
                at = await reads.position_of(viewer, place, asset_filter=asked, sort=sort)
                found[f"{sort}, place {n}"] = (counted.steps - began, at)
    finally:
        counted.connection.close()
    return found


def _moved(before: dict[str, tuple[int, object]], after: dict[str, tuple[int, object]]) -> Any:
    return {name: (before[name], after[name]) for name in before if before[name] != after[name]}


async def _among(db: Database, library: dict[str, list[str]]) -> None:
    """The kept files come to sort among the shared ones in every order, and twenty more are
    made, which no viewer but an admin is shown either."""
    more = [await _file(db, library["root"][0]) for _ in range(_KEPT)]
    await _keyed(db, library["kept"] + more, 173, 3)


@pytest.mark.parametrize("asked", sorted(_FILTERS))
async def test_a_sorted_wall_costs_a_guest_the_same_wherever_kept_files_sort(
    actors: Actors, library: dict[str, list[str]], temp_db: Database, asked: str
) -> None:
    # One file never edited and one edited: the Edited order counts each its own way.
    places = library["shown"][_SHOWN // 2 :][:2]
    before = await _walls(temp_db, actors.guest, _FILTERS[asked], places)
    admin = await _walls(temp_db, actors.admin, _FILTERS[asked], places)

    await _among(temp_db, library)

    assert _moved(before, await _walls(temp_db, actors.guest, _FILTERS[asked], places)) == {}
    # The admin, shown the kept files, walks past them: the orders are not simply unread.
    assert _moved(admin, await _walls(temp_db, actors.admin, _FILTERS[asked], places)) != {}


@pytest.mark.parametrize("asked", sorted(_FILTERS))
async def test_a_guest_reads_the_librarys_own_order_of_their_files(
    actors: Actors, library: dict[str, list[str]], temp_db: Database, asked: str
) -> None:
    await _among(temp_db, library)
    shown = set(library["shown"])
    reads = FileReads(cast(Any, temp_db), cast(Any, None))
    for sort in _INDEXED:
        whole = await reads.visible_assets(
            actors.admin, limit=500, asset_filter=_FILTERS[asked], sort=sort
        )
        owed = [item.asset.id for item in whole.items if item.asset.id in shown]
        assert len(owed) == _SHOWN

        got: list[str] = []
        for offset in range(0, _SHOWN, _PAGE):
            page = await reads.visible_assets(
                actors.guest, limit=_PAGE, offset=offset, asset_filter=_FILTERS[asked], sort=sort
            )
            got += [item.asset.id for item in page.items]
        assert got == owed, sort

        if sort in SEEKABLE_SORTS:
            walked: list[str] = []
            after: str | None = None
            while len(walked) < _SHOWN:
                page = await reads.visible_assets(
                    actors.guest, limit=_PAGE, after=after, asset_filter=_FILTERS[asked], sort=sort
                )
                walked += [item.asset.id for item in page.items]
                after = walked[-1]
            assert walked == owed, sort

        for at in (0, 7, _SHOWN // 2, _SHOWN - 1):
            place = await reads.position_of(
                actors.guest, owed[at], asset_filter=_FILTERS[asked], sort=sort
            )
            assert place == at, (sort, at)
        kept = await reads.position_of(
            actors.guest, library["kept"][0], asset_filter=_FILTERS[asked], sort=sort
        )
        assert kept is None


async def test_an_index_that_went_is_made_again_at_the_next_start(
    actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    """Every sorted wall walks one of them, so a start without one writes the keys again."""
    count = "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'viewer_order_keys'"
    before = sorted(str(row["name"]) for row in await temp_db.fetch_all(count))
    # nosemgrep: sift-no-string-built-sql (a name out of this module's own table)
    await temp_db.execute("DROP INDEX " + viewer_orders.INDEXES["added_at"])
    with structlog.testing.capture_logs() as logged:
        async with temp_db.write() as connection:
            await viewer_orders.keep_true(connection)
            await viewer_orders.keep_true(connection)
    said = [line for line in logged if line["event"] == "viewer_orders.rebuilt"]
    assert [line["why"] for line in said] == ["indexes"]
    assert sorted(str(row["name"]) for row in await temp_db.fetch_all(count)) == before
    assert await _differences(temp_db) == []


async def test_a_library_from_before_the_shuffles_index_gains_it(
    actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    """The step makes the index and writes no row again, so the start after it finds nothing."""
    # nosemgrep: sift-no-string-built-sql (a name out of this module's own table)
    await temp_db.execute("DROP INDEX " + viewer_orders.SHUFFLED_INDEX)
    changed = "SELECT total_changes()"
    with structlog.testing.capture_logs() as logged:
        async with temp_db.write() as connection:
            before = await viewer_orders._count(connection, changed)
            await viewer_orders.initialize(connection, on_disk=2)
            assert await viewer_orders._count(connection, changed) == before
            await viewer_orders.keep_true(connection)
    assert logged == []
    shuffled = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'index' AND name = ?",
        (viewer_orders.SHUFFLED_INDEX,),
    )
    assert len(shuffled) == 1
    assert await _differences(temp_db) == []


async def test_the_start_waits_for_the_tables_the_keys_are_kept_over(tmp_path: Path) -> None:
    bare = Database(tmp_path / "bare.sqlite3")
    await bare.connect()
    try:
        async with bare.write() as connection:
            await viewer_orders.keep_true(connection)
        made = await bare.fetch_all("SELECT name FROM sqlite_master WHERE name LIKE 'viewer_%'")
        assert made == []
    finally:
        await bare.close()
