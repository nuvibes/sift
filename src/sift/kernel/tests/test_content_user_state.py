# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.changes import AssetOpinion
from sift.kernel.content import schema, user_state
from sift.kernel.content.entity_state import EntityStateStore, PinnableKind
from sift.kernel.content.identity import (
    ContentStore,
    DerivativeKind,
)
from sift.kernel.content.user_state import (
    HEAT_BUCKETS,
    RESUMING,
    AssetUserState,
    UserStateStore,
    resume_minimum_ms,
    resume_point,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import (
    CLASSIFIER_VERSION,
)
from sift.kernel.tests.content_helpers import (
    checked,
    corpus_survives,  # noqa: F401
    place,
)
from sift.testing.fixtures import Actors, FakeClock, LibraryRoot, World


@pytest.fixture
async def state(temp_db: Database) -> UserStateStore:
    await temp_db.initialize_schema()
    return UserStateStore(temp_db, clock=FakeClock(1_700_000_000).now)


@pytest.mark.integration
async def test_an_untouched_asset_reads_as_defaults(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    blank = await state.state_of(world.solo, actors.admin.id)
    assert blank == AssetUserState(asset_id=world.solo, user_id=actors.admin.id)
    assert blank.favorite is False
    assert blank.rating is None
    assert blank.view_count == 0


@pytest.mark.integration
async def test_counts_carried_from_another_library_only_ever_raise_what_is_here(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.bump_o_count(world.solo, actors.admin.id)
    await state.bump_o_count(world.solo, actors.admin.id)

    carried = await state.carry_counts(world.solo, actors.admin.id, o_count=1, views=7)
    assert (carried.o_count, carried.view_count) == (2, 7)

    fresh = await state.carry_counts(world.twin, actors.admin.id, o_count=-3, views=-1)
    assert (fresh.o_count, fresh.view_count) == (0, 0), "never below nothing"

    with pytest.raises(ValueError):
        await state.carry_counts("not an id", actors.admin.id, o_count=1, views=1)


@pytest.mark.integration
async def test_a_heart_goes_on_and_comes_off(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    on = await state.set_favorite(world.solo, actors.admin.id, True)
    assert on.favorite is True
    assert (await state.state_of(world.solo, actors.admin.id)).favorite is True

    off = await state.set_favorite(world.solo, actors.admin.id, False)
    assert off.favorite is False
    assert (await state.state_of(world.solo, actors.admin.id)).favorite is False


@pytest.mark.integration
async def test_two_people_rate_the_same_asset_independently(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.admin.id, 5)
    await state.set_rating(world.solo, actors.guest.id, 1)
    await state.set_favorite(world.solo, actors.admin.id, True)

    mine = await state.state_of(world.solo, actors.admin.id)
    theirs = await state.state_of(world.solo, actors.guest.id)

    assert (mine.rating, theirs.rating) == (5, 1)
    assert mine.favorite is True
    assert theirs.favorite is False, "one person's heart appeared on another person's row"


@pytest.mark.integration
async def test_a_rating_can_be_cleared_back_to_nothing(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.admin.id, 3)
    cleared = await state.set_rating(world.solo, actors.admin.id, None)
    assert cleared.rating is None


@pytest.mark.parametrize("rating", [0, 11, -1, 100])
@pytest.mark.integration
async def test_a_rating_outside_the_scale_is_refused(
    state: UserStateStore, world: World, actors: Actors, rating: int
) -> None:
    with pytest.raises(ValueError, match="rating is"):
        await state.set_rating(world.solo, actors.admin.id, rating)


@pytest.mark.integration
async def test_a_heart_and_a_rating_do_not_overwrite_each_other(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.admin.id, 4)
    await state.set_favorite(world.solo, actors.admin.id, True)

    both = await state.state_of(world.solo, actors.admin.id)
    assert (both.rating, both.favorite) == (4, True)


@pytest.fixture
def opinions(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, AssetOpinion]]:
    heard: list[tuple[str, AssetOpinion]] = []

    def hear(user_id: str, opinion: AssetOpinion) -> None:
        heard.append((user_id, opinion))

    monkeypatch.setattr(user_state, "announce_opinion", hear)
    return heard


@pytest.mark.integration
async def test_a_selection_is_hearted_once_per_file_however_often_it_was_named(
    state: UserStateStore, world: World, actors: Actors, opinions: list[tuple[str, AssetOpinion]]
) -> None:
    moved = await state.set_favorite_many(
        [world.solo, world.twin, world.solo], actors.admin.id, True
    )

    assert sorted(moved) == sorted([world.solo, world.twin]), "the repeated id was written twice"
    assert (await state.state_of(world.solo, actors.admin.id)).favorite is True
    assert (await state.state_of(world.twin, actors.admin.id)).favorite is True
    assert {opinion.asset_id for _, opinion in opinions} == {world.solo, world.twin}
    assert [user for user, _ in opinions] == [actors.admin.id, actors.admin.id]
    assert all(opinion.favorite for _, opinion in opinions)

    off = await state.set_favorite_many([world.solo, world.twin], actors.admin.id, False)
    assert len(off) == 2
    assert (await state.state_of(world.twin, actors.admin.id)).favorite is False


@pytest.mark.integration
async def test_a_selection_is_pinned_and_unpinned_without_touching_the_hearts(
    state: UserStateStore, world: World, actors: Actors, opinions: list[tuple[str, AssetOpinion]]
) -> None:
    await state.set_favorite_many([world.solo], actors.admin.id, True)
    opinions.clear()

    assert len(await state.set_pinned_many([world.solo, world.twin], actors.admin.id, True)) == 2

    both = await state.state_of(world.solo, actors.admin.id)
    assert (both.pinned, both.favorite) == (True, True)
    assert all(opinion.pinned for _, opinion in opinions)

    pair = [world.solo, world.twin]
    assert await state.set_pinned_many([world.solo], actors.admin.id, False) == [world.solo]
    assert await state.set_pinned_many(pair, actors.admin.id, True) == [world.solo]
    assert await state.set_favorite_many([world.twin], actors.admin.id, False) == []
    assert await state.set_pinned_many([world.solo], actors.admin.id, False) == [world.solo]
    assert (await state.state_of(world.solo, actors.admin.id)).pinned is False


@pytest.mark.integration
async def test_one_rating_goes_across_a_selection_and_can_be_cleared_across_it(
    state: UserStateStore, world: World, actors: Actors, opinions: list[tuple[str, AssetOpinion]]
) -> None:
    assert len(await state.set_rating_many([world.solo, world.twin], actors.admin.id, 6)) == 2
    assert await state.set_rating_many([world.solo, world.twin], actors.admin.id, 6) == []
    assert (await state.state_of(world.solo, actors.admin.id)).rating == 6
    assert {opinion.rating for _, opinion in opinions} == {6}

    assert len(await state.set_rating_many([world.solo, world.twin], actors.admin.id, None)) == 2
    assert (await state.state_of(world.twin, actors.admin.id)).rating is None


@pytest.mark.parametrize("rating", [0, 11, -1])
@pytest.mark.integration
async def test_a_selection_cannot_be_rated_off_the_scale_either(
    state: UserStateStore, world: World, actors: Actors, rating: int
) -> None:
    with pytest.raises(ValueError, match="rating is"):
        await state.set_rating_many([world.solo], actors.admin.id, rating)


@pytest.mark.integration
async def test_a_selection_of_nothing_writes_nothing_and_is_not_news(
    state: UserStateStore,
    actors: Actors,
    temp_db: Database,
    opinions: list[tuple[str, AssetOpinion]],
) -> None:
    assert await state.set_favorite_many([], actors.admin.id, True) == []
    assert await state.set_pinned_many([], actors.admin.id, True) == []
    assert await state.set_rating_many([], actors.admin.id, 5) == []

    assert opinions == [], "an empty selection was announced to somebody"
    assert not await temp_db.fetch_all("SELECT 1 AS there FROM asset_user_state")


@pytest.mark.integration
async def test_a_selection_holding_something_that_is_not_an_id_is_refused_whole(
    state: UserStateStore, world: World, actors: Actors, temp_db: Database
) -> None:
    with pytest.raises(ValueError, match="not an asset id"):
        await state.set_favorite_many([world.solo, "not-an-id"], actors.admin.id, True)

    assert not await temp_db.fetch_all("SELECT 1 AS there FROM asset_user_state")


@pytest.mark.integration
async def test_views_and_time_watched_accumulate(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.record_view(world.solo, actors.admin.id, watch_ms=1_000)
    await state.record_view(world.solo, actors.admin.id, watch_ms=2_500)

    seen = await state.state_of(world.solo, actors.admin.id)
    assert seen.view_count == 2
    assert seen.watched_ms == 3_500
    assert seen.last_viewed_at == 1_700_000_000


@pytest.mark.integration
async def test_a_view_of_no_length_still_counts(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    counted = await state.record_view(world.solo, actors.admin.id)
    assert counted.view_count == 1
    assert counted.watched_ms == 0
    assert counted.last_viewed_at is not None


@pytest.mark.integration
async def test_negative_time_watched_is_refused(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    with pytest.raises(ValueError, match="negative"):
        await state.record_view(world.solo, actors.admin.id, watch_ms=-1)


@pytest.mark.integration
async def test_a_negative_resume_position_is_refused(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    with pytest.raises(ValueError, match="negative"):
        await state.record_view(world.solo, actors.admin.id, resume_ms=-1)


@pytest.mark.integration
async def test_where_it_stopped_is_replaced_rather_than_kept(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.record_view(world.solo, actors.admin.id, resume_ms=90_000)
    assert (await state.state_of(world.solo, actors.admin.id)).resume_ms == 90_000

    await state.record_view(world.solo, actors.admin.id, resume_ms=None)

    assert (await state.state_of(world.solo, actors.admin.id)).resume_ms is None
    assert (await state.state_of(world.solo, actors.admin.id)).view_count == 2


@pytest.mark.parametrize("bogus", ["", "../../etc", "not-an-id", "' OR 1=1 --"])
@pytest.mark.integration
async def test_a_malformed_id_reads_as_nothing_rather_than_matching(
    state: UserStateStore, world: World, bogus: str
) -> None:
    assert (await state.state_of(world.solo, bogus)).rating is None
    assert (await state.state_of(bogus, world.solo)).favorite is False


@pytest.mark.integration
async def test_writing_against_a_malformed_id_is_refused(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    with pytest.raises(ValueError, match="not an asset id"):
        await state.set_favorite("not-an-id", actors.admin.id, True)
    with pytest.raises(ValueError, match="not a user id"):
        await state.set_rating(world.solo, "not-an-id", 3)
    with pytest.raises(ValueError, match="not a user id"):
        await state.record_view(world.solo, "not-an-id")


@pytest.mark.integration
async def test_deleting_a_person_takes_their_opinions_with_them(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.guest.id, 5)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (actors.guest.id,))

    left = await temp_db.fetch_all(
        "SELECT asset_id FROM asset_user_state WHERE user_id = ?", (actors.guest.id,)
    )
    assert left == []


@pytest.mark.integration
async def test_deleting_an_asset_takes_the_opinions_of_it_with_it(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.admin.id, 5)
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))

    left = await temp_db.fetch_all(
        "SELECT user_id FROM asset_user_state WHERE asset_id = ?", (world.solo,)
    )
    assert left == []


@pytest.mark.integration
async def test_the_rating_scale_is_enforced_by_the_database_too(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.initialize_schema()
    with pytest.raises(Exception, match="CHECK constraint failed"):
        await temp_db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (world.solo, actors.admin.id, 11, 1_700_000_000),
        )


async def _opinions(database: Database) -> list[tuple[str, str, object, object]]:
    found = await database.fetch_all(
        "SELECT kind, subject_id, before, after FROM opinions ORDER BY id"
    )
    return [
        (str(row["kind"]), str(row["subject_id"]), row["before"], row["after"]) for row in found
    ]


@pytest.mark.integration
async def test_every_opinion_writes_what_it_replaced(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_favorite(world.solo, actors.admin.id, True)
    await state.set_favorite(world.solo, actors.admin.id, False)
    await state.set_rating(world.solo, actors.admin.id, 7)
    await state.set_rating(world.solo, actors.admin.id, 9)
    await state.set_pinned(world.solo, actors.admin.id, True)
    await state.bump_o_count(world.solo, actors.admin.id)
    await state.bump_o_count(world.solo, actors.admin.id)
    await state.lower_o_count(world.solo, actors.admin.id)
    await state.reset_o_count(world.solo, actors.admin.id)

    assert await _opinions(temp_db) == [
        ("favorite", world.solo, None, 1),
        ("favorite", world.solo, 1, 0),
        ("rating", world.solo, None, 7),
        ("rating", world.solo, 7, 9),
        ("pin", world.solo, 0, 1),
        ("o", world.solo, 0, 1),
        ("o", world.solo, 1, 2),
        ("o", world.solo, 2, 1),
        ("o", world.solo, 1, 0),
    ]


@pytest.mark.integration
async def test_an_opinion_belongs_to_the_user_that_held_it(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_favorite(world.solo, actors.admin.id, True)
    await state.set_favorite(world.solo, actors.guest.id, True)

    rows = await temp_db.fetch_all("SELECT user_id, subject_kind FROM opinions ORDER BY id")
    assert [str(row["user_id"]) for row in rows] == [actors.admin.id, actors.guest.id]
    assert {str(row["subject_kind"]) for row in rows} == {"asset"}


@pytest.mark.integration
async def test_a_selection_writes_one_opinion_per_file(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_rating_many([world.solo, world.twin], actors.admin.id, 4)
    await state.set_rating_many([world.solo, world.twin], actors.admin.id, 6)

    assert await _opinions(temp_db) == [
        ("rating", world.solo, None, 4),
        ("rating", world.twin, None, 4),
        ("rating", world.solo, 4, 6),
        ("rating", world.twin, 4, 6),
    ]


@pytest.mark.integration
async def test_a_view_and_a_stretch_of_watching_write_no_opinion(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.record_view(world.solo, actors.admin.id, watch_ms=1_000)
    await state.record_watch_time(world.solo, actors.admin.id, watch_ms=1_000)

    assert await _opinions(temp_db) == []


@pytest.mark.integration
async def test_an_opinion_outlives_the_file_it_was_about(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_favorite(world.solo, actors.admin.id, True)

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.solo,))

    assert await _opinions(temp_db) == [("favorite", world.solo, None, 1)]


@pytest.mark.integration
async def test_removing_the_user_takes_what_it_thought(
    state: UserStateStore, temp_db: Database, world: World, actors: Actors
) -> None:
    await state.set_favorite(world.solo, actors.guest.id, True)

    await temp_db.execute("DELETE FROM users WHERE id = ?", (actors.guest.id,))

    assert await _opinions(temp_db) == []


@pytest.mark.integration
async def test_a_sitting_that_reaches_the_end_without_earning_a_view_is_finished(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.record_view(world.solo, actors.admin.id, watch_ms=30_000, resume_ms=30_000)
    partway = await state.state_of(world.solo, actors.admin.id)
    assert partway.view_count == 1 and partway.completed_at is None

    await state.record_watch_time(
        world.solo, actors.admin.id, watch_ms=120_000, resume_ms=None, completed=True
    )

    finished = await state.state_of(world.solo, actors.admin.id)
    assert finished.completed_at is not None, "watched to the end and not marked finished"
    assert finished.finished is True
    assert finished.view_count == 1
    assert finished.watched_ms == 150_000


@pytest.mark.integration
async def test_finishing_it_once_is_the_date_that_is_kept(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.record_watch_time(world.solo, actors.admin.id, watch_ms=10, completed=True)
    first = (await state.state_of(world.solo, actors.admin.id)).completed_at

    await state.record_watch_time(world.solo, actors.admin.id, watch_ms=10, completed=False)

    assert (await state.state_of(world.solo, actors.admin.id)).completed_at == first


@pytest.mark.integration
async def test_a_sitting_with_nothing_in_it_but_the_end_still_writes(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.record_watch_time(world.solo, actors.admin.id, watch_ms=0, completed=True)

    assert (await state.state_of(world.solo, actors.admin.id)).finished is True


@pytest.mark.integration
async def test_a_page_of_assets_reads_its_state_in_one_go(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.admin.id, 4)
    await state.set_favorite(world.twin, actors.admin.id, True)

    found = await state.states_of([world.solo, world.twin, world.loose], actors.admin.id)

    assert set(found) == {world.solo, world.twin}, "an untouched asset invented a row"
    assert found[world.solo].rating == 4
    assert found[world.twin].favorite is True


@pytest.mark.integration
async def test_a_bulk_read_is_still_one_person_only(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.set_rating(world.solo, actors.guest.id, 5)

    assert await state.states_of([world.solo], actors.admin.id) == {}


@pytest.mark.integration
async def test_a_bulk_read_of_nothing_asks_nothing(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    assert await state.states_of([], actors.admin.id) == {}
    assert await state.states_of(["not-an-id"], actors.admin.id) == {}
    assert await state.states_of([world.solo], "not-an-id") == {}


@pytest.fixture
async def entity_state(temp_db: Database) -> EntityStateStore:
    await temp_db.initialize_schema()
    return EntityStateStore(temp_db)


_PIN_OF = {
    PinnableKind.PERSON: (
        "SELECT pinned FROM person_user_state WHERE person_id = ? AND user_id = ?"
    ),
    PinnableKind.SITE: ("SELECT pinned FROM site_user_state WHERE site_id = ? AND user_id = ?"),
    PinnableKind.COLLECTION: (
        "SELECT pinned FROM collection_user_state WHERE collection_id = ? AND user_id = ?"
    ),
    PinnableKind.TAG: "SELECT pinned FROM tag_user_state WHERE tag_id = ? AND user_id = ?",
    PinnableKind.PHOTO_SET: (
        "SELECT pinned FROM photo_set_user_state WHERE photo_set_id = ? AND user_id = ?"
    ),
    PinnableKind.SONG: "SELECT pinned FROM song_user_state WHERE song_id = ? AND user_id = ?",
}


async def _a_song(database: Database) -> str:
    song_id = new_id()
    await database.execute(
        "INSERT INTO songs (id, name, name_sort, created_at) VALUES (?, 'tune', 'tune', 0)",
        (song_id,),
    )
    return song_id


@pytest.mark.parametrize("kind", list(PinnableKind))
@pytest.mark.integration
async def test_a_pin_goes_on_and_comes_off_for_every_kind_that_has_one(
    entity_state: EntityStateStore,
    world: World,
    actors: Actors,
    temp_db: Database,
    kind: PinnableKind,
) -> None:
    entity_id = {
        PinnableKind.PERSON: world.person,
        PinnableKind.SITE: world.site,
        PinnableKind.COLLECTION: world.collection,
        PinnableKind.TAG: world.tag,
        PinnableKind.PHOTO_SET: world.photo_set,
        PinnableKind.SONG: await _a_song(temp_db),
    }[kind]

    reading = _PIN_OF[kind]

    assert await entity_state.set_pinned(kind, entity_id, actors.admin.id, pinned=True) is True
    row = await temp_db.fetch_one(reading, (entity_id, actors.admin.id))
    assert row is not None and row["pinned"] == 1

    assert await entity_state.set_pinned(kind, entity_id, actors.admin.id, pinned=False) is False
    row = await temp_db.fetch_one(reading, (entity_id, actors.admin.id))
    assert row is not None and row["pinned"] == 0


@pytest.mark.integration
async def test_a_pin_is_one_users_opinion_and_reaches_no_other(
    entity_state: EntityStateStore, world: World, actors: Actors, temp_db: Database
) -> None:
    await entity_state.set_pinned(PinnableKind.PERSON, world.person, actors.admin.id, pinned=True)

    theirs = await temp_db.fetch_all(
        "SELECT user_id FROM person_user_state WHERE person_id = ? AND pinned = 1", (world.person,)
    )
    assert [row["user_id"] for row in theirs] == [actors.admin.id]


@pytest.mark.parametrize("kind", list(PinnableKind))
@pytest.mark.integration
async def test_a_pin_writes_what_it_replaced_for_every_kind(
    entity_state: EntityStateStore,
    world: World,
    actors: Actors,
    temp_db: Database,
    kind: PinnableKind,
) -> None:
    entity_id = {
        PinnableKind.PERSON: world.person,
        PinnableKind.SITE: world.site,
        PinnableKind.COLLECTION: world.collection,
        PinnableKind.TAG: world.tag,
        PinnableKind.PHOTO_SET: world.photo_set,
        PinnableKind.SONG: await _a_song(temp_db),
    }[kind]

    await entity_state.set_pinned(kind, entity_id, actors.admin.id, pinned=True)
    await entity_state.set_pinned(kind, entity_id, actors.admin.id, pinned=False)

    rows = await temp_db.fetch_all(
        "SELECT subject_kind, kind, before, after FROM opinions WHERE subject_id = ? ORDER BY id",
        (entity_id,),
    )
    assert [
        (str(row["subject_kind"]), str(row["kind"]), row["before"], row["after"]) for row in rows
    ] == [
        (kind.value, "pin", None, 1),
        (kind.value, "pin", 1, 0),
    ]


@pytest.mark.integration
async def test_a_files_pin_goes_on_and_comes_off(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    on = await state.set_pinned(world.solo, actors.admin.id, True)
    assert (on.pinned, on.favorite) == (True, False)
    assert (await state.state_of(world.solo, actors.admin.id)).pinned is True

    off = await state.set_pinned(world.solo, actors.admin.id, False)
    assert off.pinned is False


@pytest.mark.integration
async def test_whether_a_file_was_started_or_finished_is_read_off_the_row(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    blank = await state.state_of(world.solo, actors.admin.id)
    assert (blank.started, blank.finished) == (False, False)

    started = await state.record_view(world.solo, actors.admin.id, watch_ms=1_000, completed=False)
    assert (started.started, started.finished) == (True, False)

    done = await state.record_view(world.solo, actors.admin.id, watch_ms=1_000, completed=True)
    assert (done.started, done.finished) == (False, True)


@pytest.mark.integration
async def test_a_sitting_with_nothing_in_it_writes_no_row_at_all(
    state: UserStateStore, world: World, actors: Actors, temp_db: Database
) -> None:
    blank = await state.record_watch_time(world.solo, actors.admin.id, watch_ms=0, resume_ms=None)

    assert blank == AssetUserState(asset_id=world.solo, user_id=actors.admin.id)
    rows = await temp_db.fetch_all(
        "SELECT 1 AS there FROM asset_user_state WHERE asset_id = ?", (world.solo,)
    )
    assert not rows


@pytest.mark.integration
async def test_where_somebody_got_to_is_kept_even_when_no_time_was_watched(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    kept = await state.record_watch_time(world.solo, actors.admin.id, watch_ms=0, resume_ms=120_000)
    assert kept.resume_ms == 120_000


@pytest.mark.parametrize(("watch_ms", "resume_ms"), [(-1, None), (0, -1)])
@pytest.mark.integration
async def test_a_sitting_that_ran_backwards_is_refused(
    state: UserStateStore, world: World, actors: Actors, watch_ms: int, resume_ms: int | None
) -> None:
    with pytest.raises(ValueError):
        await state.record_watch_time(
            world.solo, actors.admin.id, watch_ms=watch_ms, resume_ms=resume_ms
        )


@pytest.mark.integration
async def test_the_replay_curve_adds_up_across_sittings_and_is_per_user(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.add_replay_heat(world.solo, actors.admin.id, {2: 500, 5: 250})
    await state.add_replay_heat(world.solo, actors.admin.id, {2: 100})

    mine = await state.replay_heat(world.solo, actors.admin.id)
    assert (mine[2], mine[5]) == (600, 250)
    assert sum(mine) == 850, "time landed in a slice nobody played"
    assert not any(await state.replay_heat(world.solo, actors.guest.id))


@pytest.mark.integration
async def test_a_slice_nobody_can_have_played_is_dropped_rather_than_raised_on(
    state: UserStateStore, world: World, actors: Actors
) -> None:
    await state.add_replay_heat(
        world.solo, actors.admin.id, {-1: 900, HEAT_BUCKETS: 900, 0: 0, 1: 400}
    )

    curve = await state.replay_heat(world.solo, actors.admin.id)
    assert curve[1] == 400
    assert sum(curve) == 400


@pytest.mark.integration
async def test_a_sitting_with_nothing_playable_in_it_opens_no_write(
    state: UserStateStore, world: World, actors: Actors, temp_db: Database
) -> None:
    await state.add_replay_heat(world.solo, actors.admin.id, {HEAT_BUCKETS + 3: 900})

    rows = await temp_db.fetch_all(
        "SELECT 1 AS there FROM asset_replay_heat WHERE asset_id = ?", (world.solo,)
    )
    assert not rows


@pytest.mark.integration
async def test_a_curve_asked_for_with_an_id_that_is_not_one_is_a_flat_line(
    state: UserStateStore, actors: Actors
) -> None:
    assert await state.replay_heat("not-an-id", actors.admin.id) == [0] * HEAT_BUCKETS


@pytest.mark.integration
async def test_a_stored_slice_beyond_the_end_of_the_curve_is_left_out_of_it(
    state: UserStateStore, world: World, actors: Actors, temp_db: Database
) -> None:
    await state.add_replay_heat(world.solo, actors.admin.id, {1: 400})
    await temp_db.execute(
        "INSERT INTO asset_replay_heat (asset_id, user_id, bucket, watched_ms, updated_at)"
        " VALUES (?, ?, ?, ?, 0)",
        (world.solo, actors.admin.id, HEAT_BUCKETS + 2, 900),
    )

    curve = await state.replay_heat(world.solo, actors.admin.id)
    assert len(curve) == HEAT_BUCKETS
    assert sum(curve) == 400


_ONE_MINUTE_MS = 60_000

_ONE_HOUR_MS = 60 * 60 * 1000


def test_a_video_stopped_in_the_middle_is_resumed_there() -> None:
    assert resume_point(_ONE_HOUR_MS, 20 * 60 * 1000, minimum_ms=_ONE_MINUTE_MS) == 20 * 60 * 1000


def test_a_video_shorter_than_the_minimum_always_starts_at_the_beginning() -> None:
    assert resume_point(30_000, 15_000, minimum_ms=_ONE_MINUTE_MS) is None
    assert resume_point(30_000, 15_000, minimum_ms=0) == 15_000


def test_the_minimum_is_a_floor_not_a_range() -> None:
    assert resume_point(_ONE_MINUTE_MS, 30_000, minimum_ms=_ONE_MINUTE_MS) == 30_000
    assert resume_point(_ONE_MINUTE_MS - 1, 30_000, minimum_ms=_ONE_MINUTE_MS) is None


def test_barely_started_is_the_beginning() -> None:
    assert resume_point(_ONE_HOUR_MS, 2_000, minimum_ms=_ONE_MINUTE_MS) is None


def test_watched_to_the_end_starts_over() -> None:
    assert resume_point(_ONE_HOUR_MS, _ONE_HOUR_MS - 5_000, minimum_ms=_ONE_MINUTE_MS) is None
    assert resume_point(_ONE_HOUR_MS, _ONE_HOUR_MS, minimum_ms=_ONE_MINUTE_MS) is None


def test_the_edges_scale_with_the_length() -> None:
    ninety = 90_000
    assert resume_point(ninety, 4_000, minimum_ms=0) is None
    assert resume_point(ninety, 5_000, minimum_ms=0) == 5_000
    assert resume_point(ninety, 80_000, minimum_ms=0) == 80_000
    assert resume_point(ninety, 82_000, minimum_ms=0) is None


def test_something_with_no_timeline_has_no_place_in_it() -> None:
    assert resume_point(None, 5_000, minimum_ms=0) is None
    assert resume_point(0, 5_000, minimum_ms=0) is None


def test_no_position_reported_is_no_position_stored() -> None:
    assert resume_point(_ONE_HOUR_MS, None, minimum_ms=_ONE_MINUTE_MS) is None
    assert resume_point(_ONE_HOUR_MS, 0, minimum_ms=_ONE_MINUTE_MS) is None


def test_resuming_switched_off_has_no_place_in_anything() -> None:
    assert resume_point(_ONE_HOUR_MS, 20 * 60 * 1000, minimum_ms=None) is None


async def test_the_user_decides_whether_there_is_a_minimum_at_all() -> None:
    kept = {"playback.resume_enabled": True, "playback.resume_minimum_seconds": 180}

    async def reading(_user_id: str, key: str) -> Any:
        return kept[key]

    assert await resume_minimum_ms(reading, "someone") == 180_000

    kept["playback.resume_enabled"] = False
    assert await resume_minimum_ms(reading, "someone") is None

    kept["playback.resume_enabled"] = True
    kept["playback.resume_minimum_seconds"] = 0
    assert await resume_minimum_ms(reading, "someone") == 0


_RESUME_EDGES = [
    (_ONE_HOUR_MS, 20 * 60 * 1000, _ONE_MINUTE_MS),
    (30_000, 15_000, _ONE_MINUTE_MS),
    (30_000, 15_000, 0),
    (_ONE_MINUTE_MS, 30_000, _ONE_MINUTE_MS),
    (_ONE_MINUTE_MS - 1, 30_000, _ONE_MINUTE_MS),
    (_ONE_HOUR_MS, 2_000, _ONE_MINUTE_MS),
    (_ONE_HOUR_MS, _ONE_HOUR_MS - 5_000, _ONE_MINUTE_MS),
    (_ONE_HOUR_MS, _ONE_HOUR_MS, _ONE_MINUTE_MS),
    (90_000, 4_000, 0),
    (90_000, 5_000, 0),
    (90_000, 80_000, 0),
    (90_000, 82_000, 0),
    (100_000, 5_000, 0),
    (100_000, 5_001, 0),
    (100_000, 89_999, 0),
    (100_000, 90_000, 0),
    (None, 5_000, 0),
    (0, 5_000, 0),
    (_ONE_HOUR_MS, None, _ONE_MINUTE_MS),
    (_ONE_HOUR_MS, 0, _ONE_MINUTE_MS),
    (_ONE_HOUR_MS, 20 * 60 * 1000, None),
]


@pytest.mark.parametrize(("duration_ms", "position_ms", "minimum_ms"), _RESUME_EDGES)
def test_the_sql_form_of_the_rule_answers_exactly_what_the_function_does(
    duration_ms: int | None, position_ms: int | None, minimum_ms: int | None
) -> None:
    statement = (
        "SELECT "  # noqa: S608
        + RESUMING.format(duration="d", position="p", minimum="m")
        + " FROM t"
    )
    connect = sqlite3.connect  # nosemgrep: sift-no-database-driver-outside-kernel
    with closing(connect(":memory:")) as db:
        db.execute("CREATE TABLE t (d INTEGER, p INTEGER, m INTEGER)")
        db.execute(
            "INSERT INTO t (d, p, m) VALUES (?, ?, ?)", (duration_ms, position_ms, minimum_ms)
        )
        answered = db.execute(statement).fetchone()[0]  # nosemgrep: sift-no-string-built-sql

    assert answered is not None, "the predicate went NULL, so a negated filter would stop applying"
    wanted = resume_point(duration_ms, position_ms, minimum_ms=minimum_ms) is not None
    assert bool(answered) is wanted


async def test_a_library_at_content_version_24_gains_the_still_moment_with_every_still_unmeasured(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        today = schema._CREATE_ASSETS
        marker = today.index("The moment the tile's still was cut at")
        cut = today.rfind(",\n", 0, marker)
        await connection.execute(today[:cut] + "\n)")  # nosemgrep: sift-no-string-built-sql
        for table in (
            schema._CREATE_ASSET_LOCATIONS,
            schema._CREATE_DERIVATIVES,
            schema._CREATE_FILE_VERDICTS,
            schema._CREATE_ASSET_PROBES,
            schema._CREATE_OPINIONS,
        ):
            await connection.execute(table)
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 1)",
            ("01HX0000000000000000000009", "identity-9"),
        )
        await schema.initialize_content(connection, on_disk=24)

    (row,) = await temp_db.fetch_all("SELECT still_at_ms FROM assets")
    assert row["still_at_ms"] is None
    indexes = {
        str(one["name"])
        for one in await temp_db.fetch_all("SELECT name FROM pragma_index_list('assets')")
    }
    assert "ix_assets_still_unmeasured" not in indexes


@pytest.mark.integration
async def test_a_library_at_content_version_26_loses_the_hover_clips_cut_from_an_avif_cover(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot, settings: Any
) -> None:
    avif = place("accepted.gif", library_root, "clips/moving.avif")
    plain = place("accepted.mp4", library_root, "clips/plain.mp4")
    moving = await content_store.ingest(
        checked(avif, settings), root_id=library_root.id, rel_path="clips/moving.avif"
    )
    other = await content_store.ingest(
        checked(plain, settings), root_id=library_root.id, rel_path="clips/plain.mp4"
    )
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE assets SET media_type = 'gif', mime = 'image/avif' WHERE id = ?",
            (moving.asset.id,),
        )
    for one in (moving, other):
        await content_store.add_derivative(one.asset.id, DerivativeKind.THUMB, extension="jpg")
        await content_store.add_derivative(one.asset.id, DerivativeKind.PREVIEW, extension="mp4")
    async with temp_db.write() as connection:
        await schema.initialize_content(connection, on_disk=26)
        rows = await connection.execute_fetchall(
            "SELECT asset_id, kind FROM derivatives ORDER BY asset_id, kind"
        )
    kept = {(str(row[0]), str(row[1])) for row in rows}
    assert (moving.asset.id, "preview") not in kept
    assert (moving.asset.id, "thumb") in kept
    assert (other.asset.id, "preview") in kept
    assert (other.asset.id, "thumb") in kept


async def test_a_library_at_content_version_27_leaves_its_webp_and_heif_rows_to_be_read_again(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        for index, (name, kind, mime) in enumerate(
            (
                ("twirl.webp", "video", "image/webp"),
                ("renamed.bin", "video", "image/webp"),
                ("motion.avif", "image", None),
                ("phone.HEIC", "image", "image/heic"),
                ("holiday.mp4", "video", "video/mp4"),
                ("photo.jpg", "image", "image/jpeg"),
                (None, "image", None),
            )
        ):
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, mime, original_filename, added_at,"
                " classified_version) VALUES (?, ?, ?, ?, ?, 1, 1)",
                (f"01HX00000000000000000000{index:02d}", f"identity-{index}", kind, mime, name),
            )
        await schema.initialize_content(connection, on_disk=27)
        rows = await connection.execute_fetchall(
            "SELECT original_filename, classified_version FROM assets ORDER BY id"
        )
    left = {str(row[0]) for row in rows if row[1] < CLASSIFIER_VERSION}
    assert left == {"twirl.webp", "renamed.bin", "motion.avif", "phone.HEIC"}
    assert {row[1] for row in rows if str(row[0]) not in left} == {CLASSIFIER_VERSION}


async def test_a_library_at_content_version_28_reads_its_heif_stills_again(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        for index, (name, kind, mime) in enumerate(
            (
                ("phone.HEIC", "image", "image/heic"),
                ("still.avif", "image", "image/avif"),
                ("motion.avif", "gif", "image/avif"),
                ("holiday.mp4", "video", "video/mp4"),
                ("photo.jpg", "image", "image/jpeg"),
            )
        ):
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, mime, original_filename, added_at,"
                " classified_version, probed_at, phash) VALUES (?, ?, ?, ?, ?, 1, 2, 5, 'abcd')",
                (f"01HX00000000000000000000{index:02d}", f"identity-{index}", kind, mime, name),
            )
        await schema.initialize_content(connection, on_disk=28)
        rows = await connection.execute_fetchall(
            "SELECT original_filename, probed_at, phash FROM assets ORDER BY id"
        )
    again = {str(row[0]) for row in rows if row[1] is None and row[2] is None}
    assert again == {"phone.HEIC", "still.avif"}
    assert all(row[1] == 5 and row[2] == "abcd" for row in rows if str(row[0]) not in again)


async def test_a_library_at_content_version_41_offers_its_unread_files_again(
    temp_db: Database,
) -> None:
    blank = ("", "", "", "")
    files = (
        ("unread.jpg", "image", blank, None),
        ("unread.mp4", "video", blank, None),
        ("tried-again.jpg", "image", blank, ("fingerprints", 1)),
        ("no-thumbnail.jpg", "image", blank, ("thumbnails", 0)),
        ("refused.jpg", "image", blank, ("fingerprints", 0)),
        ("small.mp4", "video", ("abcd", "ef", "", "12"), None),
    )
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        for index, (name, kind, prints, mark) in enumerate(files):
            asset_id = f"01HX00000000000000000000{index:02d}"
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at,"
                " phash, videohash, oshash, video_phash) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)",
                (asset_id, f"identity-{index}", kind, name, *prints),
            )
            if mark is not None:
                await connection.execute(
                    "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                    " VALUES (?, ?, 'not_decodable', 'no', ?, 1)",
                    (asset_id, *mark),
                )
        await schema.initialize_content(connection, on_disk=41)
        rows = await connection.execute_fetchall(
            "SELECT original_filename, phash, videohash, oshash, video_phash FROM assets"
        )
    now = {str(row[0]): tuple(row[1:]) for row in rows}
    nobody_looked = (None, None, None, None)
    again = ("unread.jpg", "unread.mp4", "tried-again.jpg", "no-thumbnail.jpg")
    assert {now[name] for name in again} == {nobody_looked}
    assert now["refused.jpg"] == blank
    assert now["small.mp4"] == ("abcd", "ef", "", "12")


async def test_a_library_at_content_version_25_loses_the_index_over_the_unmeasured_stills(
    temp_db: Database,
) -> None:
    listed = "SELECT name FROM pragma_index_list('assets')"
    async with temp_db.write() as connection:
        await schema.initialize_library(connection, on_disk=0)
        await schema.initialize_content(connection, on_disk=0)
        assert "ix_assets_still_unmeasured" not in {
            str(row[0]) for row in await connection.execute_fetchall(listed)
        }
        await connection.execute(
            "CREATE INDEX ix_assets_still_unmeasured ON assets(id) WHERE still_at_ms IS NULL"
        )
        await schema.initialize_content(connection, on_disk=25)
        assert "ix_assets_still_unmeasured" not in {
            str(row[0]) for row in await connection.execute_fetchall(listed)
        }


async def test_a_library_at_content_version_40_gains_when_a_copy_was_last_played(
    temp_db: Database, content_store: ContentStore
) -> None:
    _ = content_store
    async with temp_db.write() as connection:
        await connection.execute("DROP INDEX IF EXISTS ix_derivatives_copies")
        await connection.execute("ALTER TABLE derivatives DROP COLUMN played_at")
        await schema.initialize_content(connection, on_disk=40)
        columns = await connection.execute_fetchall("PRAGMA table_info(derivatives)")
        assert "played_at" in {str(row[1]) for row in columns}
        await schema.initialize_content(connection, on_disk=40)
