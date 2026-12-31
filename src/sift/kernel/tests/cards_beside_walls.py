# SPDX-License-Identifier: AGPL-3.0-or-later
"""A card of every kind over one set of files, and each of its numbers held to the rows of the wall
it opens, both read in one instant: what the tests of a merge under way ask all through it."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any, Final, cast

from sift.kernel.access import (
    Concealment,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    related_filter,
    visibility,
    visibility_refill,
)
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted
from sift.testing.writes import some_files

#: What a merge can take away, by the wall that lists it.
WALLS: Final = ("people", "sites", "songs")
#: Those walls' cells on each kind of card.
_CELLS: Final = {
    "person": ("sites", "songs"),
    "site": ("sites_within", "people", "songs"),
    "tag": WALLS,
    "collection": WALLS,
    "photo_set": ("people", "sites"),
    "song": ("people", "sites"),
}
_EVERY = 200
#: Between two samples, while the merge moves its pages.
APART = 0.02

_ROOT = "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)"
_COPY = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)"
)
_NAMED = {
    "person": "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "site": "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "tag": "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "collection": "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "photo_set": "INSERT INTO photo_sets (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    "song": "INSERT INTO songs (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
}
_ON = {
    "person": "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
    "username": "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
    "tag": "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
    "collection": "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
    "photo_set": "INSERT INTO photo_set_items (asset_id, photo_set_id) VALUES (?, ?)",
    "song": "INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)",
}
_USERNAME = (
    "INSERT INTO usernames (id, site_id, person_id, name, name_sort, created_at)"
    " VALUES (?, ?, ?, ?, ?, 0)"
)
_CARRIES = {
    "person": "INSERT INTO person_tags (person_id, tag_id) VALUES (?, ?)",
    "site": "INSERT INTO site_tags (site_id, tag_id) VALUES (?, ?)",
}


class Shelf:
    """Two things of one kind about to be merged, and a card of every kind over their files.

    The one going has most files, the one kept the last `kept`, half of them on both unless a file
    holds one of the kind. A tag over the first half reaches the one kept only as files move, and
    a tag on no file is carried by the one going itself."""

    def __init__(self, database: Database, kind: str) -> None:
        self.database = database
        self.kind = kind
        self.going = new_id()
        self.kept = new_id()
        self.files: list[str] = []
        self.cards: list[tuple[str, str]] = []

    async def build(self, *, files: int, kept: int, hidden: int, actors: Actors) -> Shelf:
        both = 0 if self.kind == "song" else kept // 2
        self.files = await some_files(self.database, files + kept - both)
        first, last = self.files[:files], self.files[-kept:]
        root = new_id()
        async with self.database.write() as connection:
            await connection.execute(_ROOT, (root, "shelf", "/library/shelf"))
            await connection.executemany(
                _COPY, [(new_id(), one, root, f"{one}.jpg", f"{one}.jpg") for one in self.files]
            )
        for one in first[:hidden]:
            await hide(self.database, "asset", one, actors.admin.id)
        await Repository(self.database, cast(ContentStore, None)).grant(
            ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE
        )

        network, alone = await self._named("site", "reef"), await self._named("site", "shore")
        on_alone = await self._username(alone, "cy")
        await self._put("username", on_alone, self.files)
        for card in ("tag", "collection", "photo_set", "person"):
            await self._put(card, await self._card(card, f"a {card}"), self.files)
        await self._put("tag", await self._card("tag", "half"), first[: files // 2])
        await self._card("tag", "carried")
        self.cards += [("site", network), ("site", alone)]
        if self.kind != "song":
            await self._put("song", await self._card("song", "a song"), self.files)

        await self._named(self.kind, "Bryn C", self.going)
        await self._named(self.kind, "Bryn Calloway", self.kept)
        if self.kind == "site":
            await self._two_sites(network, first, last)
        else:
            await self._put(self.kind, self.going, first)
            await self._put(self.kind, self.kept, last)
        if self.kind == "person":
            # Somebody with a username on a Site is one of its people, files or none.
            await self._username(network, "bryn", person=self.going)
        if self.kind in _CARRIES:
            for _card, tag in [one for one in self.cards if one[0] == "tag"]:
                await self.database.execute(_CARRIES[self.kind], (self.going, tag))
        await settled(self.database)
        return self

    async def _two_sites(self, network: str, first: list[str], last: list[str]) -> None:
        """Both in one network; a username on both, whose files move in pages, and one that moves
        whole."""
        await self.database.execute(
            "UPDATE sites SET parent_id = ? WHERE id IN (?, ?)", (network, self.going, self.kept)
        )
        whole = len(first) // 6
        twin, moves = (
            await self._username(self.going, "bryn"),
            await self._username(self.going, "c"),
        )
        await self._put("username", twin, first[whole:])
        await self._put("username", moves, first[:whole])
        await self._put("username", await self._username(self.kept, "bryn"), last)

    async def _named(self, kind: str, name: str, one: str | None = None) -> str:
        found = one or new_id()
        await self.database.execute(_NAMED[kind], (found, name, name.lower()))
        return found

    async def _card(self, kind: str, name: str) -> str:
        self.cards.append((kind, await self._named(kind, name)))
        return self.cards[-1][1]

    async def _username(self, site: str, name: str, *, person: str | None = None) -> str:
        one = new_id()
        await self.database.execute(_USERNAME, (one, site, person, name, name))
        return one

    async def _put(self, kind: str, one: str, files: list[str]) -> None:
        async with self.database.write() as connection:
            await connection.executemany(_ON[kind], [(file, one) for file in files])


async def settled(database: Database) -> None:
    """Nothing a write left owed is still to be counted."""
    while await visibility_refill.next_page(database):
        pass


def readers(actors: Actors) -> dict[str, Viewer]:
    """An admin with Hidden shut, with its tiles drawn locked, and open; and a guest."""
    return {
        "admin": actors.admin,
        "admin, locked tiles": replace(actors.admin, concealment=Concealment.PLACEHOLDER),
        "admin, Hidden open": replace(actors.admin, show_hidden=True),
        "guest": actors.guest,
    }


@contextmanager
def one_instant(database: Database) -> Iterator[Repository]:
    """The reads of one moment: a page of a merge landing between two of them is in neither."""
    counted = Counted(database.path)
    counted.connection.set_progress_handler(None, 0)
    try:
        counted.connection.execute("BEGIN")
        yield Repository(cast(Database, counted), cast(ContentStore, None))
    finally:
        counted.connection.close()


async def _page(access: Repository, viewer: Viewer, wall: str, **narrowed: Any) -> tuple[Any, ...]:
    reads: dict[str, Callable[..., Coroutine[Any, Any, Any]]] = {
        "people": access.suggest_people,
        "sites": access.list_sites,
        "songs": access.list_songs,
    }
    page = await reads[wall](viewer, limit=_EVERY, **narrowed)
    # Nothing on a page says nothing of its total.
    assert len(page.items) == page.total, (wall, narrowed, page.total)
    return tuple(one.id for one in page.items)


async def beside(access: Repository, viewer: Viewer, shelf: Shelf) -> dict[tuple[str, ...], int]:
    """Every number a card or a wall's total says, each asserted to be its rows and none of them
    the one going; by the card and its cell, and by the wall."""
    said: dict[tuple[str, ...], int] = {}
    for wall in WALLS:
        listed = await _page(access, viewer, wall)
        said[(wall,)] = len(listed)
        assert shelf.going not in listed or not await _marked(access)
    for kind, one in shelf.cards:
        cells = (await access.card_counts(viewer, kind, [one]))[one]
        for cell in _CELLS[kind]:
            if cell == "sites_within":
                listed = await _page(access, viewer, "sites", parent=one)
            else:
                listed = await _page(
                    access, viewer, cell, asset_filter=related_filter(**{kind: one})
                )
            assert cells[cell] == len(listed), (kind, one, cell, cells[cell], len(listed))
            said[(kind, one, cell)] = len(listed)
    return said


async def _marked(access: Repository) -> bool:
    return await access._db.fetch_one("SELECT 1 FROM merging LIMIT 1") is not None


async def through(
    shelf: Shelf,
    actors: Actors,
    begin: Callable[[], Coroutine[Any, Any, Any]],
    carry_out: Callable[[], Coroutine[Any, Any, int]],
) -> int:
    """The merge, every reader asked before it, at its press and after it, and one reader after
    another all through it; how many samples were taken between the press and the end. The moment
    between its last write and the pages that count what that write left is no sample: a guest's
    total is one too high there (`test_visibility_left_small`)."""
    who = readers(actors)
    wall = {"person": "people", "site": "sites", "song": "songs"}[shelf.kind]

    async def read(name: str) -> dict[tuple[str, ...], int]:
        with one_instant(shelf.database) as access:
            return await beside(access, who[name], shelf)

    async def said_to(name: str) -> dict[tuple[str, ...], int]:
        # On a thread: a merge times its pages on the loop, and a read there would shrink them.
        return await asyncio.to_thread(asyncio.run, read(name))

    async def ended_and_counting() -> bool:
        with one_instant(shelf.database) as access:
            owed = await access._db.fetch_one(
                "SELECT 1 FROM visibility_owed WHERE owed = 1 LIMIT 1"
            )
            return owed is not None and not await _marked(access)

    before = {name: await said_to(name) for name in who}
    await begin()
    pressed = {name: await said_to(name) for name in who}
    for name in who:
        # One fewer on the wall itself and on some card, and never one more, from the press on.
        assert pressed[name][(wall,)] == before[name][(wall,)] - 1, name
        assert all(pressed[name][at] <= n for at, n in before[name].items()), name
        assert sum(pressed[name].values()) < sum(before[name].values()) - 1, name
    merge = asyncio.ensure_future(carry_out())
    samples = 0
    for name in itertools.cycle(who):
        await asyncio.sleep(APART)
        if merge.done():
            break
        try:
            said = await said_to(name)
        except AssertionError:
            # Asked after, as the merge may end between the two: its mark never comes back.
            if await ended_and_counting() or merge.done():
                continue
            raise
        assert said[(wall,)] == pressed[name][(wall,)], name
        samples += 1
    assert await merge == 1
    await settled(shelf.database)
    for name in who:
        await said_to(name)
    async with shelf.database.write() as connection:
        assert await visibility.differences(connection) == []
    return samples
