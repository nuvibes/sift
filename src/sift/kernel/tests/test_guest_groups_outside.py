# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest outside a group learns nothing of it: against a twin library where the group and what
it was given do not exist, every read answers the same and takes the same statement steps."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pytest

# Imported for the tables the stored counts are kept over, as every install has them.
import sift.slices.faces.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import World, build_world

pytestmark = [pytest.mark.unit]

SHARE, RESTRICT = Effect.SHARE, Effect.RESTRICT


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


Read = Callable[[Repository, Viewer], Awaitable[object]]


def _reads(world: World, names: dict[str, str]) -> dict[str, Read]:
    """The walls and counts a guest's screens read, and each name and id a guest could try."""

    async def files(reads: Repository, viewer: Viewer) -> object:
        page = await reads.visible_assets(viewer, limit=50)
        column = await reads.facet_counts(viewer, "media")
        return (
            page.total,
            [one.asset.id for one in page.items],
            [(c.value, c.count) for c in column],
        )

    async def tags(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_tags(viewer, limit=50)
        return (page.total, [(one.id, one.name) for one in page.items])

    async def tag_typed(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_tags(viewer, names["tag"], limit=50, anywhere=True)
        return (page.total, [one.id for one in page.items])

    async def sites(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_sites(viewer, limit=50)
        return (page.total, [one.id for one in page.items])

    async def collections(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_collections(viewer, limit=50)
        return (page.total, [one.id for one in page.items])

    async def collection_typed(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_collections(viewer, names["collection"], limit=50, anywhere=True)
        return (page.total, [one.id for one in page.items])

    async def photo_sets(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_photo_sets(viewer, limit=50)
        return (page.total, [one.id for one in page.items])

    async def songs(reads: Repository, viewer: Viewer) -> object:
        page = await reads.list_songs(viewer, limit=50)
        return (page.total, [one.id for one in page.items])

    async def one_of_each(reads: Repository, viewer: Viewer) -> object:
        return (
            await reads.visible_tag(viewer, world.tag),
            await reads.visible_collection(viewer, world.collection),
            await reads.visible_song(viewer, world.song),
            await reads.visible_of(viewer, (world.solo, world.twin, world.loose)),
        )

    return {
        "files": files,
        "tags": tags,
        "a tag's name typed": tag_typed,
        "sites": sites,
        "collections": collections,
        "a collection's name typed": collection_typed,
        "photo sets": photo_sets,
        "songs": songs,
        "each thing by its id": one_of_each,
    }


async def _user(db: Database, user_id: str) -> None:
    await db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at, disabled)"
        " VALUES (?, ?, 'x', 'guest', 0, 0)",
        (user_id, f"guest-{user_id}"),
    )


async def _asked(path: Path, viewer: Viewer, read: Read) -> tuple[int, object]:
    counted = _Counted(path)
    try:
        answer = await read(Repository(cast(Any, counted), cast(Any, None)), viewer)
        return counted.steps, answer
    finally:
        counted.connection.close()


async def _library(
    path: Path, content: ContentStore, built: World, users: tuple[str, str, str]
) -> tuple[Database, Repository]:
    """One library of the same rows and users; the guest outside holds one person themselves."""
    database = Database(path)
    await database.connect()
    await database.initialize_schema()
    reads = Repository(database, content)
    await build_world(database, built)
    for user in users:
        await _user(database, user)
    await reads.grant(ObjectType.PERSON, built.person, users[0], SHARE)
    return database, reads


async def _name(database: Database, table: str, thing: str) -> str:
    statement = {
        "tags": "SELECT name FROM tags WHERE id = ?",
        "collections": "SELECT name FROM collections WHERE id = ?",
    }[table]
    return str((await database.fetch_all(statement, (thing,)))[0][0])


async def test_a_guest_outside_a_group_reads_the_same_content_counts_and_steps_as_without_it(
    content_store: ContentStore, tmp_path: Path
) -> None:
    """Three libraries of the same rows. One has the group. In one its two guests were given the
    same things themselves and no group exists: every read of the guest outside answers the same
    in the same steps, so a group tells nothing a plain share would not. In one nobody else was
    given anything: every read answers the same, content and counts."""
    built = World(**{name: new_id() for name in World.__slots__})
    outside, first, second = users = (new_id(), new_id(), new_id())
    grouped, access = await _library(tmp_path / "grouped.sqlite3", content_store, built, users)
    direct, plain = await _library(tmp_path / "direct.sqlite3", content_store, built, users)
    alone, _ = await _library(tmp_path / "alone.sqlite3", content_store, built, users)
    try:
        group = await access.create_group("Zebrafinch")
        await access.add_to_group(group.id, [first, second])
        for kind, thing, effect in (
            (ObjectType.TAG, built.tag, SHARE),
            (ObjectType.COLLECTION, built.collection, SHARE),
            (ObjectType.FOLDER, built.top, SHARE),
            (ObjectType.SONG, built.song, SHARE),
            (ObjectType.PHOTO_SET, built.photo_set, SHARE),
            (ObjectType.SITE, built.site, RESTRICT),
            (ObjectType.ITEM, built.loose, SHARE),
        ):
            assert await access.give_group(group.id, kind, thing, effect) == sorted([first, second])
            for user in (first, second):
                await plain.grant(kind, thing, user, effect)
        # The group reaches its own guests, or the comparison below would prove nothing.
        inside = Viewer(id=first, role=Role.GUEST)
        files = (built.solo, built.twin, built.loose)
        assert len(await access.visible_of(inside, files)) > 0
        names = {
            "tag": await _name(grouped, "tags", built.tag),
            "collection": await _name(grouped, "collections", built.collection),
        }
        viewer = Viewer(id=outside, role=Role.GUEST)
        compared = 0
        for name, read in _reads(built, names).items():
            with_group = await _asked(grouped.path, viewer, read)
            as_plain_shares = await _asked(direct.path, viewer, read)
            with_nobody_else = await _asked(alone.path, viewer, read)
            assert with_group == as_plain_shares, name
            assert with_group[1] == with_nobody_else[1], name
            assert with_group[0] > 0, name
            compared += 1
        assert compared == 9
        # Taken out, a guest reads what the guest outside reads of the group's things: nothing.
        await access.take_out_of_group(group.id, [first])
        assert not await access.visible_of(inside, files)
    finally:
        for database in (grouped, direct, alone):
            await database.close()
