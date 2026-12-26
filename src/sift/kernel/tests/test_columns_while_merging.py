# SPDX-License-Identifier: AGPL-3.0-or-later
"""Something being merged away is offered by no column of the filter panel from its mark on: every
column that names people, Sites, networks or songs, and the search of its names, answers what it
did less that one value, for every way a viewer and a vault can stand and every way the column is
read (stored, per kind, under one thing, under what was opened, under an absence, from the files).
"""

from __future__ import annotations

import re

import pytest

from sift.kernel.access import AllOf, AssetFilter, Not, Repository, Where, merging
from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.repository.asset_facets import (
    _NOT_GOING,
    BY_THING_COLUMNS,
    BY_THING_MATCHED,
    BY_VIEWED_COLUMNS,
    FACETS,
    SEARCHED_NAMES,
    STORED_COLUMNS,
    STORED_MATCHED,
    concealed_value,
)
from sift.kernel.access.repository.facets_by_kind import BY_KIND_COLUMNS, BY_KIND_MATCHED
from sift.kernel.access.repository.facets_carrying import CARRYING_COLUMNS
from sift.kernel.access.repository.their_facets import THEIR_FACETS, stored_for
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import carry_the_song
from sift.kernel.tests.test_columns_of_files import files_of
from sift.kernel.tests.test_columns_of_kinds import _ALWAYS, _ways
from sift.testing.fixtures import Actors, World

_COLUMNS = ("people", "sites", "network", "songs")
_EVERY = 200

#: A thing of a kind that can be merged away or be deleted a page at a time, named by its own row.
_NAMES_ONE = re.compile(r"\bJOIN (?:people|sites|songs|usernames) fx\b|FROM sites\b[^)]*\) fx\b")


async def _answers(
    access: Repository, actors: Actors, filters: list[AssetFilter]
) -> dict[tuple[object, ...], list[FacetCount]]:
    """Every column and every search of its names, by who asked what."""
    read: dict[tuple[object, ...], list[FacetCount]] = {}
    for at, viewer in enumerate(_ways(actors)):
        for hidden_only in (False, True):
            for asked, asset_filter in enumerate(filters):
                columns = await access.facet_columns(
                    viewer,
                    _COLUMNS,
                    asset_filter=asset_filter,
                    hidden_only=hidden_only,
                    limit=_EVERY,
                )
                for facet in _COLUMNS:
                    who = (facet, at, hidden_only, asked)
                    read[(*who, "together")] = columns[facet]
                    read[(*who, "alone")] = await access.facet_counts(
                        viewer,
                        facet,
                        asset_filter=asset_filter,
                        hidden_only=hidden_only,
                        limit=_EVERY,
                    )
                    read[(*who, "searched")] = await access.facet_names_matched(
                        viewer,
                        facet,
                        "e",
                        asset_filter=asset_filter,
                        hidden_only=hidden_only,
                        limit=_EVERY,
                    )
    return read


@pytest.mark.integration
async def test_no_column_offers_what_is_being_merged_away(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    shelf = await files_of(temp_db, access, world, actors)
    await carry_the_song(temp_db, world)
    other_song = new_id()
    await temp_db.execute(
        "INSERT INTO songs (id, name, name_sort, created_at) VALUES (?, 'Reef', 'reef', 0)",
        (other_song,),
    )
    for asset_id in shelf.files[:4]:
        await temp_db.execute(
            "INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)", (asset_id, other_song)
        )
    held = await temp_db.fetch_all("SELECT id, name FROM people")
    people = {str(row["name"]): str(row["id"]) for row in held}
    network, kept, going = shelf.sites["network"], people["Cy Fen"], people["Bo Quill"]
    filters = [
        NO_FILTER,
        AssetFilter(where=Where("media_type", ("image",))),
        AssetFilter(where=Where("media_type", ("image", "video"))),
        AssetFilter(where=Where("people", (kept,))),
        AssetFilter(where=Where("sites", (network,))),
        AssetFilter(where=Where("opened")),
        AssetFilter(where=Not(Where("has_people"))),
        AssetFilter(where=Not(Where("has_sites"))),
        AssetFilter(where=AllOf((_ALWAYS,))),
    ]
    before = await _answers(access, actors, filters)

    marks = {
        "person": (going, kept, "Bo Quill"),
        "site": (shelf.sites["near"], shelf.sites["far"], "Near"),
        "song": (other_song, world.song, "Reef"),
    }
    async with temp_db.write() as connection:
        for kind, (losing, keeping, name) in marks.items():
            await merging.mark(
                connection, kind, [merging.Going(losing, name, 1)], keeping=keeping, now=1
            )

    # By the value each column gives them: people and networks by id, the rest by name.
    gone = {"people": {going}, "sites": {"Near"}, "songs": {"Reef"}, "network": set[str]()}
    offered = dict.fromkeys(_COLUMNS, 0)
    after = await _answers(access, actors, filters)
    for asked, was in before.items():
        facet = str(asked[0])
        assert after[asked] == [one for one in was if one.value not in gone[facet]], asked
        offered[facet] += len(was) - len(after[asked])
    assert all(offered[facet] for facet in ("people", "sites", "songs")), offered

    # A network goes with its root Site, whatever Sites are still within it.
    async with temp_db.write() as connection:
        await merging.done(connection, "site", shelf.sites["near"])
        await merging.mark(
            connection,
            "site",
            [merging.Going(network, "Net", 1)],
            keeping=shelf.sites["lone"],
            now=1,
        )
    assert any(before[asked] for asked in before if asked[0] == "network")
    after = await _answers(access, actors, filters)
    assert not any(after[asked] for asked in after if asked[0] == "network")

    # The mark gone, as when the one kept is removed part way: offered again.
    for kind, (_losing, keeping, _name) in marks.items():
        async with temp_db.write() as connection:
            await merging.let_go(connection, kind, keeping)
    async with temp_db.write() as connection:
        await merging.let_go(connection, "site", shelf.sites["lone"])
    assert await _answers(access, actors, filters) == before


@pytest.mark.unit
def test_every_statement_naming_one_asks_whether_it_is_going() -> None:
    """A column added over people, Sites, usernames or songs asks it too, however its counts are kept."""
    naming = {
        facet
        for table in (FACETS, THEIR_FACETS)
        for facet, (joins, _value) in table.items()
        if _NAMES_ONE.search(joins)
    }
    # A network's admin form names its root inside a walk of the Sites.
    assert naming | {"network"} == set(_NOT_GOING) == {*_COLUMNS, "usernames"}
    assert all(_NOT_GOING[facet] in concealed_value(facet) for facet in _NOT_GOING)
    assert set(_NOT_GOING) <= set(SEARCHED_NAMES)

    kept = [STORED_COLUMNS, STORED_MATCHED, BY_KIND_COLUMNS, BY_KIND_MATCHED, BY_VIEWED_COLUMNS]
    kept += [*BY_THING_COLUMNS.values(), *BY_THING_MATCHED.values(), *CARRYING_COLUMNS.values()]
    asked = 0
    for columns in kept:
        for facet, statement in columns.items():
            assert bool(_NAMES_ONE.search(statement)) == (facet in _NOT_GOING), facet
            if facet in _NOT_GOING:
                asked += 1
                for theirs in (False, True):
                    assert _NOT_GOING[facet] in stored_for(statement, theirs=theirs), facet
    assert asked > len(kept)
