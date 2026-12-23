# SPDX-License-Identifier: AGPL-3.0-or-later
"""A column searched by name answers what its own column answers, kept to the names holding the
text: every searched column, for every way a vault can stand, under every way the column is read
(stored, per kind, under one thing, from the files), so a count equals choosing the value and a
name the column leaves out is never found."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from sift.kernel.access import AllOf, AssetFilter, Concealment, Repository, Viewer, Where
from sift.kernel.access.repository.asset_facets import SEARCHED_NAMES
from sift.kernel.access.repository.read_facet_search import NAMES_FILES
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import carry_the_song
from sift.testing.fixtures import Actors, World, hide

#: True of every file, and no stored count answers it.
_ALWAYS = Where("added_from", (0,))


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


def _filters(world: World) -> list[AssetFilter]:
    return [
        AssetFilter(),
        AssetFilter(where=Where("media_type", ("video",))),
        AssetFilter(where=Where("people", (world.person,))),
        AssetFilter(where=Where("sites", (world.site,))),
        AssetFilter(where=AllOf((_ALWAYS,))),
        AssetFilter(where=AllOf((Where("media_type", ("video", "image")), _ALWAYS))),
    ]


def _name(one: FacetCount) -> str:
    return one.label if one.label is not None else one.value


async def _more_names(temp_db: Database, world: World) -> None:
    """A second person, two photo sets of one name, a network over the world's Site."""
    person, first, second, network = new_id(), new_id(), new_id(), new_id()
    statements: list[tuple[str, tuple[object, ...]]] = [
        ("INSERT INTO people (id, name, created_at) VALUES (?, 'Elina Sorrel', 0)", (person,)),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (world.twin, person)),
        ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (world.solo, person)),
        ("INSERT INTO photo_sets (id, name, created_at) VALUES (?, 'dunes', 0)", (first,)),
        ("INSERT INTO photo_sets (id, name, created_at) VALUES (?, 'dunes', 0)", (second,)),
        ("INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)", (first, world.solo)),
        (
            "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)",
            (second, world.solo),
        ),
        (
            "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)",
            (second, world.loose),
        ),
        ("INSERT INTO sites (id, name) VALUES (?, 'Tidecrest')", (network,)),
        ("UPDATE sites SET parent_id = ? WHERE id = ?", (network, world.site)),
    ]
    for sql, params in statements:
        await temp_db.execute(sql, params)


async def _searches_agree(access: Repository, actors: Actors, world: World) -> int:
    """Each searched column's answer to every piece of every name it shows, and to a name nobody
    holds, against its own column; how many answers were compared."""
    compared = 0
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for asset_filter in _filters(world):
                for facet in sorted(SEARCHED_NAMES):
                    whole = [
                        one
                        for one in await access.facet_counts(
                            viewer,
                            facet,
                            asset_filter=asset_filter,
                            hidden_only=hidden_only,
                            limit=200,
                        )
                        if one.value not in ("any", "none")
                    ]
                    texts = {"zz no such name"} | {
                        piece
                        for one in whole
                        for piece in (_name(one), _name(one)[1:3].upper(), _name(one)[-1])
                    }
                    for text in sorted(texts):
                        found = await access.facet_names_matched(
                            viewer,
                            facet,
                            text,
                            asset_filter=asset_filter,
                            hidden_only=hidden_only,
                            limit=200,
                        )
                        wanted = [one for one in whole if text.lower() in _name(one).lower()]
                        assert found == wanted, (facet, text, viewer.role, asset_filter)
                        compared += 1
    return compared


