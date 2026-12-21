# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel under what a viewer opened, read off the counts of what each user viewed: the
same columns the files give, after every kind of write, for every viewer."""

from __future__ import annotations

from typing import Any, cast

from sift.kernel.access import AllOf, AssetFilter, Repository, Viewer, Where, visibility
from sift.kernel.access.repository.asset_facets import (
    BY_VIEWED_COLUMNS,
    BY_VIEWED_PRESENCE,
    BY_VIEWED_TOTAL,
)
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.access.visibility_by_viewed import VIEWED_KINDS
from sift.kernel.content.schema import initialize_user_state
from sift.kernel.db import Database
from sift.kernel.tests.test_columns_of_kinds import (
    _ALWAYS,
    _Heard,
    _nothing_differs,
    _person,
    _steps,
    _ways,
    library,
)
from sift.testing.fixtures import Actors, World, hide

#: The resume setting the reads bind, and a file long enough to be resumed part-way under it.
_MINIMUM = 60_000
_LONG = 3_600_000

#: The arm of the panel's walk that counts the wall's total (`facet_columns_query`).
_COUNTED_TOTAL = "COUNT(*) AS files, NULL AS facet_label FROM kept"

#: A column no count keeps under `opened`, so the panel walks it beside the kept ones; it has
#: no No row, so the walk counts no total but for a column that needs one.
_WALKED = ("vcodec",)

_VIEW = (
    "INSERT INTO asset_user_state (asset_id, user_id, view_count, last_viewed_at, updated_at)"
    " VALUES (?, ?, 1, ?, 0) ON CONFLICT (asset_id, user_id) DO UPDATE"
    " SET view_count = view_count + 1, last_viewed_at = excluded.last_viewed_at"
)
_WATCHED = (
    "INSERT INTO asset_user_state (asset_id, user_id, resume_ms, updated_at) VALUES (?, ?, ?, 0)"
    " ON CONFLICT (asset_id, user_id) DO UPDATE SET resume_ms = excluded.resume_ms"
)


def _opened(*more: Any) -> AssetFilter:
    asked = Where("opened") if not more else AllOf((Where("opened"), *more))
    return AssetFilter(where=asked, resume_min_ms=_MINIMUM)


async def views_agree(access: Repository, actors: Actors) -> None:
    """Every column under `opened` read its own way equals the one the files give."""
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for facet in BY_VIEWED_COLUMNS:
                read = await access.facet_counts(
                    viewer, facet, asset_filter=_opened(), hidden_only=hidden_only
                )
                counted = await access.facet_counts(
                    viewer, facet, asset_filter=_opened(_ALWAYS), hidden_only=hidden_only
                )
                assert read == counted, (facet, viewer.role, viewer.concealment, hidden_only)


async def _sent(temp_db: Database, viewer: Viewer, facet: str) -> list[str]:
    """What one column sends, and what the panel sends with it beside the rest."""
    heard = _Heard(temp_db.path)
    try:
        reads = FileReads(cast(Any, heard), cast(Any, None))
        await reads.facet_counts(viewer, facet, asset_filter=_opened())
        await reads.facet_columns(viewer, [facet, *_WALKED], asset_filter=_opened())
    finally:
        heard.connection.close()
    return heard.sent


async def test_a_column_of_views_reads_the_viewers_counts_and_walks_no_view(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await library(temp_db, access, world, actors)
    for asset_id in files[:6]:
        await temp_db.execute(_VIEW, (asset_id, actors.admin.id, 5))
    for viewer in (actors.admin, actors.guest):
        for facet in BY_VIEWED_COLUMNS:
            sent = await _sent(temp_db, viewer, facet)
            theirs = not viewer.is_admin
            assert stored_for(BY_VIEWED_COLUMNS[facet], theirs=theirs) in sent
            # Every statement that reads a user's file state is a kept read, or the walk of the
            # columns kept by no count, which carries no column of views nor their total.
            kept = {stored_for(one, theirs=theirs) for one in BY_VIEWED_COLUMNS.values()}
            kept |= {*BY_VIEWED_PRESENCE.values(), BY_VIEWED_TOTAL}
            walked = [one for one in sent if "asset_user_state" in one and one not in kept]
            assert len(walked) == 1 and _COUNTED_TOTAL not in walked[0], walked
            assert not any("'" + facet + "'" in one for one in walked), facet
    sent = await _sent(temp_db, actors.admin, "people")
    assert BY_VIEWED_PRESENCE["people"] in sent and BY_VIEWED_TOTAL in sent


async def test_the_counts_of_views_are_the_facts_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Views by two users, a resume point on a file never viewed, a view taken back and a state
    row going, a file going, hiding and showing, a person joining a viewed file."""
    files = await library(temp_db, access, world, actors)
    await temp_db.execute("UPDATE assets SET duration_ms = ?", (_LONG,))
    admin, guest = actors.admin.id, actors.guest.id
    late = await _person(temp_db, "Ava Lin")
    writes: list[tuple[str, tuple[Any, ...]]] = [
        (_VIEW, (files[3], admin, 5)),
        (_VIEW, (files[3], guest, 6)),
        (_VIEW, (files[0], admin, 7)),
        (_VIEW, (files[6], guest, 8)),
        (_VIEW, (files[3], admin, 9)),
        # A state row written again with nothing the counts read changed.
        (
            "INSERT INTO asset_user_state (asset_id, user_id, rating, updated_at) VALUES (?, ?, 5, 0)"
            " ON CONFLICT (asset_id, user_id) DO UPDATE SET rating = excluded.rating",
            (files[3], admin),
        ),
        # Part-way, never viewed: opened by its resume point, not counted.
        (_WATCHED, (files[7], admin, 120_000)),
        (_WATCHED, (files[10], guest, 120_000)),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (files[6], late)),
        ("UPDATE asset_user_state SET last_viewed_at = NULL WHERE asset_id = ?", (files[0],)),
        (_VIEW, (files[7], admin, 10)),
        ("DELETE FROM asset_user_state WHERE asset_id = ? AND user_id = ?", (files[6], guest)),
        ("UPDATE assets SET media_type = 'video' WHERE id = ?", (files[3],)),
        ("DELETE FROM assets WHERE id = ?", (files[7],)),
    ]
    for statement, params in writes:
        await temp_db.execute(statement, params)
        await _nothing_differs(temp_db)
        await views_agree(access, actors)
    for viewer in (actors.admin, actors.guest):
        await hide(temp_db, "asset", files[3], viewer.id)
        await _nothing_differs(temp_db)
        await views_agree(access, actors)
        await hide(temp_db, "asset", files[3], viewer.id, hidden=False)
        await _nothing_differs(temp_db)
    await hide(temp_db, "folder", world.other, actors.admin.id)
    await hide(temp_db, "person", late, actors.guest.id)
    await _nothing_differs(temp_db)
    await views_agree(access, actors)


