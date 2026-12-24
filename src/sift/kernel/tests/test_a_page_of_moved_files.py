# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of moved files is placed in as many trips to the writer's thread whatever it holds."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from typing import Any

import pytest

from sift.kernel.content import ContentStore, Location
from sift.kernel.content.identity_places import MovedFile
from sift.kernel.db import Database, IntegrityError
from sift.kernel.db_judged import _JudgedWriter
from sift.kernel.db_writer import PagePacer
from sift.kernel.ingress import ALLOWED_MEDIA
from sift.testing.fixtures import LibraryRoot

pytestmark = pytest.mark.integration


class Told(PagePacer):
    """Pages of `size`; what the pacer was told each held."""

    def __init__(self, size: int) -> None:
        super().__init__(size, most=size, least=size)
        self.told: list[float] = []

    def held(self, held_ms: float, *, carried: int | None = None) -> None:
        self.told.append(held_ms)


async def recorded(store: ContentStore, root: LibraryRoot, count: int) -> list[Location]:
    """This many files, each recorded once, in the folder `old`."""
    found = []
    for n in range(count):
        asset, _new = await store.upsert_asset(
            digest=f"{n:064x}", media=ALLOWED_MEDIA[0], size_bytes=n + 1
        )
        found.append(
            await store.add_location(
                asset_id=asset.id,
                root_id=root.id,
                rel_path=f"old/{n}.mp4",
                size_bytes=n + 1,
                mtime=n,
            )
        )
    return found


def moved(was: Location, rel_path: str) -> MovedFile:
    return MovedFile(was.asset_id, was.root_id, rel_path, None, 1, 1, left=[was])


def to_new(places: Sequence[Location]) -> list[MovedFile]:
    return [moved(was, was.rel_path.replace("old/", "new/")) for was in places]


async def test_a_page_costs_as_many_trips_whatever_it_holds(
    content_store: ContentStore, library_root: LibraryRoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    places = await recorded(content_store, library_root, 21)
    real: Any = _JudgedWriter._execute
    trips = 0

    async def counted(self: _JudgedWriter, *args: Any) -> Any:
        nonlocal trips
        trips += 1
        return await real(self, *args)

    monkeypatch.setattr(_JudgedWriter, "_execute", counted)
    taken = []
    for page in (places[:1], places[1:]):
        trips = 0
        assert len(await content_store.place_unread(to_new(page), pacer=Told(len(page)))) == len(
            page
        )
        taken.append(trips)

    assert taken[0] == taken[1], "a file adds no trip"


async def test_the_pages_shrink_where_the_database_itself_is_slow(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    """At 10 ms a file, two files hold the writer for as long as a page aims to."""
    places = await recorded(content_store, library_root, 20)
    async with temp_db.write() as connection:
        await connection.create_function("slowly", 0, lambda: time.sleep(0.01))
    sizes = []

    class Seen(PagePacer):
        def held(self, held_ms: float, *, carried: int | None = None) -> None:
            sizes.append(self.size)
            super().held(held_ms, carried=carried)

    await content_store.place_unread(
        to_new(places), pacer=Seen(8, most=200), record=lambda *_: ("SELECT slowly()", ())
    )

    assert sizes[0] == 8
    assert len(sizes) > 3 and max(sizes[1:]) <= 2


async def test_the_wait_for_a_turn_at_the_writer_is_not_told_as_a_hold(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    places = await recorded(content_store, library_root, 1)
    holding = asyncio.Event()

    async def hold() -> None:
        async with temp_db.write():
            holding.set()
            await asyncio.sleep(1.0)

    other = asyncio.create_task(hold())
    await holding.wait()
    pacer = Told(1)
    await content_store.place_unread(to_new(places), pacer=pacer)
    await other

    assert len(pacer.told) == 1 and pacer.told[0] < 500


async def test_a_page_that_fails_part_way_places_none_of_its_files(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    """The page before it stays placed: each page is its own transaction."""
    places = await recorded(content_store, library_root, 6)
    fails_at = places[4].id

    def record(was: Location, now: Location, at: int) -> tuple[str, tuple[Any, ...]]:
        if was.id == fails_at:
            return "INSERT INTO library_roots (id) VALUES (NULL)", ()
        return "SELECT 1", ()

    with pytest.raises(IntegrityError):
        await content_store.place_unread(to_new(places), pacer=Told(3), record=record)

    rows = await temp_db.fetch_all("SELECT rel_path FROM asset_locations ORDER BY rel_path")
    assert [row["rel_path"] for row in rows] == [
        *(f"new/{n}.mp4" for n in range(3)),
        *(f"old/{n}.mp4" for n in range(3, 6)),
    ]


async def test_a_file_takes_the_place_an_earlier_one_of_its_page_left(
    content_store: ContentStore, library_root: LibraryRoot, temp_db: Database
) -> None:
    first, second = await recorded(content_store, library_root, 2)

    await content_store.place_unread(
        [moved(first, "new/0.mp4"), moved(second, first.rel_path)], pacer=Told(2)
    )

    rows = await temp_db.fetch_all("SELECT id, rel_path FROM asset_locations")
    assert {row["id"]: row["rel_path"] for row in rows} == {
        first.id: "new/0.mp4",
        second.id: first.rel_path,
    }