async def test_every_searched_column_answers_what_its_own_column_answers(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await carry_the_song(temp_db, world)
    await _more_names(temp_db, world)
    assert await _searches_agree(access, actors, world) > 500
    for kind, thing, who in (
        ("tag", world.tag, actors.admin),
        ("person", world.person, actors.admin),
        ("photo_set", world.photo_set, actors.guest),
    ):
        await hide(temp_db, kind, thing, who.id)
        await _searches_agree(access, actors, world)


async def test_a_search_cuts_to_the_limit_after_matching(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """A value past the limit of the column is found by typing its name."""
    await _more_names(temp_db, world)
    for facet in ("people", "photo_sets"):
        every = await access.facet_counts(actors.admin, facet, limit=200)
        named = [one for one in every if one.value not in ("any", "none")]
        assert len(named) > 1, facet
        for one in named[1:]:
            found = await access.facet_names_matched(actors.admin, facet, _name(one), limit=1)
            assert found == [one], (facet, one)


async def test_a_names_list_starts_from_the_names(temp_db: Database, access: Repository) -> None:
    """Each name is tested once and its files are sought by it, not every file's name tested."""
    for facet in SEARCHED_NAMES:
        plan = [
            str(row[3])
            for row in await temp_db.fetch_all(
                # nosemgrep: sift-no-string-built-sql
                "EXPLAIN QUERY PLAN SELECT fxm.asset_id FROM " + SEARCHED_NAMES[facet][1],  # noqa: S608
            )
        ]
        # A network's names are walked down from each root under the inner alias.
        led = "SCAN fxr" if facet == "network" else "SCAN fxn"
        names = next(at for at, step in enumerate(plan) if step.startswith(led))
        files = next(at for at, step in enumerate(plan) if " fxm " in step)
        assert names < files and plan[files].startswith("SEARCH fxm"), (facet, plan)


def test_every_searched_column_says_what_its_names_hold() -> None:
    """Off the kept counts alone, never the rows that tie a thing to each of its files."""
    assert set(NAMES_FILES) == set(SEARCHED_NAMES)
    for facet, counted in NAMES_FILES.items():
        assert " fxm " not in counted, facet


#: A thing of each searched column called 'reef' holding one file; `:id` the thing's.
_REEF = {
    "photo_sets": (
        "INSERT INTO photo_sets (id, name, created_at) VALUES (:id, 'reef', 0)",
        "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (:id, :file)",
    ),
    "collections": (
        "INSERT INTO collections (id, name, created_at) VALUES (:id, 'reef', 0)",
        "INSERT INTO collection_items (collection_id, asset_id, added_at) VALUES (:id, :file, 0)",
    ),
    "tags": (
        "INSERT INTO tags (id, name, created_at) VALUES (:id, 'reef', 0)",
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (:file, :id)",
    ),
    "songs": (
        "INSERT INTO songs (id, name, created_at) VALUES (:id, 'reef', 0)",
        "INSERT INTO song_files (asset_id, song_id) VALUES (:file, :id)",
    ),
    "artists": (
        "INSERT INTO artists (id, name, created_at) VALUES (:id, 'reef', 0)",
        "INSERT INTO songs (id, name, created_at) VALUES (:id, 'shore', 0)",
        "INSERT INTO song_artists (song_id, artist_id, position) VALUES (:id, :id, 0)",
        "INSERT INTO song_files (asset_id, song_id) VALUES (:file, :id)",
    ),
    "usernames": (
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (:id, :site, 'reef', 0)",
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (:file, :id)",
    ),
    "network": (
        "INSERT INTO sites (id, name) VALUES (:id, 'reef')",
        "INSERT INTO sites (id, name, parent_id) VALUES (:other, 'cove', :id)",
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (:id, :other, 'tern', 0)",
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (:file, :id)",
    ),
}


@pytest.mark.parametrize("facet", sorted(_REEF))
async def test_under_a_filter_the_walk_starts_from_whichever_side_holds_fewer_files(
    facet: str,
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name holding fewer files than the kind kept is walked from its files, each asked its kind
    rather than the kind's every file listed; a kind holding none, or fewer than the name, is
    walked from the kind. The answer is the same either way (above)."""
    bound = {"id": new_id(), "other": new_id(), "file": world.solo, "site": world.site}
    for made in _REEF[facet]:
        names = {name: value for name, value in bound.items() if f":{name}" in made}
        await temp_db.execute(made, names)
    # Tags and collections are kept per kind too, and walked until those counts are whole.
    await temp_db.execute("UPDATE visibility_by_link SET upto = '', done = 0")
    asked: list[str] = []
    fetch_all = temp_db.fetch_all

    async def heard(sql: str, *params: object) -> list[Any]:
        asked.append(sql)
        return await fetch_all(sql, *params)  # type: ignore[arg-type]

    monkeypatch.setattr(temp_db, "fetch_all", heard)
    for kind, everywhere, from_names in (
        ("video", False, True),
        ("image", False, False),
        ("video", True, False),
    ):
        if everywhere:
            for row in await fetch_all("SELECT id FROM assets WHERE id <> ?", (world.solo,)):
                names = {"id": bound["id"], "file": str(row["id"])}
                await temp_db.execute(_REEF[facet][-1], names)
        asked.clear()
        await access.facet_names_matched(
            actors.admin,
            facet,
            "reef",
            asset_filter=AssetFilter(where=Where("media_type", (kind,))),
        )
        walked = [sql for sql in asked if "AS facet_value" in sql]
        assert walked and ("fxn.name" in walked[-1]) is from_names, kind
        assert ("SELECT k.rowid FROM assets k" in walked[-1]) is not from_names, kind
