# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's columns read off the counts in `visibility_by_link`: every column under No
people and No Sites, tags and collections under a kind of file, audio codec, year, running time and
Photo Sets by name. Each is what the files themselves give, for every way a viewer and a vault can
stand and after every kind of write; and none reads a file once the counts are whole."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import AllOf, AssetFilter, Concealment, Repository, Viewer, Where
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access.constraints import Node, Not
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_columns_of_kinds import _ALWAYS, _Heard, _nothing_differs, _ways
from sift.kernel.tests.test_columns_of_things import _Things, _things
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.anyio

_PANEL = (
    "people",
    "in",
    "media",
    "tags",
    "sites",
    "collections",
    "filetype",
    "acodec",
    "released",
    "duration",
    "photo_sets",
)
#: The columns a question of no people or no Sites reads no file for.
_LESS = ("people", "in", "media", "tags", "sites", "collections", "filetype")
_WHOLE = ("acodec", "released", "duration", "photo_sets")
_NO_PEOPLE = Not(Where("has_people"))
_NO_SITES = Not(Where("has_sites"))
_ASKED: tuple[Node | None, ...] = (
    None,
    _NO_PEOPLE,
    _NO_SITES,
    Where("media_type", ("video",)),
    Where("media_type", ("image", "gif")),
)


async def _measured(db: Database, things: _Things) -> list[str]:
    """`_things`' files given a codec, a year and a running time, and three Photo Sets, two of one
    name sharing a file and one hidden by the guest."""
    files = things.shelf.files
    for index, asset_id in enumerate(files):
        await db.execute(
            "UPDATE assets SET acodec = ?, release_date = ?, duration_ms = ? WHERE id = ?",
            (
                (None, "AAC", "aac", "opus", "")[index % 5],
                (None, "2021-05-01", "2021", "2023-01-02")[index % 4],
                (None, 59_999, 60_000, 200_000, 4_000_000)[index % 5],
                asset_id,
            ),
        )
    sets = []
    for name, held in (("Dunes", (0, 1, 2)), ("Dunes", (2, 3)), ("Harbor", (4, 5))):
        sets.append(new_id())
        await db.execute(
            "INSERT INTO photo_sets (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
            (sets[-1], name, name.lower()),
        )
        for position, index in enumerate(held):
            await db.execute(
                "INSERT INTO photo_set_items (photo_set_id, asset_id, position) VALUES (?, ?, ?)",
                (sets[-1], files[index], position),
            )
    return sets


async def _agree(access: Repository, actors: Actors, said: str) -> None:
    """Every column of every question, off its counts, is the one its files give."""
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for term in _ASKED:
                asked = AssetFilter() if term is None else AssetFilter(where=term)
                always = _ALWAYS if term is None else AllOf((term, _ALWAYS))
                read = await access.facet_columns(
                    viewer, _PANEL, asset_filter=asked, hidden_only=hidden_only
                )
                walked = await access.facet_columns(
                    viewer, _PANEL, asset_filter=AssetFilter(where=always), hidden_only=hidden_only
                )
                assert read == walked, (
                    said,
                    term,
                    viewer.role,
                    viewer.show_hidden,
                    viewer.concealment,
                    hidden_only,
                )


async def _statements(
    db: Database, viewer: Viewer, facets: tuple[str, ...], term: Node | None
) -> list[str]:
    heard = _Heard(db.path)
    try:
        asked = AssetFilter() if term is None else AssetFilter(where=term)
        await FileReads(cast(Any, heard), cast(Any, None)).facet_columns(
            viewer, facets, asset_filter=asked
        )
    finally:
        heard.connection.close()
    return heard.sent


def _of_files(sent: list[str]) -> list[str]:
    """The statements that group the files of a wall."""
    return [one for one in sent if "facet_key" in one or "JOIN assets a ON" in one]


async def test_every_column_is_its_files_own_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    things = await _things(temp_db, access, world, actors)
    sets = await _measured(temp_db, things)
    files = things.shelf.files
    await _agree(access, actors, "as built")
    await hide(temp_db, "photo_set", sets[2], actors.guest.id)
    await hide(temp_db, "photo_set", sets[0], actors.admin.id)
    writes: list[tuple[str, tuple[object, ...]]] = [
        ("DELETE FROM asset_people WHERE asset_id = ?", (files[0],)),
        ("DELETE FROM asset_usernames WHERE asset_id = ?", (files[1],)),
        (
            "INSERT OR IGNORE INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            (files[9], things.people[0]),
        ),
        ("UPDATE assets SET media_type = 'image', acodec = NULL WHERE id = ?", (files[2],)),
        ("UPDATE assets SET release_date = '1999', duration_ms = 1 WHERE id = ?", (files[3],)),
        ("DELETE FROM photo_sets WHERE id = ?", (sets[1],)),
        ("DELETE FROM asset_tags WHERE asset_id = ?", (files[4],)),
        ("DELETE FROM collection_items WHERE asset_id = ?", (files[5],)),
        ("DELETE FROM people WHERE id = ?", (things.people[1],)),
        ("DELETE FROM assets WHERE id = ?", (files[6],)),
    ]
    for sql, params in writes:
        await temp_db.execute(sql, params)
        await _agree(access, actors, sql)
        await bm.fill_in_background(temp_db)
        await _nothing_differs(temp_db)


