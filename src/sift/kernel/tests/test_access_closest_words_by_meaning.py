# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's search by meaning, the model's files OR the words', answered from their own word
list: the same page and total as the words matched in place, without a walk of every file they
see for each search."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    SIMILARITY,
    AllOf,
    AnyOf,
    AssetFilter,
    Effect,
    Not,
    ObjectType,
    Repository,
    Viewer,
    Where,
    fts_contains,
    fts_match,
    index_assets,
)
from sift.kernel.access.repository.read_files import FileReads, words_of
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.slices.search.filters import FilterCompiler
from sift.testing.fixtures import Actors
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

#: The guest's own text walk, which a list stands in for.
_WALKED_WORDS = "assets_fts_rows"


async def _file(db: Database, root_id: str, name: str, at: int) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, size_bytes, added_at)"
        " VALUES (?, ?, 'video', ?, ?, ?)",
        (asset_id, f"digest-{asset_id}", name, 1000 + at, _EPOCH + at),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root_id, name, name, _EPOCH, _EPOCH),
    )
    return asset_id


class Library:
    def __init__(self, db: Database, access: Repository, guest: Viewer, root_id: str) -> None:
        self.db, self.access, self.guest, self.root_id = db, access, guest, root_id
        self.made = 0
        self.near: list[str] = []
        self.worded: list[str] = []

    async def add(self, names: Sequence[str], *, shared: bool) -> list[str]:
        made = []
        for name in names:
            self.made += 1
            made.append(await _file(self.db, self.root_id, name, self.made))
        await index_assets(self.db, rebuild=True)
        if shared:
            for asset_id in made:
                await self.access.grant(ObjectType.ITEM, asset_id, self.guest.id, Effect.SHARE)
        return made


@pytest.fixture
async def library(access: Repository, actors: Actors, temp_db: Database) -> Library:
    """One shared file for each of two words, forty kept files holding the first, files the guest
    is shown that hold neither, and the model's files: three of theirs and one kept."""
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    made = Library(temp_db, access, actors.guest, root_id)
    made.worded = await made.add(["zqxv shared.mp4", "zqxw shared.mp4"], shared=True)
    await made.add([f"zqxv kept {n}.mp4" for n in range(40)], shared=False)
    plain = await made.add([f"plain {n}.mp4" for n in range(20)], shared=True)
    (kept,) = await made.add(["near kept.mp4"], shared=False)
    made.near = [*plain[:3], kept]
    return made


def _by_meaning(words: str, near: Sequence[str]) -> AssetFilter:
    """The words as a search by meaning writes them: the model's files, or the words'."""
    halves = (("text_match", fts_match), ("text_contains", fts_contains))
    text = AllOf(tuple(Where(key) for key, half in halves if half(words) is not None))
    named = Where("assets", tuple(near))
    return AssetFilter(
        where=AllOf((AllOf(), AnyOf((named, text)))),
        text=words,
        neighbours=tuple((asset_id, at / 10) for at, asset_id in enumerate(near)),
    )


async def _page(
    db: Database, viewer: Viewer, asked: AssetFilter, sort: str, *, listed: bool
) -> tuple[int, list[str], int, int, list[str]]:
    """The steps of a page and its total, the page's ids, total and bytes, and every statement."""
    counted = Counted(db.path)
    reads = FileReads(cast(Any, counted), cast(Any, None))
    try:
        words = await reads.word_matches(viewer, asked) if listed else None
        page = await reads.visible_assets(
            viewer, limit=2, asset_filter=asked, sort=sort, words=words
        )
        if listed:
            assert words is not None
        ids = [item.asset.id for item in page.items]
        return counted.steps, ids, page.total, page.total_bytes, counted.texts
    finally:
        counted.connection.close()


def test_the_words_beside_the_models_files_are_one_list() -> None:
    asked = _by_meaning("zqxv ab", ["x"])
    assert words_of(asked) == ("zqxv ab", ("text_contains", "text_match"))
    # Words asked in two places, or beside something else on their side, stay where they are.
    twice = AssetFilter(where=AllOf((Where("text_match"), asked.where)), text="zqxv ab")
    beside = AssetFilter(
        where=AnyOf((Where("assets", ("x",)), AllOf((Where("text_match"), Where("rated"))))),
        text="zqxv",
    )
    assert words_of(twice) is None and words_of(beside) is None


@pytest.mark.parametrize("sort", [SIMILARITY, "relevance", "newest"])
async def test_a_guest_is_shown_the_same_page_from_their_list(
    actors: Actors, library: Library, temp_db: Database, sort: str
) -> None:
    asked = _by_meaning("zqxv", library.near)
    _, ids, total, size, texts = await _page(temp_db, actors.guest, asked, sort, listed=True)
    _, before, total_before, size_before, walked = await _page(
        temp_db, actors.guest, asked, sort, listed=False
    )
    assert (ids, total, size) == (before, total_before, size_before)
    # The shared match and the model's three files they are shown; never the kept one.
    assert total == 4
    assert not any(_WALKED_WORDS in text for text in texts)
    assert any(_WALKED_WORDS in text for text in walked)