async def test_a_column_of_views_reads_no_more_rows_in_a_larger_library(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Files nobody opened, and files another user viewed or holds a resume point on, add no row
    to what a viewer's column reads; only their own views and resume points do."""
    files = await library(temp_db, access, world, actors)
    await temp_db.execute("UPDATE assets SET duration_ms = ?", (_LONG,))
    for asset_id in files[:4]:
        await temp_db.execute(_VIEW, (asset_id, actors.admin.id, 5))
    await temp_db.execute(_WATCHED, (files[5], actors.admin.id, 120_000))
    params: dict[str, object] = {
        "viewer": actors.admin.id,
        "reveal": 1,
        "reveal_named": 1,
        "hidden_only": 0,
        "limit": 200,
        "resume_min_ms": _MINIMUM,
    }

    async def counted() -> list[int]:
        return [
            await _steps(temp_db.path, statement, params)
            for statement in (*BY_VIEWED_COLUMNS.values(), *BY_VIEWED_PRESENCE.values())
        ]

    before = await counted()
    person = await _person(temp_db, "Ilsa Moor")
    for index in range(40):
        await temp_db.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at,"
            " duration_ms) VALUES (?, ?, 1, 'video', 0, ?)",
            (f"zz{index:04d}", f"digest-zz{index}", _LONG),
        )
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            (f"zz{index:04d}", person),
        )
        if index % 2:
            await temp_db.execute(_VIEW, (f"zz{index:04d}", actors.guest.id, 5))
        else:
            await temp_db.execute(_WATCHED, (f"zz{index:04d}", actors.guest.id, 120_000))
    # A seek into an index that grew can take a step more; a row read takes several per file.
    after = await counted()
    assert all(0 <= now - was <= 2 for was, now in zip(before, after, strict=True)), (before, after)


async def test_a_library_before_the_counts_of_views_is_given_them_and_their_index(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await library(temp_db, access, world, actors)
    for index, asset_id in enumerate(files[:8]):
        await temp_db.execute(_VIEW, (asset_id, (actors.admin, actors.guest)[index % 2].id, 5))
    async with temp_db.write() as connection:
        for kind in VIEWED_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("DROP INDEX ix_aus_held")
        for _ in range(2):
            await initialize_user_state(connection, 8)
            await visibility.count_the_views(connection)
    await _nothing_differs(temp_db)
    await views_agree(access, actors)
