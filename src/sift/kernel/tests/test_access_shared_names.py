# SPDX-License-Identifier: AGPL-3.0-or-later
"""A name two things share is counted, for anybody but an admin, once from their own files: the
same counts an admin's statement gives over those files, at a cost the files they are not shown
never move, and that does not multiply their files by the names shared."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility_by_media,
)
from sift.kernel.access.repository import their_facets
from sift.kernel.access.repository.asset_facets import BY_THING_COLUMNS, STORED_COLUMNS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import counts_first
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.kernel.tests.test_access_column_scope import _STATISTICS, _file, _told
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

#: The kinds whose names repeat: how one is made on a Site of its own, and how a file is put under
#: it. A tag's name is unique, so no two share one.
_MADE = {
    "photo_sets": "INSERT INTO photo_sets (id, name, created_at) VALUES (?1, ?2, 0)",
    "collections": "INSERT INTO collections (id, name, created_at) VALUES (?1, ?2, 0)",
    "songs": "INSERT INTO songs (id, name, created_at) VALUES (?1, ?2, 0)",
    "usernames": "INSERT INTO usernames (id, name, site_id, created_at) VALUES (?1, ?2, ?1, 0)",
}
_PUT = {
    "photo_sets": "INSERT INTO photo_set_items (asset_id, photo_set_id, added_at) VALUES (?, ?, 0)",
    "collections": "INSERT INTO collection_items (asset_id, collection_id, added_at)"
    " VALUES (?, ?, 0)",
    "songs": "INSERT INTO song_files (asset_id, song_id, source, added_at)"
    " VALUES (?, ?, 'acoustid', 0)",
    "usernames": "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
    " VALUES (?, ?, 'watermark', 0)",
}
_SHARING = sorted(_MADE)


async def _thing(db: Database, column: str, name: str, files: Sequence[str]) -> str:
    made = new_id()
    if column == "usernames":
        await db.execute(
            "INSERT INTO sites (id, name, created_at) VALUES (?, ?, 0)", (made, f"site {made}")
        )
    await db.execute(_MADE[column], (made, name))
    await _put(db, column, made, files)
    return made


async def _put(db: Database, column: str, thing: str, files: Sequence[str]) -> None:
    for asset_id in files:
        await db.execute(_PUT[column], (asset_id, thing))


@dataclass
class _Files:
    root: str
    shown: list[str]
    #: Never shared with the guest; `last` sorts after every other file and is under a thing from
    #: the start, so a read never once ends on the end of a table.
    kept: list[str]
    last: str


@pytest.fixture
async def files(
    access: Repository, actors: Actors, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> _Files:
    """The library, its Photo Sets read as they are until their counts by name are whole."""
    monkeypatch.setattr(visibility_by_media, "RUN_FILLS", False)
    await temp_db.execute("UPDATE visibility_by_set_name SET upto = '', done = 0")
    root = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'root', '/library', ?)",
        (root, _EPOCH),
    )
    shown = [await _file(temp_db, root) for _ in range(24)]
    kept = [await _file(temp_db, root) for _ in range(60)]
    last = await _file(temp_db, root)
    await _share(access, actors, shown)
    return _Files(root, shown, kept, last)


async def _share(access: Repository, actors: Actors, shown: Sequence[str]) -> None:
    for asset_id in shown:
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)


async def _read(
    db: Database, viewer: Viewer, column: str, term: Where | None = None, hidden_only: bool = False
) -> tuple[int, list[tuple[str, int]], list[str]]:
    """The column's steps, its rows and the statements asked for it."""
    counted = Counted(db.path)
    try:
        rows = await FileReads(cast(Any, counted), cast(Any, None)).facet_counts(
            viewer,
            column,
            asset_filter=AssetFilter(where=term) if term else AssetFilter(),
            hidden_only=hidden_only,
            limit=200,
        )
    finally:
        counted.connection.close()
    named = [(row.value, row.count) for row in rows if row.value not in ("any", "none")]
    return counted.steps, named, counted.texts


async def _as_admins_ask(db: Database, statement: str, viewer: Viewer, **asked: Any) -> list[Any]:
    """An admin's own statement asked of `viewer`'s rows: what the turned one must answer."""
    bound = {"viewer": viewer.id, "limit": 200, "reveal": 0, "reveal_named": 0, "hidden_only": 0}
    return [tuple(row) for row in await db.fetch_all(statement, bound | asked)]