async def test_no_column_kept_reads_a_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """Until the counts are whole the files are read, and never after."""
    things = await _things(temp_db, access, world, actors)
    await _measured(temp_db, things)
    questions: list[tuple[tuple[str, ...], Node | None]] = [
        (_LESS, _NO_PEOPLE),
        (_LESS, _NO_SITES),
        (_WHOLE, None),
        (("tags", "collections"), Where("media_type", ("video",))),
    ]
    for viewer in (actors.admin, actors.guest):
        for facets, term in questions:
            assert not _of_files(await _statements(temp_db, viewer, facets, term)), (facets, term)
    for fill in bm.BY_LINK_FILLS:
        # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
        await temp_db.execute(f"UPDATE {fill.marker} SET upto = '', done = 0")  # noqa: S608
    for facets, term in questions:
        for facet in facets:
            sent = await _statements(temp_db, actors.admin, (facet,), term)
            # Photo Sets are read from their own links, not from the files.
            links = facet == "photo_sets" and any("photo_set_items" in one for one in sent)
            assert links or _of_files(sent), (facet, term)


async def test_a_hidden_person_behind_placeholders_is_read_from_the_files(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A file whose every name is hidden has no people there, which no kept count can tell."""
    things = await _things(temp_db, access, world, actors)
    await _measured(temp_db, things)
    for person in things.people:
        await hide(temp_db, "person", person, actors.admin.id)
    locked = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    assert _of_files(await _statements(temp_db, locked, ("media",), _NO_PEOPLE))
    await _agree(access, actors, "every person hidden")


async def test_nothing_is_read_for_a_dimension_no_file_of_theirs_carries(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """No tags, asked by a guest none of whose files is tagged, is their whole library."""
    things = await _things(temp_db, access, world, actors)
    await _measured(temp_db, things)
    await temp_db.execute(
        "DELETE FROM asset_tags WHERE asset_id IN"
        " (SELECT asset_id FROM viewer_assets WHERE user_id = ?)",
        (actors.guest.id,),
    )
    lacking = Not(Where("has_tags"))
    for facet in _PANEL:
        assert not _of_files(await _statements(temp_db, actors.guest, (facet,), lacking)), facet
        for hidden_only in (False, True):
            read, walked = [
                await access.facet_columns(
                    actors.guest, (facet,), asset_filter=asked, hidden_only=hidden_only
                )
                for asked in (
                    AssetFilter(where=lacking),
                    AssetFilter(where=AllOf((lacking, _ALWAYS))),
                )
            ]
            assert read == walked, facet


async def test_a_photo_set_renamed_is_read_by_its_new_name(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The counts by name go stale in the rename's own write, are read by nobody until filled
    again, and are then true."""
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    things = await _things(temp_db, access, world, actors)
    sets = await _measured(temp_db, things)
    await temp_db.execute("UPDATE photo_sets SET name = 'Harbor' WHERE id = ?", (sets[0],))
    held = await temp_db.fetch_one("SELECT upto, done FROM visibility_by_set_name")
    assert held is not None and (held["upto"], held["done"]) == (bm.STALE, 0)
    await _agree(access, actors, "renamed")
    await bm.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await _agree(access, actors, "filled again")
    await temp_db.execute("UPDATE photo_sets SET name = 'Harbor' WHERE id = ?", (sets[0],))
    held = await temp_db.fetch_one("SELECT done FROM visibility_by_set_name")
    assert held is not None and held["done"], "the name it had moves nothing"


async def test_a_folder_renamed_makes_every_count_by_folder_name_stale(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    things = await _things(temp_db, access, world, actors)
    await _measured(temp_db, things)
    await temp_db.execute(
        "UPDATE folders SET name = 'Dunes' WHERE id = (SELECT MIN(id) FROM folders)"
    )
    for fill in (bm.BY_COLUMN, bm.BY_LINK_PLACE):
        # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
        held = await temp_db.fetch_one(f"SELECT done FROM {fill.marker}")  # noqa: S608
        assert held is not None and not held["done"], fill.marker
    await _agree(access, actors, "renamed")
    await bm.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await _agree(access, actors, "filled again")
