# SPDX-License-Identifier: AGPL-3.0-or-later
"""The words of each viewer's own files, kept as an index of their own: true after every write,
gone with the viewer, and read at a cost that does not follow files they may not be shown."""

from __future__ import annotations

import random
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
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
    index_assets,
    viewer_words,
    visibility_refill,
)
from sift.kernel.access.repository import read_files
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.search_index import index_on
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.kernel.tests.test_visibility_granted_membership import _Run, _set_up, _Stopped
from sift.testing.fixture_library import fixture_library
from sift.testing.fixtures import Actors, create_user

_SLOTS = "SELECT slot, user_id FROM viewer_word_slots ORDER BY slot"


async def _slots(db: Database) -> dict[str, int]:
    return {str(row["user_id"]): int(row["slot"]) for row in await db.fetch_all(_SLOTS)}


async def _held(db: Database, slot: int | None = None) -> list[str]:
    """The files in one viewer's index, or in every index."""
    found: list[str] = []
    for one in range(1, viewer_words.SLOTS + 1) if slot is None else [slot]:
        # The table is one of a fixed set, named by a slot the module checks.
        # nosemgrep: sift-no-string-built-sql
        rows = await db.fetch_all("SELECT asset_id FROM " + viewer_words.table(one))  # noqa: S608
        found += [str(row["asset_id"]) for row in rows]
    return sorted(found)


async def _file(db: Database, root_id: str, name: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, ?, 'video', ?, ?)",
        (asset_id, f"digest-{asset_id}", name, _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root_id, name, name, _EPOCH, _EPOCH),
    )
    return asset_id


@pytest.fixture
async def other(temp_db: Database, actors: Actors) -> Viewer:
    """A second viewer who is not an admin."""
    return await create_user(temp_db, Role.GUEST)


@pytest.fixture
async def library(
    access: Repository, actors: Actors, other: Viewer, temp_db: Database
) -> dict[str, list[str]]:
    """Two files shared with the guest, and many more holding `zqxv` that only `other` is shown."""
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    shared = [await _file(temp_db, root_id, f"zqxw zqy{n} shared.mp4") for n in "ab"]
    kept = [await _file(temp_db, root_id, f"zqxv kept {n}.mp4") for n in range(60)]
    await index_assets(temp_db, rebuild=True)
    for asset_id in shared:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    for asset_id in kept:
        await access.grant(ObjectType.ITEM, asset_id, other.id, Effect.SHARE)
    return {"shared": shared, "kept": kept}


def _searched(words: str) -> AssetFilter:
    return AssetFilter(where=AllOf((Where("text_match"),)), text=words)


async def _found(access: Repository, viewer: Viewer, words: str) -> list[str]:
    page = await access.visible_assets(
        viewer, limit=200, asset_filter=_searched(words), sort="relevance"
    )
    assert page.total == len(page.items)
    return sorted(item.asset.id for item in page.items)


async def _exact(database: Database, said: str) -> None:
    async with database.write() as connection:
        found = await viewer_words.differences(connection)
    assert found == [], f"{said}: {found[:4]}"


class _Counted:
    """A plain connection that counts the statement steps every read takes."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _steps(db: Database, viewer: Viewer, words: str) -> tuple[int, int]:
    counted = _Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        kept = await reads.word_matches(viewer, _searched(words))
        page = await reads.visible_assets(
            viewer, limit=50, asset_filter=_searched(words), sort="relevance", words=kept
        )
        return counted.steps, page.total
    finally:
        counted.connection.close()


async def test_a_word_in_files_only_another_viewer_is_shown_costs_what_no_word_costs(
    access: Repository,
    actors: Actors,
    other: Viewer,
    library: dict[str, list[str]],
    temp_db: Database,
) -> None:
    """`zqxv` is in sixty files of the other viewer's range and none of the guest's; `zqxu` is in
    no file. The guest's read of each takes the same steps and finds nothing."""
    assert len(await _found(access, other, "zqxv")) == 60
    assert await _steps(temp_db, actors.guest, "zqxv") == await _steps(
        temp_db, actors.guest, "zqxu"
    )
    assert (await _steps(temp_db, actors.guest, "zqxv"))[1] == 0
    assert (await _steps(temp_db, actors.guest, "zqxw"))[1] == 2