async def _names_shared(db: Database, column: str, files: _Files) -> None:
    """`Reef` on a thing the guest sees part of, one they see whole and one they see none of, a
    file under two of them wherever the kind allows; `kelp` spelled two ways; one name alone."""
    shown, kept = files.shown, files.kept
    twice = [] if column == "songs" else shown[2:4]
    await _thing(db, column, "Reef", [*shown[0:4], *kept[0:5]])
    await _thing(db, column, "Reef", [*twice, *shown[4:7]])
    await _thing(db, column, "Reef", kept[5:9])
    await _thing(db, column, "Kelp", shown[10:12])
    await _thing(db, column, "kelp", shown[7:10])
    await _thing(db, column, "Dune", [*shown[12:14], kept[9]])
    await _thing(db, column, "Unseen", kept[10:12])
    await _thing(db, column, "Unseen", kept[12:14])


@pytest.mark.parametrize("column", _SHARING)
async def test_a_shared_name_counts_a_guests_files_once_as_the_admins_statement_does(
    actors: Actors, files: _Files, temp_db: Database, column: str
) -> None:
    await _names_shared(temp_db, column, files)
    await hide(temp_db, "asset", files.shown[0], actors.guest.id)

    _, named, texts = await _read(temp_db, actors.guest, column)

    assert counts_first(STORED_COLUMNS[column]) in texts
    # Seven files under the two they see, one of them hidden; none of the kept nine.
    kelp = {("Kelp", 5)} if column == "usernames" else {("Kelp", 2), ("kelp", 3)}
    assert set(named) == {("Reef", 6), ("Dune", 2)} | kelp
    for viewer in (actors.guest, actors.admin):
        for reveal in (0, 1):
            for hidden_only in (0, 1):
                asked = {"reveal": reveal, "reveal_named": reveal, "hidden_only": hidden_only}
                every = await _as_admins_ask(temp_db, STORED_COLUMNS[column], viewer, **asked)
                turned = await _as_admins_ask(
                    temp_db, counts_first(STORED_COLUMNS[column]), viewer, **asked
                )
                assert turned == every, (viewer.role, asked)
    # Hidden open, the hidden file is counted; asked for alone, it is all there is.
    opened = replace(actors.guest, show_hidden=True)
    assert ("Reef", 7) in (await _read(temp_db, opened, column))[1]
    assert (await _read(temp_db, opened, column, hidden_only=True))[1] == [("Reef", 1)]


@pytest.mark.parametrize("statistics", _STATISTICS)
@pytest.mark.parametrize("column", _SHARING)
async def test_kept_files_under_a_shared_name_cost_a_guest_nothing_and_are_never_counted(
    actors: Actors, files: _Files, temp_db: Database, column: str, statistics: str
) -> None:
    await _told(temp_db, statistics)
    first = await _thing(temp_db, column, "Reef", files.shown[:4])
    second = await _thing(temp_db, column, "Reef", [*files.shown[4:8], files.last])
    before = await _read(temp_db, actors.guest, column)
    assert before[1] == [("Reef", 8)]
    admin = await _read(temp_db, actors.admin, column)

    for more in (files.kept[:10], files.kept[10:]):
        await _put(temp_db, column, first, more[::2])
        await _put(temp_db, column, second, more[1::2])
        assert await _read(temp_db, actors.guest, column) == before

    # An admin, shown the kept files, reads and counts them.
    after = await _read(temp_db, actors.admin, column)
    assert after[0] > admin[0] and after[1] == [("Reef", 69)]


async def _under(db: Database, thing: str, files: _Files) -> tuple[Where, Any]:
    """One Site or person over every file shown and the last kept one, and a way to put more
    files under it: the Site through one within it."""
    top, within = new_id(), new_id()
    if thing == "person":
        await db.execute("INSERT INTO people (id, name, created_at) VALUES (?, 'Juno', 0)", (top,))
        put = "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)"
    else:
        await db.execute("INSERT INTO sites (id, name, created_at) VALUES (?, 'top', 0)", (top,))
        await db.execute(
            "INSERT INTO sites (id, name, created_at, parent_id) VALUES (?, 'in', 0, ?)",
            (within, top),
        )
        await db.execute(_MADE["usernames"], (within, "Juno"))
        put = "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)"

    async def more(under: Sequence[str]) -> None:
        for asset_id in under:
            await db.execute(put, (asset_id, top if thing == "person" else within))

    await more([*files.shown[2:], files.last])
    return Where("people" if thing == "person" else "sites", (top,)), more


