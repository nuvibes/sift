# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    MADE_BY_A_PERSON,
    Repository,
    Viewer,
    seed_site_username,
)
from sift.kernel.db import Database
from sift.slices.suggestions.naming import (
    one_post,
    posted_in_filename,
    posts_among,
)
from sift.slices.suggestions.queue import FiledFromFilenamesQueue
from sift.slices.suggestions.service import (
    MadeSet,
    PostSets,
    SuggestionService,
)
from sift.slices.suggestions.store import Store
from sift.slices.suggestions.tests.conftest import (
    FakeFaces,
    FakePreferences,
    Library,
)
from sift.slices.suggestions.tests.test_filenames import _RECEIPTS, filings_of, posts_of
from sift.slices.workbench.store import Store as DecisionStore

_FIRST = "orla_fennimore_3141592653_2718281828459045235_56432312663.jpg"


@pytest.fixture
async def decisions(temp_db: Database) -> DecisionStore:
    return DecisionStore(temp_db)


_SECOND = "orla_fennimore_3141592653_2718281828459045238_56432312663.jpg"


_LATER = "orla_fennimore_3141680302_2718281828459055326_56432312663.jpg"


class TestWhatWasPostedTogether:
    def test_the_account_and_the_second_are_what_two_files_must_share(self) -> None:
        first, second = posted_in_filename(_FIRST), posted_in_filename(_SECOND)
        assert first is not None and second is not None
        assert one_post(first) == one_post(second)

    def test_the_nineteen_digit_number_is_the_files_own_and_never_shared(self) -> None:
        first, second = posted_in_filename(_FIRST), posted_in_filename(_SECOND)
        assert first is not None and second is not None
        assert first.media != second.media

    def test_a_later_post_by_the_same_account_is_a_different_post(self) -> None:
        first, later = posted_in_filename(_FIRST), posted_in_filename(_LATER)
        assert first is not None and later is not None
        assert one_post(first) != one_post(later)
        assert first.where == later.where

    def test_it_groups_by_account_then_by_post(self) -> None:
        readings = [
            (asset_id, posted_in_filename(name))
            for asset_id, name in (("a", _SECOND), ("b", _FIRST), ("c", _LATER))
        ]
        found = posts_among((one, two) for one, two in readings if two is not None)

        [(where, posts)] = found.items()
        assert where.name == "orla_fennimore"
        assert where.site == "Instagram"
        assert posts == {"3141592653": ["b", "a"], "3141680302": ["c"]}

    def test_one_file_in_two_places_is_one_file_in_its_post(self) -> None:
        one = posted_in_filename(_FIRST)
        assert one is not None
        assert posts_among([("a", one), ("a", one)]) == {one.where: {one.saved: ["a"]}}


