# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several kinds of file, and a wall of things no filter narrows, are answered off the stored
counts, and the answer is the one the counted statement gives, for every way a vault can stand."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from dataclasses import replace
from typing import Any, cast

from sift.kernel.access import (
    AllOf,
    AnyOf,
    AssetFilter,
    Concealment,
    Node,
    Not,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.constraints import ENTITY_FACETS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.db_two_texts import Choosing, what_ran
from sift.kernel.tests.access_helpers import carry_the_song
from sift.testing.fixtures import Actors, World, hide

#: True of every file, and no stored count answers it: the same question asked the counted way.
_ALWAYS = Where("added_from", (0,))

#: Several kinds asked every way a filter can ask them.
_KINDS: tuple[Node, ...] = (
    Where("media_type", ("image", "video")),
    AnyOf((Where("media_type", ("video",)), Where("media_type", ("gif",)))),
    Where("media_type", ("gif", "image", "video")),
    AllOf((Where("media_type", ("image", "video")), Where("media_type", ("video", "gif")))),
    AnyOf((Where("media_type", ("gif",)), AllOf((Where("media_type", ("video",)), _ALWAYS)))),
    AnyOf(()),
)

#: Each wall of things, by the read that counts its facets.
_WALL_FACETS = {
    "person": "people_facets",
    "site": "site_facets",
    "tag": "tag_facets",
    "collection": "collection_facets",
    "photo_set": "photo_set_facets",
    "song": "song_facets",
}


def _ways(actors: Actors) -> list[Viewer]:
    return [
        one
        for base in (actors.admin, actors.guest)
        for one in (
            base,
            replace(base, show_hidden=True),
            replace(base, concealment=Concealment.PLACEHOLDER),
        )
    ]


class _Heard:
    """A connection that keeps the text of every statement a read ran."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path, factory=Choosing)
        self.connection.row_factory = sqlite3.Row
        self.sent: list[str] = []

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        sql = getattr(statement, "sql", statement)
        rows = self.connection.execute(sql, params).fetchall()
        self.sent.append(what_ran(self.connection, sql)[0])
        return rows

    async def fetch_held(self, held: Any, params: Any) -> list[Any]:
        return await self.fetch_all(held, params)

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


async def _vaulted(temp_db: Database, world: World, actors: Actors) -> None:
    await carry_the_song(temp_db, world)
    await temp_db.execute("UPDATE assets SET media_type = 'gif' WHERE id = ?", (world.solo,))
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    await hide(temp_db, "tag", world.tag, actors.guest.id)


async def test_several_kinds_total_what_their_statement_counts(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _vaulted(temp_db, world, actors)
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for kinds in _KINDS:
                page = await access.visible_assets(
                    viewer, asset_filter=AssetFilter(where=kinds), hidden_only=hidden_only
                )
                counted = await access.visible_assets(
                    viewer,
                    asset_filter=AssetFilter(where=AllOf((kinds, _ALWAYS))),
                    hidden_only=hidden_only,
                )
                assert (page.total, page.total_bytes) == (counted.total, counted.total_bytes)
                assert [i.asset.id for i in page.items] == [i.asset.id for i in counted.items]
                column = await access.facet_counts(
                    viewer, "media", asset_filter=AssetFilter(where=kinds), hidden_only=hidden_only
                )
                assert column == await access.facet_counts(
                    viewer,
                    "media",
                    asset_filter=AssetFilter(where=AllOf((kinds, _ALWAYS))),
                    hidden_only=hidden_only,
                ), (kinds, viewer.role, viewer.show_hidden, hidden_only)


async def test_several_kinds_read_no_file_for_their_total_or_their_column(
    actors: Actors, world: World, temp_db: Database
) -> None:
    await _vaulted(temp_db, world, actors)
    heard = _Heard(temp_db.path)
    try:
        reads = FileReads(cast(Any, heard), cast(Any, None))
        asked = AssetFilter(where=_KINDS[1])
        page = await reads.visible_assets(actors.admin, asset_filter=asked)
        column = await reads.facet_counts(actors.admin, "media", asset_filter=asked)
    finally:
        heard.connection.close()
    assert page.total == 2
    assert {one.value for one in column} == {"gif", "video"}
    assert not [sql for sql in heard.sent if "COUNT(*) AS total_count" in sql]
    assert not [sql for sql in heard.sent if "COUNT(DISTINCT a.id)" in sql]


async def test_a_plain_wall_of_things_counts_its_facets_as_the_counted_statement_does(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _vaulted(temp_db, world, actors)
    await hide(temp_db, "person", world.person, actors.guest.id)
    for viewer in _ways(actors):
        for subject, read in _WALL_FACETS.items():
            for facet in ENTITY_FACETS[subject]:
                if facet == "sharing" and not viewer.is_admin:
                    continue
                plain = await getattr(access, read)(viewer, facet, limit=200)
                counted = await getattr(access, read)(
                    viewer, facet, limit=200, asset_filter=AssetFilter(where=AllOf((_ALWAYS,)))
                )
                assert plain == counted, (subject, facet, viewer.role, viewer.show_hidden)


async def test_a_plain_wall_of_things_walks_no_membership_for_its_facets(
    actors: Actors, world: World, temp_db: Database
) -> None:
    await _vaulted(temp_db, world, actors)
    heard = _Heard(temp_db.path)
    try:
        reads = Repository(cast(Any, heard), cast(Any, None))
        await reads.photo_set_facets(actors.guest, "tags")
        plain = list(heard.sent)
        await reads.photo_set_facets(
            actors.guest, "tags", asset_filter=AssetFilter(where=AllOf((_ALWAYS,)))
        )
    finally:
        heard.connection.close()
    assert not [sql for sql in plain if "FROM photo_set_items psi" in sql]
    assert [sql for sql in heard.sent[len(plain) :] if "FROM photo_set_items psi" in sql]


#: Every condition read off a user's own state row, with what it binds.
_MINE = (
    Where("rating_min", (1,)),
    Where("rating_max", (10,)),
    Where("rated"),
    Where("viewed"),
    Where("opened"),
    Where("started"),
    Where("resuming"),
    Where("favorite"),
    Where("pinned"),
)


async def test_a_users_own_conditions_read_only_their_own_row(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Another user's opinion of a file never answers this user's question about it."""
    every = [one.asset.id for one in (await access.visible_assets(actors.admin)).items]
    theirs, mine = every[0], every[1]
    for asset_id, user_id in ((theirs, actors.guest.id), (mine, actors.admin.id)):
        await temp_db.execute(
            "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, resume_ms,"
            " last_viewed_at, pinned, updated_at) VALUES (?, ?, 1, 5, 300000, 1, 1, 1)",
            (asset_id, user_id),
        )
        await temp_db.execute("UPDATE assets SET duration_ms = 600000 WHERE id = ?", (asset_id,))
    await _only_mine(access, actors.admin, _MINE, mine, theirs)
    await temp_db.execute("UPDATE asset_user_state SET completed_at = 1")
    await _only_mine(access, actors.admin, (Where("finished"),), mine, theirs)


async def _only_mine(
    access: Repository, viewer: Viewer, terms: tuple[Where, ...], mine: str, theirs: str
) -> None:
    for term in terms:
        asked = AssetFilter(where=term, resume_min_ms=60_000)
        found = await access.visible_assets(viewer, asset_filter=asked)
        assert [one.asset.id for one in found.items] == [mine], term.key
        negated = AssetFilter(where=AllOf((Not(term),)), resume_min_ms=60_000)
        rest = {
            one.asset.id
            for one in (await access.visible_assets(viewer, asset_filter=negated)).items
        }
        assert theirs in rest and mine not in rest, term.key
