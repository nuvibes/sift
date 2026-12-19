# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who is shown a tag: an admin's read every tag; a guest one on a file shared with them, and not
one they put in Hidden while it is shut."""

from __future__ import annotations

from dataclasses import replace

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.entity_facets import tag_seen, tag_seen_binds
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, World, hide

_SEEN = "SELECT t.id AS id FROM tags t WHERE t.id = :tag AND " + tag_seen("t.id", "ts")  # noqa: S608


async def _seen(database: Database, viewer: Viewer | None, tag: str) -> bool:
    binds = {**tag_seen_binds(viewer), "tag": tag}
    # nosemgrep: sift-no-string-built-sql (module constants)
    rows = await database.fetch_all(_SEEN, binds)
    return bool(rows)


async def test_no_viewer_reads_as_an_admin_and_is_shown_every_tag(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    assert tag_seen_binds(None) == {"viewer": None, "is_admin": 1, "reveal": 1, "reveal_named": 1}
    await hide(temp_db, "tag", world.tag, actors.admin.id)

    assert await _seen(temp_db, None, world.tag)
    assert not await _seen(temp_db, actors.guest, world.tag)


async def test_a_guest_sees_a_tag_on_a_shared_file_until_they_hide_it(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    assert await _seen(temp_db, actors.guest, world.tag)

    await hide(temp_db, "tag", world.tag, actors.guest.id)
    assert not await _seen(temp_db, actors.guest, world.tag)
    assert await _seen(temp_db, replace(actors.guest, show_hidden=True), world.tag)
    assert await _seen(temp_db, None, world.tag)