@pytest.mark.parametrize("statistics", _STATISTICS)
@pytest.mark.parametrize("thing", ["person", "site"])
async def test_a_shared_name_under_one_thing_costs_a_guest_nothing_for_the_kept_files_there(
    actors: Actors, files: _Files, temp_db: Database, thing: str, statistics: str
) -> None:
    await _told(temp_db, statistics)
    term, more = await _under(temp_db, thing, files)
    first = await _thing(temp_db, "collections", "Reef", files.shown[:4])
    second = await _thing(temp_db, "collections", "Reef", [*files.shown[3:8], files.last])
    statement = BY_THING_COLUMNS[thing]["collections"]
    before = await _read(temp_db, actors.guest, "collections", term)
    assert counts_first(statement) in before[2]
    # The first two are not under it, and the fourth is in both.
    assert before[1] == [("Reef", 6)]
    asked = {"thing": term.values[0]}
    assert await _as_admins_ask(temp_db, statement, actors.guest, **asked) == before[1]

    for under in (files.kept[:10], files.kept[10:]):
        await more(under)
        await _put(temp_db, "collections", first, under[::2])
        await _put(temp_db, "collections", second, under[1::2])
        assert await _read(temp_db, actors.guest, "collections", term) == before

    assert (await _read(temp_db, actors.admin, "collections", term))[1] == [("Reef", 67)]


async def _pairs(db: Database, column: str, names: str, files: Sequence[str]) -> None:
    """Two things of each name, one file under each."""
    for name, one, other in zip(names, files[::2], files[1::2], strict=True):
        await _thing(db, column, name, [one])
        await _thing(db, column, name, [other])


@pytest.mark.parametrize("statistics", _STATISTICS)
@pytest.mark.parametrize("column", _SHARING)
async def test_a_guests_cost_never_multiplies_their_files_by_the_names_shared(
    access: Repository,
    actors: Actors,
    files: _Files,
    temp_db: Database,
    column: str,
    statistics: str,
) -> None:
    """Eleven more shared names cost what they cost whether the guest is shown 24 files or 72,
    and eleven more after them no more again: their files are walked once, and so are the names."""
    await _told(temp_db, statistics)

    async def steps() -> int:
        return (await _read(temp_db, actors.guest, column))[0]

    await _pairs(temp_db, column, "a", files.shown[:2])
    one_name = await steps()
    await _pairs(temp_db, column, "bcdefghijkl", files.shown[2:])
    twelve_names = await steps()
    bare = [await _file(temp_db, files.root) for _ in range(48)]
    await _share(access, actors, bare)
    twelve_over_more = await steps()
    added = f"DELETE FROM {column} WHERE name > 'a'"  # noqa: S608 (one of the four keys above)
    # nosemgrep: sift-no-string-built-sql
    await temp_db.execute(added)
    one_over_more = await steps()

    # Less than one step a file more, where a walk for each name is several for each of them.
    assert (twelve_over_more - one_over_more) - (twelve_names - one_name) < len(bare)

    # The names alone, over the same files: twice as many added cost at most a little over twice.
    await _pairs(
        temp_db, column, "bcdefghijkl", files.shown[2:] if column != "songs" else bare[:22]
    )
    first = await steps() - one_over_more
    await _pairs(temp_db, column, "mnopqrstuvw", bare[22:44])
    assert await steps() - one_over_more < 2.2 * first


@pytest.mark.parametrize("seen", [0, 4])
@pytest.mark.parametrize("column", _SHARING)
async def test_a_column_no_two_things_share_a_name_in_reads_no_file(
    access: Repository,
    actors: Actors,
    files: _Files,
    temp_db: Database,
    column: str,
    seen: int,
) -> None:
    """Whether the guest is shown one thing of the kind or none, more files cost nothing."""
    await _thing(temp_db, column, "Reef", [*files.shown[:seen], files.last])
    before = await _read(temp_db, actors.guest, column)
    assert before[1] == ([("Reef", seen)] if seen else [])
    await _share(access, actors, files.kept)
    assert await _read(temp_db, actors.guest, column) == before


async def test_a_statement_written_another_way_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A changed statement stops at its first read, never reads the files nobody showed them."""
    told = STORED_COLUMNS["photo_sets"]
    turn = counts_first.__wrapped__
    with pytest.raises(ValueError, match="shared name's count"):
        turn(told.replace("m.asset_id\n WHERE", "+m.asset_id\n WHERE"))
    with pytest.raises(ValueError, match="shared name's count"):
        turn(told.replace("files FROM counted\n", "files FROM counted  \n"))
    monkeypatch.setattr(their_facets, "_UNDER", {})
    with pytest.raises(ValueError, match="thing's files"):
        turn(BY_THING_COLUMNS["person"]["collections"])
