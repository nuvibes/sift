# SPDX-License-Identifier: AGPL-3.0-or-later
"""The filter panel read all through a large merge: from the press to the end the one going is in
no column and found by no search, and the one kept is never counted above the files it has."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer, visibility, visibility_refill
from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.changes import ChangeBus, listens
from sift.kernel.content import ContentStore
from sift.kernel.content.user_state import UserStateStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.browse.service import BrowseService
from sift.slices.people import merge_paged
from sift.slices.people.merge_paged import PERSON, SITE
from sift.testing.fixtures import Actors, World, hide
from sift.testing.writes import some_files

FILES = 1_200
#: What the one kept has of its own, half of it on files the one going has too.
KEPT = 40
HIDDEN = 30
EVERY = 0.02

_COPY = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)"
)
_PERSON = "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)"
_LINK = "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)"
_SITE = "INSERT INTO sites (id, name) VALUES (?, ?)"
_USERNAME = "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)"
_FILED = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"

#: The files one is on, of those the viewer is shown with Hidden shut.
_ROWS = {
    PERSON: (
        "SELECT COUNT(DISTINCT v.asset_id) AS n FROM asset_people l"
        " JOIN viewer_assets v ON v.asset_id = l.asset_id"
        " WHERE l.person_id = ? AND v.user_id = ? AND v.concealed = 0"
    ),
    SITE: (
        "SELECT COUNT(DISTINCT v.asset_id) AS n FROM usernames u"
        " JOIN asset_usernames l ON l.username_id = u.id"
        " JOIN viewer_assets v ON v.asset_id = l.asset_id"
        " WHERE u.site_id = ? AND v.user_id = ? AND v.concealed = 0"
    ),
}
_COLUMN = {PERSON: "people", SITE: "sites"}


async def _shelf(temp_db: Database, access: Repository, world: World, actors: Actors) -> list[str]:
    """The files, each with a copy; some of them in the admin's Hidden, every one the guest's."""
    files = await some_files(temp_db, FILES + KEPT // 2)
    async with temp_db.write() as connection:
        await connection.executemany(
            _COPY, [(new_id(), one, world.root, f"{one}.jpg", f"{one}.jpg") for one in files]
        )
    for one in files[:HIDDEN]:
        await hide(temp_db, "asset", one, actors.admin.id)
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    return files


async def _two_people(temp_db: Database, files: list[str]) -> tuple[str, str]:
    going, kept = new_id(), new_id()
    async with temp_db.write() as connection:
        await connection.execute(_PERSON, (going, "Bryn C"))
        await connection.execute(_PERSON, (kept, "Bryn Calloway"))
        await connection.executemany(_LINK, [(one, going) for one in files[:FILES]])
        await connection.executemany(_LINK, [(one, kept) for one in files[-KEPT:]])
    return going, kept


async def _two_sites(temp_db: Database, files: list[str]) -> tuple[str, str]:
    """A username on both Sites, whose files move in pages, and one that moves whole."""
    going, kept, twin, its_twin, alone = (new_id() for _ in range(5))
    async with temp_db.write() as connection:
        await connection.execute(_SITE, (going, "Bryn C"))
        await connection.execute(_SITE, (kept, "Bryn Calloway"))
        for username, site, name in (
            (twin, going, "bryn"),
            (its_twin, kept, "bryn"),
            (alone, going, "calloway"),
        ):
            await connection.execute(_USERNAME, (username, site, name))
        await connection.executemany(_FILED, [(one, twin) for one in files[: FILES - 200]])
        await connection.executemany(_FILED, [(one, alone) for one in files[FILES - 200 : FILES]])
        await connection.executemany(_FILED, [(one, its_twin) for one in files[-KEPT:]])
    return going, kept


async def _settled(temp_db: Database) -> None:
    """Nothing a write left owed is still to be counted."""
    while await visibility_refill.next_page(temp_db):
        pass


_MAKE: dict[str, Callable[[Database, list[str]], Awaitable[tuple[str, str]]]] = {
    PERSON: _two_people,
    SITE: _two_sites,
}
_BEGIN = {PERSON: merge_paged.begin_people, SITE: merge_paged.begin_sites}


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_the_panel_offers_the_one_kept_alone_all_through_a_large_merge(
    temp_db: Database, access: Repository, world: World, actors: Actors, kind: str
) -> None:
    # What a page leaves owed is counted behind it, as in a Sift that has started.
    await visibility_refill.remember(temp_db)
    files = await _shelf(temp_db, access, world, actors)
    going, kept = await _MAKE[kind](temp_db, files)
    await _settled(temp_db)
    facet = _COLUMN[kind]
    viewers = (actors.admin, actors.guest)

    def named(read: list[FacetCount]) -> dict[str, int]:
        return {one.label or one.value: one.count for one in read}

    async def rows(viewer: Viewer) -> int:
        row = await temp_db.fetch_one(_ROWS[kind], (kept, viewer.id))
        assert row is not None
        return int(row["n"])

    before = [named(await access.facet_counts(one, facet)) for one in viewers]
    assert [one["Bryn C"] for one in before] == [FILES - HIDDEN, FILES]

    seen: dict[str, list[int]] = {one.id: [] for one in viewers}

    async def sample() -> None:
        for viewer in viewers:
            for read in (
                await access.facet_counts(viewer, facet),
                await access.facet_names_matched(viewer, facet, "bryn"),
            ):
                offered = named(read)
                assert "Bryn C" not in offered
                # Read after the count, and the one kept only gains files.
                assert offered["Bryn Calloway"] <= await rows(viewer)
                seen[viewer.id].append(offered["Bryn Calloway"])

    async def moved(_rows: int) -> None:
        return None

    await _BEGIN[kind](temp_db, losing=[going], keeping=kept, actor=Actor.user(actors.admin.id))
    await sample()
    merge = asyncio.ensure_future(merge_paged.carry_out(temp_db, access, kind, kept, moved=moved))
    while not merge.done():
        await sample()
        await asyncio.sleep(EVERY)
    assert await merge == 1
    await _settled(temp_db)
    await sample()

    everything = [FILES + KEPT // 2 - HIDDEN, FILES + KEPT // 2]
    for viewer, whole in zip(viewers, everything, strict=True):
        counts = seen[viewer.id]
        assert counts == sorted(counts), "the one kept lost files part way"
        assert counts[0] == KEPT and counts[-1] == whole == await rows(viewer)
        # Read between two pages, not only at the ends.
        assert any(KEPT < one < whole for one in counts), counts
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


@pytest.mark.integration
@pytest.mark.parametrize("kind", [PERSON, SITE])
async def test_a_panel_read_before_the_press_is_read_again_for_a_guest_too(
    temp_db: Database,
    access: Repository,
    content_store: ContentStore,
    world: World,
    actors: Actors,
    kind: str,
) -> None:
    """The answers kept for each User are let go by the press, not by the first page that moves
    one of their files."""
    files = await _shelf(temp_db, access, world, actors)
    going, kept = await _MAKE[kind](temp_db, files)
    await _settled(temp_db)
    service = BrowseService(temp_db, access, UserStateStore(temp_db), content_store)

    async def offered(viewer: Viewer) -> set[str]:
        read = await service.facets(
            viewer, _COLUMN[kind], asset_filter=NO_FILTER, hidden_only=False, limit=24
        )
        return {one.label or one.value for one in read}

    listens(ChangeBus())
    try:
        for viewer in (actors.admin, actors.guest):
            assert "Bryn C" in await offered(viewer)
        actor = Actor.user(actors.admin.id)
        await _BEGIN[kind](temp_db, losing=[going], keeping=kept, actor=actor)
        for viewer in (actors.admin, actors.guest):
            assert "Bryn C" not in await offered(viewer), viewer.role
    finally:
        listens(None)