@pytest.mark.parametrize("left_out", [False, True])
async def test_a_condition_beside_the_words_still_holds_for_the_models_files(
    actors: Actors, library: Library, temp_db: Database, left_out: bool
) -> None:
    """The list holds the words' files that pass a tag beside them; the tag, asked for or left
    out, stays where it is asked, so the model's files are held to it too."""
    tag_id = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, 'harbour', ?)", (tag_id, _EPOCH)
    )
    for asset_id in (library.worded[0], library.near[0]):
        await temp_db.execute(
            "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 0)",
            (asset_id, tag_id),
        )
    meant = _by_meaning("zqxv", library.near)
    tagged = Where("tags", (tag_id,))
    asked = replace(meant, where=AllOf((meant.where, Not(tagged) if left_out else tagged)))
    listed = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=True)
    in_place = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=False)
    assert listed[1:4] == in_place[1:4]
    passing = library.near[1:3] if left_out else [library.worded[0], library.near[0]]
    assert sorted(listed[1]) == sorted(passing) and listed[2] == 2


async def test_a_guests_search_by_meaning_costs_no_walk_of_every_file_per_search(
    actors: Actors, library: Library, temp_db: Database
) -> None:
    """Nine times the files they are shown adds under a quarter of what the words matched in place
    cost for each one; and words the guest holds as few of cost what words held by many kept
    files cost."""
    asked = _by_meaning("zqxv", library.near)
    small = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=True)
    in_place = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=False)
    await library.add([f"other {n}.mp4" for n in range(180)], shared=True)
    large = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=True)
    walked = await _page(temp_db, actors.guest, asked, SIMILARITY, listed=False)
    assert large[1:4] == walked[1:4] and large[2] == small[2]
    grown, walked_grown = large[0] - small[0], walked[0] - in_place[0]
    assert 4 * grown < walked_grown, f"{grown} steps more from the list, {walked_grown} in place"
    other = await _page(
        temp_db, actors.guest, _by_meaning("zqxw", library.near), SIMILARITY, listed=True
    )
    assert other[2] == large[2] and other[0] == large[0]


class _Model:
    """A model naming the guest's files first, then ids of nothing, as many as it is asked."""

    def __init__(self, near: Sequence[str]) -> None:
        self._near = list(near)

    async def neighbours(
        self, text: str, *, limit: int, asker: Any = None
    ) -> tuple[tuple[str, float], ...]:
        padded = [*self._near, *(new_id() for _ in range(limit))][:limit]
        return tuple((asset_id, at / 1000) for at, asset_id in enumerate(padded))


async def test_the_reach_of_a_search_by_meaning_reads_the_guests_list_once(
    actors: Actors, library: Library, temp_db: Database
) -> None:
    """Every step of the widening counts its reach off one list, matched on the first."""
    counted = Counted(temp_db.path)
    # The whole repository, as the compiler is given: it asks more of it than the reads of files.
    reads = Repository(cast(Any, counted), cast(Any, None))
    try:
        compiler = FilterCompiler(cast(Any, reads), semantic=cast(Any, _Model(library.near)))
        narrowed = await compiler.narrow(actors.guest, {"q": "zqxv"}, by_meaning=True, need=50)
        asked = narrowed.asset_filter
        texts = list(counted.texts)
        listed = await reads.word_matches(actors.guest, asked)
        reached = await reads.reaches(actors.guest, asked, at_most=50, words=listed)
        in_place = await reads.reaches(actors.guest, asked, at_most=50)
    finally:
        counted.connection.close()
    reaches = [text for text in texts if "LIMIT :most" in text]
    assert len(reaches) == 2 and not any(_WALKED_WORDS in text for text in reaches)
    assert len([text for text in texts if "viewer_words_" in text]) == 1
    assert not narrowed.complete
    assert reached == in_place == 4


async def test_a_search_under_a_person_a_guest_is_shown_nothing_of_reaches_no_file(
    actors: Actors, library: Library, temp_db: Database
) -> None:
    """She is on a kept file alone: the guest's reach is none, and the admin's is that file."""
    person = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at)"
        " VALUES (?, 'Neve Arbor', 'neve arbor', ?)",
        (person, _EPOCH),
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (library.near[-1], person)
    )
    meant = _by_meaning("zqxv", library.near)
    asked = replace(meant, where=AllOf((meant.where, Where("people", (person,)))))
    assert await library.access.reaches(actors.guest, asked, at_most=50) == 0
    assert await library.access.reaches(actors.admin, asked, at_most=50) == 1