async def test_a_viewers_list_holds_no_file_only_another_viewer_is_shown(
    access: Repository, actors: Actors, other: Viewer, library: dict[str, list[str]]
) -> None:
    theirs = await access.word_matches(other, _searched("zqxv"))
    assert theirs is not None and theirs.ranked and theirs.count == 60
    kept = await access.word_matches(actors.guest, _searched("zqxv"))
    assert kept is not None and kept.ranked and (kept.count, kept.ids) == (0, "[]")


async def test_a_share_taken_back_is_out_of_the_index_in_the_same_write(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    one, two = library["shared"]
    assert await _found(access, actors.guest, "zqxw") == sorted([one, two])
    await access.revoke(ObjectType.ITEM, one, actors.guest.id, Effect.SHARE)
    assert await _found(access, actors.guest, "zqxw") == [two]
    assert await _held(temp_db, (await _slots(temp_db))[actors.guest.id]) == [two]
    await _exact(temp_db, "after the share is taken back")


async def test_a_word_only_a_file_taken_back_holds_costs_what_no_word_costs(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    await access.revoke(ObjectType.ITEM, library["shared"][0], actors.guest.id, Effect.SHARE)
    taken, never = (
        await _steps(temp_db, actors.guest, "zqya"),
        await _steps(temp_db, actors.guest, "zqyc"),
    )
    assert taken == never


async def test_changed_words_are_in_the_index_in_the_write_that_indexes_them(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    one = library["shared"][0]
    async with temp_db.write() as connection:
        await connection.execute("UPDATE assets SET title = 'zqxt renamed' WHERE id = ?", (one,))
        await index_on(connection, [one])
        assert await viewer_words.differences(connection) == []
    assert await _found(access, actors.guest, "zqxt") == [one]
    assert await _found(access, actors.admin, "zqxt") == [one]


async def test_a_viewer_removed_leaves_nothing_behind(
    access: Repository,
    actors: Actors,
    other: Viewer,
    library: dict[str, list[str]],
    temp_db: Database,
) -> None:
    assert len(await _held(temp_db)) == 62
    await temp_db.execute("DELETE FROM users WHERE id = ?", (other.id,))
    assert await _held(temp_db) == sorted(library["shared"])
    assert list(await _slots(temp_db)) == [actors.guest.id]
    await _exact(temp_db, "after a viewer is removed")


async def test_an_admin_holds_no_rows_and_a_viewer_made_one_loses_theirs(
    access: Repository,
    actors: Actors,
    other: Viewer,
    library: dict[str, list[str]],
    temp_db: Database,
) -> None:
    assert sorted(await _slots(temp_db)) == sorted([actors.guest.id, other.id])
    await temp_db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (other.id,))
    assert await _held(temp_db) == sorted(library["shared"])
    await _exact(temp_db, "a viewer made an admin")
    await temp_db.execute("UPDATE users SET role = 'guest' WHERE id = ?", (other.id,))
    await _exact(temp_db, "an admin made a viewer")
    assert len(await _found(access, Viewer(id=other.id, role=Role.GUEST), "zqxv")) == 60


@pytest.mark.parametrize(
    ("damage", "why"),
    [
        (
            "DELETE FROM viewer_words_1 WHERE rowid = (SELECT MIN(rowid) FROM viewer_words_1)",
            "rows",
        ),
        ("DROP TRIGGER viewer_words_unshown", "triggers"),
        ("DELETE FROM viewer_word_slots", "slots"),
        ("DROP TABLE viewer_words_9", "missing"),
    ],
)
async def test_an_index_out_of_step_is_written_again_at_a_start_and_said(
    access: Repository,
    actors: Actors,
    library: dict[str, list[str]],
    temp_db: Database,
    damage: str,
    why: str,
) -> None:
    async with temp_db.write() as connection:
        await connection.execute(damage)
    with structlog.testing.capture_logs() as logged:
        async with temp_db.write() as connection:
            await viewer_words.keep_true(connection)
            await viewer_words.keep_true(connection)
    said = [line for line in logged if line["event"] == "viewer_words.rebuilt"]
    assert [line["why"] for line in said] == [why]
    await _exact(temp_db, "after the start's check")
    assert len(await _found(access, actors.guest, "zqxw")) == 2


_RETITLE = "UPDATE assets SET title = ? WHERE id = ?"


@pytest.mark.parametrize("seed", [13, 29, 71])
async def test_every_write_of_a_long_run_leaves_the_index_as_one_written_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    """Shares, restricts, hides, filings, moves, files and things removed, a role changed, words
    changed and indexed, a viewer made and removed, several in one write and writes stopped half
    way: after each the index holds exactly the rows one written from the facts would."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await fixture_library(140, seed, tmp_path / "library.sqlite3")
    database = Database(lib.path, readers=1)
    await database.connect()
    try:
        await database.initialize_schema()
        await index_assets(database, rebuild=True)
        await _exact(database, "indexed")
        rng = random.Random(seed)
        run = _Run(lib, database, rng, seed)
        await _set_up(run)
        made: list[str] = []
        for step in range(150):
            how, statements = await run.one_write()
            said = f"seed {seed}, write {step} ({how}): {statements}"
            draw = rng.random()
            files = await run.ids("SELECT id FROM assets ORDER BY id")
            reworded = rng.sample(files, 3) if draw < 0.25 else []
            try:
                async with database.write() as connection:
                    for sql, params in statements:
                        await connection.execute(sql, params)
                    for asset_id in reworded:
                        await connection.execute(_RETITLE, (f"word{step} zq{seed}", asset_id))
                    if reworded:
                        await index_on(connection, reworded)
                    if how == "stopped":
                        raise _Stopped
            except _Stopped:
                pass
            if 0.25 <= draw < 0.30:
                made.append((await create_user(database, Role.GUEST)).id)
                await database.execute(
                    "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id,"
                    " effect, created_at) VALUES (?, 'item', ?, ?, 'share', 0)",
                    (run.new(), rng.choice(files), made[-1]),
                )
            elif draw < 0.33 and made:
                await database.execute("DELETE FROM users WHERE id = ?", (made.pop(),))
            await _exact(database, said)
        assert await _held(database)
    finally:
        await database.close()


async def test_a_viewers_closest_match_is_by_how_well_their_own_files_match(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    """The file holding the word twice leads the newer file holding it once, for the guest as
    for an admin; newest first would put them the other way round."""
    root = await temp_db.fetch_one("SELECT id FROM library_roots")
    assert root is not None
    twice = await _file(temp_db, str(root["id"]), "zqxr zqxr.mp4")
    once = await _file(temp_db, str(root["id"]), "zqxr and a good deal more besides.mp4")
    await index_assets(temp_db, asset_ids=[twice, once])
    for asset_id in (twice, once):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)

    async def ordered(viewer: Viewer, sort: str) -> list[str]:
        kept = await access.word_matches(viewer, _searched("zqxr"))
        page = await access.visible_assets(
            viewer, limit=50, asset_filter=_searched("zqxr"), sort=sort, words=kept
        )
        return [item.asset.id for item in page.items]

    assert await ordered(actors.guest, "newest") == [once, twice]
    assert await ordered(actors.guest, "relevance") == [twice, once]
    assert await ordered(actors.admin, "relevance") == [twice, once]
    # ...and a link to one of them lands where that page shows it.
    kept = await access.word_matches(actors.guest, _searched("zqxr"))
    for place, asset_id in enumerate((twice, once)):
        assert place == await access.position_of(
            actors.guest, asset_id, asset_filter=_searched("zqxr"), sort="relevance", words=kept
        )


class _Texts(_Counted):
    """`_Counted`, keeping each statement's text and what it bound."""

    def __init__(self, path: Any) -> None:
        super().__init__(path)
        self.ran: list[tuple[str, Any]] = []

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        self.ran.append((getattr(statement, "sql", statement), params))
        return await super().fetch_all(statement, params)


_WALKS = " viewer_assets sv"
_COLUMNS = ("media", "tags", "people", "in", "rating")


async def _address(db: Database, viewer: Viewer, asked: AssetFilter) -> tuple[Any, list[str]]:
    """One address as the service reads it: the list once, then the page and five columns; the
    answers, and the statements after the list that walk the viewer's files again."""
    texts = _Texts(db.path)
    try:
        reads = FileReads(cast(Any, texts), cast(Any, None))
        kept = await reads.word_matches(viewer, asked)
        after = len(texts.ran)
        page = await reads.visible_assets(viewer, limit=50, asset_filter=asked, words=kept)
        columns = {
            name: [
                (one.value, one.count)
                for one in await reads.facet_counts(viewer, name, asset_filter=asked, words=kept)
            ]
            for name in _COLUMNS
        }
        walked = [sql for sql, _ in texts.ran[after:] if _WALKS in sql]
        return (page.total, sorted(i.asset.id for i in page.items), columns), walked
    finally:
        texts.connection.close()


async def _tagged(db: Database, files: list[str]) -> str:
    tag = new_id()
    await db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'zq tag', 'zq tag', 0)",
        (tag,),
    )
    for asset_id in files:
        await db.execute("INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (asset_id, tag))
    return tag


async def test_every_column_of_an_address_reads_the_list_matched_once(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    """Typed words, a tag, and both: after the one list no read of the page or of the five
    columns walks the viewer's files again, Rating's included, and the answers are the ones the
    reads give with no list."""
    tag = await _tagged(temp_db, [library["shared"][0], library["kept"][0]])
    words, tagged = Where("text_match"), Where("tags", (tag,))
    for where, text in (((words,), "zqxw"), ((tagged,), None), ((words, tagged), "zqxw")):
        asked = AssetFilter(where=AllOf(where), text=text)
        answer, walked = await _address(temp_db, actors.guest, asked)
        assert walked == [], (where, len(walked))
        plain = await access.visible_assets(actors.guest, limit=50, asset_filter=asked)
        assert answer[:2] == (plain.total, sorted(i.asset.id for i in plain.items))
        for name in _COLUMNS:
            counted = await access.facet_counts(actors.guest, name, asset_filter=asked)
            assert answer[2][name] == [(one.value, one.count) for one in counted], (where, name)
    assert answer[:2] == (1, [library["shared"][0]])


async def test_one_viewers_list_is_never_read_for_another_shown_the_same_files(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> None:
    twin = await create_user(temp_db, Role.GUEST)
    for asset_id in library["shared"]:
        await access.grant(ObjectType.ITEM, asset_id, twin.id, Effect.SHARE)
    tag = await _tagged(temp_db, library["shared"])
    asked = AssetFilter(where=AllOf((Where("tags", (tag,)),)))
    theirs = await access.word_matches(actors.guest, asked)
    assert theirs is not None and theirs.count == 2
    texts = _Texts(temp_db.path)
    try:
        reads = FileReads(cast(Any, texts), cast(Any, None))
        page = await reads.visible_assets(twin, limit=50, asset_filter=asked, words=theirs)
    finally:
        texts.connection.close()
    assert page.total == 2
    assert not [1 for _, bound in texts.ran if isinstance(bound, dict) and "word_ids" in bound]
    assert any(_WALKS in sql for sql, _ in texts.ran)


async def _page_steps(db: Database, viewer: Viewer, asked: AssetFilter) -> tuple[int, int]:
    counted = _Counted(db.path)
    try:
        reads = FileReads(cast(Any, counted), cast(Any, None))
        page = await reads.visible_assets(viewer, limit=200, asset_filter=asked)
        return counted.steps, page.total
    finally:
        counted.connection.close()


@pytest.fixture
async def mostly_shown(
    access: Repository, actors: Actors, library: dict[str, list[str]], temp_db: Database
) -> list[str]:
    """Enough more files shared with the guest that their pages walk the library's order."""
    root = await temp_db.fetch_one("SELECT id FROM library_roots")
    assert root is not None
    more = [await _file(temp_db, str(root["id"]), f"more {n}.mp4") for n in range(70)]
    for asset_id in more:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    return more


async def _set(db: Database, column: str, value: str, files: list[str]) -> None:
    for asset_id in files:
        # The column is named by the test itself; the value is bound.
        # nosemgrep: sift-no-string-built-sql
        await db.execute(f"UPDATE assets SET {column} = ? WHERE id = ?", (value, asset_id))  # noqa: S608


async def test_a_value_only_files_they_are_not_shown_carry_costs_a_page_what_no_value_costs(
    actors: Actors, library: dict[str, list[str]], mostly_shown: list[str], temp_db: Database
) -> None:
    """A filter on a file's own row: sixty files the guest is not shown pass it, and their page
    costs what it costs for a value no file carries."""
    await _set(temp_db, "vcodec", "zqcd", library["kept"])
    carried = await _page_steps(
        temp_db, actors.guest, AssetFilter(where=AllOf((Where("vcodec", ("zqcd",)),)))
    )
    nowhere = await _page_steps(
        temp_db, actors.guest, AssetFilter(where=AllOf((Where("vcodec", ("zqce",)),)))
    )
    assert carried == nowhere == (nowhere[0], 0)


async def test_a_kind_the_files_they_are_not_shown_are_of_costs_a_walked_page_no_more(
    actors: Actors, library: dict[str, list[str]], mostly_shown: list[str], temp_db: Database
) -> None:
    """A page of one kind, walked in the library's order past sixty files the guest is not
    shown: the same steps whether those files are of that kind or of another."""
    asked = AssetFilter(where=AllOf((Where("media_type", ("video",)),)))
    await _set(temp_db, "media_type", "image", library["kept"])
    another = await _page_steps(temp_db, actors.guest, asked)
    await _set(temp_db, "media_type", "video", library["kept"])
    same = await _page_steps(temp_db, actors.guest, asked)
    assert another == same == (same[0], 72)


async def test_conditions_keeping_more_files_than_a_list_stands_for_are_read_without_one(
    access: Repository,
    actors: Actors,
    library: dict[str, list[str]],
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past the most a list stands for conditions alone with, none is made; with words it is,
    since those bound it."""
    tag = await _tagged(temp_db, library["shared"])
    tagged = AssetFilter(where=AllOf((Where("tags", (tag,)),)))
    both = AssetFilter(where=AllOf((Where("text_match"), Where("tags", (tag,)))), text="zqxw")
    held = await access.word_matches(actors.guest, tagged)
    assert held is not None and held.count == 2
    monkeypatch.setattr(read_files, "THINGS_LISTED", 1)
    assert await access.word_matches(actors.guest, tagged) is None
    held = await access.word_matches(actors.guest, both)
    assert held is not None and held.count == 2


async def test_a_filter_one_stored_count_answers_with_many_files_reads_no_list(
    access: Repository,
    actors: Actors,
    library: dict[str, list[str]],
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A Person's files are counted as they are linked: past the most a list stands for there,
    the count alone says so."""
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at, name_sort) VALUES (?, ?, ?, ?)",
        (person, "Zq Example", _EPOCH, "zq example"),
    )
    for asset_id in library["shared"]:
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person)
        )
    theirs = AssetFilter(where=AllOf((Where("people", (person,)),)))
    held = await access.word_matches(actors.guest, theirs)
    assert held is not None and held.count == 2
    monkeypatch.setattr(read_files, "STORED_LISTED", 1)
    assert await access.word_matches(actors.guest, theirs) is None
