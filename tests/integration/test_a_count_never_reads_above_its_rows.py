# SPDX-License-Identifier: AGPL-3.0-or-later
"""A thing shared with a guest and taken from them, by each writer that can take it: right after
the write no count of theirs, read as every screen reads it, is above the files they are shown.

A count above its rows says files exist that the guest may not see. Cross-slice, as the rule is:
the press, a merge and four deletes, each through its own service."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

import sift.main  # noqa: F401 (imported so every component registers itself)
from sift.kernel.access import Effect, ObjectType, Repository, visibility, visibility_refill
from sift.kernel.access.visibility_settled import OWED_FROM
from sift.kernel.db import Database
from sift.kernel.ledger import Actor
from sift.slices.collections.service import CollectionService
from sift.slices.people import deleting, merge_paged, site_merge
from sift.slices.people.service import PeopleService
from sift.slices.sharing import SharingService
from sift.slices.tags_ratings.service import TagService
from sift.testing import counts_read
from sift.testing.fixtures import Actors
from sift.testing.writes import count_of, some_files

pytestmark = pytest.mark.integration

_FILED = {
    ObjectType.PERSON: "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
    ObjectType.TAG: "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
    ObjectType.SITE: "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
    ObjectType.COLLECTION: (
        "INSERT INTO collection_items (asset_id, collection_id, added_at) VALUES (?, ?, 0)"
    ),
}
_MADE = {
    ObjectType.PERSON: "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    ObjectType.TAG: "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    ObjectType.SITE: "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
    ObjectType.COLLECTION: (
        "INSERT INTO collections (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)"
    ),
}
_COPY = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, 'root', NULL, ?, ?, 0, 0)"
)
_ROWS = "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ?"

_KEPT = "the-one-kept"
_GOING = "the-one-going"

Take = Callable[[Database, Repository, Actors], Awaitable[object]]


async def _press(db: Database, access: Repository, actors: Actors) -> None:
    sharing = SharingService(db, access)
    await sharing.revoke(actors.admin, ObjectType.TAG, _GOING, actors.guest.id, Effect.SHARE)
    if sharing._folding is not None:
        await sharing._folding


async def _merge_in_pages(db: Database, access: Repository, actors: Actors) -> None:
    actor = Actor.user(actors.admin.id)
    await merge_paged.begin_sites(db, losing=[_GOING], keeping=_KEPT, actor=actor)
    await merge_paged.carry_out(db, access, merge_paged.SITE, _KEPT, moved=_moved)


async def _merge_in_one_write(db: Database, access: Repository, actors: Actors) -> None:
    actor = Actor.user(actors.admin.id)
    await site_merge.merge_many(db, access, losing=[_GOING], keeping=_KEPT, actor=actor)


async def _moved(_rows: int) -> None:
    return None


async def _delete_a_person(db: Database, access: Repository, actors: Actors) -> None:
    assert await PeopleService(db, access).delete_person(actors.admin, _GOING)
    # More files than the press waits for: the rest goes as the task takes it.
    await deleting.carry_out(db, access, merge_paged.PERSON, _GOING, moved=_moved)


async def _delete_a_site(db: Database, access: Repository, actors: Actors) -> None:
    assert await PeopleService(db, access).delete_site(actors.admin, _GOING)
    await deleting.carry_out(db, access, merge_paged.SITE, _GOING, moved=_moved)


async def _delete_a_tag(db: Database, access: Repository, actors: Actors) -> None:
    assert await TagService(db, access).delete(_GOING, actor=Actor.user(actors.admin.id))


async def _delete_a_collection(db: Database, access: Repository, actors: Actors) -> None:
    service = CollectionService(db, access)
    assert await service.delete(_GOING, actor=Actor.user(actors.admin.id)) is not None


@pytest.mark.parametrize(
    ("kind", "take"),
    [
        (ObjectType.TAG, _press),
        (ObjectType.SITE, _merge_in_pages),
        (ObjectType.SITE, _merge_in_one_write),
        (ObjectType.PERSON, _delete_a_person),
        (ObjectType.SITE, _delete_a_site),
        (ObjectType.TAG, _delete_a_tag),
        (ObjectType.COLLECTION, _delete_a_collection),
    ],
    ids=["press", "merge", "small merge", "person", "site", "tag", "collection"],
)
async def test_no_count_is_above_the_rows_right_after_the_files_are_taken(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    monkeypatch: pytest.MonkeyPatch,
    kind: ObjectType,
    take: Take,
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    guest = actors.guest.id
    files = await some_files(temp_db, OWED_FROM + 10)
    async with temp_db.write() as connection:
        for one in (_GOING, _KEPT):
            await connection.execute(_MADE[kind], (one, one, one))
        if kind is ObjectType.SITE:
            await connection.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (_GOING, _GOING, "bryn"),
            )
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('root', 'root', '/library', 0)"
        )
        await connection.executemany(_COPY, [(one, one, one, one) for one in files])
        await connection.executemany(_FILED[kind], [(one, _GOING) for one in files])
    # One file is the guest's whatever is taken, by a share of its own.
    await access.grant(ObjectType.ITEM, files[0], guest, Effect.SHARE)
    await access.grant(kind, _GOING, guest, Effect.SHARE)

    async def settled() -> None:
        while await visibility_refill.next_page(temp_db):
            pass

    await settled()
    assert await count_of(temp_db, _ROWS, (guest,)) == len(files)
    assert await _highest(temp_db, guest) == len(files)

    found: list[tuple[int, int]] = []

    async def read() -> None:
        rows = await count_of(temp_db, _ROWS, (guest,))
        found.append((await _highest(temp_db, guest), rows))

    # Read where the share goes too, before the write that takes the thing itself.
    forget = access.forget_object

    async def forgotten(object_type: ObjectType, object_id: str) -> None:
        await forget(object_type, object_id)
        await read()

    monkeypatch.setattr(access, "forget_object", forgotten)
    if take is _press:
        monkeypatch.setattr(SharingService, "_fold_soon", _nothing)
    await take(temp_db, access, actors)
    await read()
    assert all(highest <= rows for highest, rows in found), found
    await settled()
    await read()
    assert found[-1] == (1, 1)
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def _nothing(_service: SharingService) -> None:
    return None


async def _highest(db: Database, user: str) -> int:
    async with db.read() as connection:
        told = await counts_read.read(connection, user)
    return max(counts[0] for name, counts in told.items() if name[0] in ("library", "thing"))