class TestThePostIsWrittenDown:
    async def test_two_files_of_one_post_are_filed_under_the_same_post(
        self,
        service: SuggestionService,
        temp_db: Database,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        first = await add_file(library, f"Unsorted/{_FIRST}")
        second = await add_file(library, f"Unsorted/{_SECOND}")
        later = await add_file(library, f"Unsorted/{_LATER}")

        assert await service.file_from_filenames() == 3

        assert await posts_of(temp_db, first.asset.id) == ["3141592653"]
        assert await posts_of(temp_db, second.asset.id) == ["3141592653"]
        assert await posts_of(temp_db, later.asset.id) == ["3141680302"]

    async def test_a_post_this_library_has_already_seen_part_of_is_not_stamped_again(
        self,
        service: SuggestionService,
        temp_db: Database,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        first = await add_file(library, f"Unsorted/{_FIRST}")
        assert await service.file_from_filenames() == 1
        assert await posts_of(temp_db, first.asset.id) == ["3141592653"]

        second = await add_file(library, f"Unsorted/{_SECOND}")
        assert await service.file_from_filenames() == 1

        assert await posts_of(temp_db, second.asset.id) == [None]
        assert await filings_of(temp_db, second.asset.id) == await filings_of(
            temp_db, first.asset.id
        )


_PICTURES = [
    f"orla_fennimore_3141592653_304648327269533132{n}_56432312663.jpg" for n in (1, 2, 3, 4)
]


class _Sets:
    def __init__(self, *, refuse: bool = False) -> None:
        self.made: list[tuple[tuple[str, ...], str]] = []
        self.forgotten: list[str] = []
        self._refuse = refuse

    async def derive(self, asset_ids: Sequence[str], name: str) -> MadeSet | None:
        if self._refuse or len(asset_ids) < 3:
            return None
        self.made.append((tuple(asset_ids), name))
        return MadeSet(id=f"set-{len(self.made)}", name=name)

    async def forget(self, photo_set_id: str, by: object) -> None:
        self.forgotten.append(photo_set_id)


def _with_sets(
    store: Store,
    access: Repository,
    faces: FakeFaces,
    preferences: FakePreferences,
    decisions: DecisionStore,
    sets: _Sets,
) -> SuggestionService:
    return SuggestionService(
        store=store,
        access=access,
        faces=faces,
        preferences=preferences,
        recorder=decisions,
        sets=PostSets(derive=sets.derive, forget=sets.forget),
    )


class TestAPostBecomesAPhotoSet:
    async def test_four_pictures_of_one_post_are_offered_as_a_set_in_the_posted_order(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        landed = {
            name: await add_file(library, f"Unsorted/{name}")
            for name in (_PICTURES[3], _PICTURES[0], _PICTURES[2], _PICTURES[1])
        }

        assert await service.file_from_filenames() == 4

        [(asset_ids, name)] = sets.made
        assert list(asset_ids) == [landed[one].asset.id for one in _PICTURES]
        assert name == "orla_fennimore"

    async def test_a_set_carries_its_own_undo_and_the_filings_keep_theirs(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        admin: Viewer,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        added = [await add_file(library, f"Unsorted/{one}") for one in _PICTURES]
        await service.file_from_filenames()

        queue = FiledFromFilenamesQueue(service)
        records, _ = await decisions.recent(limit=10, offset=0)
        about_the_set = [one for one in records if '"post_set"' in one.payload]
        assert len(about_the_set) == 1

        put_back = await queue.reverse(admin, about_the_set[0].id, about_the_set[0].payload)
        assert put_back is True

        assert sets.forgotten == ["set-1"]
        for one in added:
            assert await filings_of(store.database, one.asset.id) != []

    async def test_a_post_that_makes_no_set_writes_no_record_about_one(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets(refuse=True)
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        for one in _PICTURES:
            await add_file(library, f"Unsorted/{one}")

        assert await service.file_from_filenames() == 4

        assert sets.made == []
        records, _ = await decisions.recent(limit=10, offset=0)
        assert [one for one in records if '"post_set"' in one.payload] == []


class TestAPostSetWithNoRecord:
    async def test_a_service_that_records_nothing_still_makes_the_set(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        temp_db: Database,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = SuggestionService(
            store=store,
            access=access,
            faces=faces,
            preferences=preferences,
            sets=PostSets(derive=sets.derive, forget=sets.forget),
        )
        for one in _PICTURES:
            await add_file(library, f"Unsorted/{one}")

        assert await service.file_from_filenames() == 4

        assert len(sets.made) == 1
        assert await temp_db.fetch_all(_RECEIPTS) == []


class TestCatchingUpOnPostsFiledBefore:
    async def test_it_reads_the_names_again_and_makes_the_set(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        added = [await add_file(library, f"Unsorted/{one}") for one in _PICTURES]
        await service.file_from_filenames()
        sets.made.clear()
        async with store.write() as connection:
            await connection.execute("UPDATE asset_usernames SET post_id = NULL")

        assert await service.group_filings_into_posts() == 1

        [(asset_ids, name)] = sets.made
        assert list(asset_ids) == [one.asset.id for one in added]
        assert name == "orla_fennimore"
        assert await posts_of(store.database, added[0].asset.id) == ["3141592653"]

    async def test_it_converges(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        for one in _PICTURES:
            await add_file(library, f"Unsorted/{one}")
        await service.file_from_filenames()
        async with store.write() as connection:
            await connection.execute("UPDATE asset_usernames SET post_id = NULL")
        assert await service.group_filings_into_posts() == 1

        assert await service.group_filings_into_posts() == 0

    async def test_a_stamp_that_is_no_moment_is_read_again_and_makes_no_set(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        added = [
            await add_file(
                library,
                f"Unsorted/orla_fennimore_0000000000_304648327269533132{n}_56432312663.jpg",
            )
            for n in (1, 2, 3)
        ]
        assert await service.file_from_filenames() == 3

        assert await service.group_filings_into_posts() == 0

        assert sets.made == []
        assert await posts_of(store.database, added[0].asset.id) == [None]

    async def test_a_post_whose_files_were_moved_to_another_username_is_left_alone(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        temp_db: Database,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        added = [await add_file(library, f"Unsorted/{one}") for one in _PICTURES]
        await service.file_from_filenames()
        sets.made.clear()
        _, elsewhere = await seed_site_username(
            temp_db, site="Instagram", name="someone_else", made=MADE_BY_A_PERSON
        )
        async with store.write() as connection:
            await connection.execute("UPDATE asset_usernames SET post_id = NULL")
            await connection.execute(
                "UPDATE asset_usernames SET username_id = ? WHERE asset_id = ?",
                (elsewhere, added[0].asset.id),
            )

        assert await service.group_filings_into_posts() == 0

        assert sets.made == []
        assert await posts_of(store.database, added[1].asset.id) == [None]

    async def test_a_post_the_set_maker_refuses_is_written_down_and_makes_no_set(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        added = [await add_file(library, f"Unsorted/{one}") for one in _PICTURES]
        await service.file_from_filenames()
        async with store.write() as connection:
            await connection.execute("UPDATE asset_usernames SET post_id = NULL")
        refusing = _with_sets(store, access, faces, preferences, decisions, _Sets(refuse=True))

        assert await refusing.group_filings_into_posts() == 0

        assert await posts_of(store.database, added[0].asset.id) == ["3141592653"]

    async def test_the_scan_catches_up_on_posts_filed_before(
        self,
        store: Store,
        access: Repository,
        faces: FakeFaces,
        preferences: FakePreferences,
        decisions: DecisionStore,
        library: Library,
        add_file: Callable[..., Any],
    ) -> None:
        sets = _Sets()
        service = _with_sets(store, access, faces, preferences, decisions, sets)
        for one in _PICTURES:
            await add_file(library, f"Unsorted/{one}")
        await service.file_from_filenames()
        sets.made.clear()
        async with store.write() as connection:
            await connection.execute("UPDATE asset_usernames SET post_id = NULL")

        await service.rebuild()

        assert len(sets.made) == 1
