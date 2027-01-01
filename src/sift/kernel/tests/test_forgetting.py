# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator, Sequence

import pytest
from structlog.testing import capture_logs

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import forgetting
from sift.kernel.access import Repository, index_assets
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.forgetting import (
    declared_tables,
    forget_everywhere,
    register_forgetting,
    registered_forgettings,
)
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import World
from sift.testing.library import lose_place

pytestmark = pytest.mark.unit


@pytest.fixture
def own_registry() -> Iterator[None]:
    saved = dict(forgetting._REGISTERED)
    try:
        yield None
    finally:
        forgetting._REGISTERED.clear()
        forgetting._REGISTERED.update(saved)


class Fake:
    def __init__(self, name: str, tables: tuple[str, ...], *, cleared: int = 1) -> None:
        self.name = name
        self.tables = tables
        self._cleared = cleared
        self.asked: list[tuple[str, ...]] = []

    def __call__(self, database: Database) -> Fake:
        return self

    async def forget(self, asset_ids: Sequence[str]) -> int:
        self.asked.append(tuple(asset_ids))
        return self._cleared


class Broken(Fake):
    async def forget(self, asset_ids: Sequence[str]) -> int:
        raise RuntimeError("the index is on a drive that is not there")


def test_a_name_cannot_be_claimed_twice(own_registry: None) -> None:
    register_forgetting("one", ("first_table",), Fake("one", ("first_table",)))

    with pytest.raises(ValueError, match="already registered"):
        register_forgetting("one", ("second_table",), Fake("one", ("second_table",)))


def test_a_table_cannot_have_two_owners(own_registry: None) -> None:
    register_forgetting("first", ("shared_table",), Fake("first", ("shared_table",)))

    with pytest.raises(ValueError, match="already cleared by 'first'"):
        register_forgetting("second", ("shared_table",), Fake("second", ("shared_table",)))


def test_a_registration_naming_no_table_is_refused(own_registry: None) -> None:
    with pytest.raises(ValueError, match="names no table"):
        register_forgetting("silent", (), Fake("silent", ()))


def test_what_is_declared_says_which_store_answers_for_it(own_registry: None) -> None:
    register_forgetting("store", ("a_table", "b_table"), Fake("store", ("a_table", "b_table")))

    declared = declared_tables()

    assert declared["a_table"] == "store"
    assert declared["b_table"] == "store"


def test_the_registry_is_handed_out_as_a_copy(own_registry: None) -> None:
    register_forgetting("store", ("a_table",), Fake("store", ("a_table",)))

    borrowed = registered_forgettings()
    assert borrowed["store"].tables == ("a_table",)
    borrowed.clear()

    assert "store" in registered_forgettings()


async def test_every_store_is_asked_and_says_what_it_cleared(
    own_registry: None, temp_db: Database
) -> None:
    first = Fake("first", ("a_table",), cleared=3)
    second = Fake("second", ("b_table",), cleared=7)
    forgetting._REGISTERED.clear()
    register_forgetting("first", first.tables, first)
    register_forgetting("second", second.tables, second)

    cleared = await forget_everywhere(temp_db, ("gone-one", "gone-two"))

    assert cleared == {"first": 3, "second": 7}
    assert first.asked == [("gone-one", "gone-two")]
    assert second.asked == [("gone-one", "gone-two")]


async def test_a_store_that_fails_does_not_stop_the_others(
    own_registry: None, temp_db: Database
) -> None:
    working = Fake("working", ("a_table",), cleared=2)
    forgetting._REGISTERED.clear()
    register_forgetting("broken", ("b_table",), Broken("broken", ("b_table",)))
    register_forgetting("working", working.tables, working)

    cleared = await forget_everywhere(temp_db, ("gone",))

    assert cleared == {"working": 2}, "the one that failed is absent, not zero: it did not answer"
    assert working.asked == [("gone",)]


async def test_a_removed_folder_is_told_to_everything_that_asked_and_a_failure_stops_none(
    monkeypatch: pytest.MonkeyPatch, temp_db: Database
) -> None:
    monkeypatch.setattr(forgetting, "_FOLDERS_GONE", {})
    told: list[str] = []

    async def fails(_database: Database) -> None:
        raise RuntimeError("no")

    async def hears(_database: Database) -> None:
        told.append("heard")

    forgetting.register_folder_forgetting("one", fails)
    forgetting.register_folder_forgetting("two", hears)
    with pytest.raises(ValueError, match="already registered"):
        forgetting.register_folder_forgetting("two", hears)

    with capture_logs() as logs:
        await forgetting.forget_gone_folders(temp_db)

    assert told == ["heard"]
    assert [one["store"] for one in logs if one["event"] == "forgetting.failed"] == ["one"]


async def test_nothing_is_asked_about_an_empty_set(own_registry: None, temp_db: Database) -> None:
    store = Fake("store", ("a_table",))
    forgetting._REGISTERED.clear()
    register_forgetting("store", store.tables, store)

    assert await forget_everywhere(temp_db, ()) == {}
    assert store.asked == []


_FTS_IDS = "SELECT asset_id FROM assets_fts_rows ORDER BY asset_id"
_FTS_ROWS = "SELECT asset_id FROM assets_fts ORDER BY asset_id"


async def _indexed(database: Database) -> set[str]:
    return {str(row["asset_id"]) for row in await database.fetch_all(_FTS_IDS)}


async def _searchable(database: Database) -> set[str]:
    return {str(row["asset_id"]) for row in await database.fetch_all(_FTS_ROWS)}


async def test_a_deleted_file_stops_being_findable_by_name(
    temp_db: Database, content_store: ContentStore, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    assert world.solo in await _indexed(temp_db)
    assert world.solo in await _searchable(temp_db)

    for location in await content_store.locations(world.solo):
        await lose_place(temp_db, location.id)
    assert await content_store.remove_asset_if_unplaced(world.solo)

    assert world.solo not in await _indexed(temp_db)
    assert world.solo not in await _searchable(temp_db)


async def test_a_file_that_only_lost_one_of_its_places_keeps_its_entry(
    temp_db: Database, content_store: ContentStore, world: World
) -> None:
    await index_assets(temp_db, rebuild=True)
    places = await content_store.locations(world.twin)
    assert len(places) == 2

    await lose_place(temp_db, places[0].id)
    assert not await content_store.remove_asset_if_unplaced(world.twin)

    assert world.twin in await _indexed(temp_db)
    assert world.twin in await _searchable(temp_db)


async def test_the_application_declares_both_halves_of_the_search_index() -> None:
    import sift.main  # noqa: F401

    declared = declared_tables()

    assert declared["assets_fts"] == "search-index"
    assert declared["assets_fts_rows"] == "search-index"
    assert declared["semantic_frames"] == "vector-index"


async def _events(database: Database) -> list[str]:
    rows = await database.fetch_all("SELECT id FROM workbench_decisions ORDER BY id")
    return [str(row["id"]) for row in rows]


async def _write_event(database: Database, **named: object) -> str:
    async with database.write() as connection:
        return await record_event(connection, **named)  # type: ignore[arg-type]


async def test_deleting_a_file_leaves_its_events_exactly_where_they_are(
    temp_db: Database, access: Repository, world: World
) -> None:
    event = await _write_event(
        temp_db,
        actor=Actor.sift("folder"),
        verb="deleted",
        subject=Subject(kind="asset", id=world.solo, name="beach-walk.mp4"),
    )

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))

    assert await _events(temp_db) == [event]
