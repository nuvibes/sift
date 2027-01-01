# SPDX-License-Identifier: AGPL-3.0-or-later
"""The cards of every wall, the Photo Sets reads and App History while a large hide is being paid: they answer,
and with the numbers they end at."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import Repository, Role, Viewer, merging, visibility, visibility_refill
from sift.kernel.access.history_events import events_recent
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.kept_counts import SAID
from sift.kernel.access.repository.entities import CARD_TABS
from sift.kernel.access.viewer import Concealment
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.library import hidden_row

Library = tuple[FixtureLibrary, Database, Repository, str]

_ROOT = (
    "SELECT root_id AS id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
)
#: The busiest things of a kind and a few the reader has nothing of: what a wall's page holds.
_PAGE = (
    "SELECT object_id AS id FROM (SELECT object_id, permitted FROM viewer_entity_counts"
    " WHERE user_id = :user AND kind = :kind ORDER BY permitted DESC, object_id LIMIT 50)"
    " UNION SELECT object_id FROM (SELECT object_id FROM viewer_entity_counts"
    " WHERE user_id = :user AND kind = :kind ORDER BY permitted, object_id LIMIT 10)"
)
_DELETING = (
    "INSERT INTO photo_set_deleting (photo_set_id, actor_kind, recorded, started_at)"
    " VALUES (?, 'user', 1, 0)"
)


@pytest.fixture
async def library(
    tmp_path: Path, built_library: Built, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Library]:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=2)
    await database.connect()
    try:
        await database.initialize_schema()
        [root] = await database.fetch_all(_ROOT)
        settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
        yield lib, database, Repository(database, ContentStore(database, settings)), str(root["id"])
    finally:
        await database.close()


def _readers(lib: FixtureLibrary) -> dict[str, Viewer]:
    """The one who hides, in each way Hidden can stand, and one who is owed nothing."""
    return {
        "shut": Viewer(id=lib.admin, role=Role.ADMIN),
        "locked tiles": Viewer(id=lib.admin, role=Role.ADMIN, concealment=Concealment.PLACEHOLDER),
        "open": Viewer(id=lib.admin, role=Role.ADMIN, show_hidden=True),
        "guest": Viewer(id=lib.guests[0], role=Role.GUEST),
    }


async def _pages(database: Database, lib: FixtureLibrary) -> dict[str, list[str]]:
    return {
        kind: [
            str(row["id"])
            for row in await database.fetch_all(_PAGE, {"user": lib.admin, "kind": kind})
        ]
        for kind in CARD_TABS
    }


async def _told(
    database: Database, repository: Repository, viewer: Viewer, pages: dict[str, list[str]]
) -> dict[str, object]:
    """Every read of this file, as one reader is answered."""
    cards = {
        f"cards of {kind}": await repository.card_counts(viewer, kind, ids)
        for kind, ids in pages.items()
    }
    sorts = ("name_az", "largest", "largest_total", "longest_total")
    walls = {
        f"wall {sort}": await repository.list_photo_sets(viewer, sort=sort, limit=200)
        for sort in sorts
    }
    return {
        **cards,
        **walls,
        "wall typed": await repository.list_photo_sets(viewer, "1", anywhere=True, limit=200),
        "column": await repository.facet_columns(viewer, ("photo_sets",), limit=200),
        "column searched": await repository.facet_names_matched(viewer, "photo_sets", "1"),
        "names": await repository.photo_set_names(viewer, pages["photo_set"]),
        "folders": await repository.facet_columns(viewer, ("in",), limit=200),
        "history": await presses_recent(database, viewer, limit=50),
        "people": await repository.known_people_page(viewer, limit=200),
    }


async def _under_way(database: Database, lib: FixtureLibrary) -> None:
    """A person, a Site and a song being merged away and a Photo Set being deleted, all of the
    pages asked about."""
    marks = (
        ("person", lib.person, lib.small_person),
        ("site", lib.site, None),
        ("song", lib.song, None),
    )
    async with database.write() as connection:
        for kind, going, keeping in marks:
            one = [merging.Going(going, "Bryn C", 1)]
            await merging.mark(connection, kind, one, keeping=keeping or "kept", now=1)
        await connection.execute(_DELETING, (lib.photo_set,))


@pytest.mark.parametrize("theirs", [0, 1], ids=["from what is owed", "from their files"])
@pytest.mark.parametrize("under_way", [False, True], ids=["alone", "merging and deleting"])
async def test_every_card_and_photo_set_read_answers_as_it_will_once_all_is_paid(
    library: Library, under_way: bool, theirs: int
) -> None:
    lib, database, repository, root = library
    if under_way:
        await _under_way(database, lib)
    pages, readers = await _pages(database, lib), _readers(lib)
    before = {name: await _told(database, repository, one, pages) for name, one in readers.items()}

    await database.execute(*hidden_row("root", root, lib.admin))
    assert await database.fetch_one("SELECT 1 FROM visibility_owing") is not None
    # Read one way to the last page, whichever the hide chose.
    await database.execute("UPDATE visibility_owing SET theirs = ?", (theirs,))
    samples = [
        {name: await _told(database, repository, one, pages) for name, one in readers.items()}
    ]
    paid = 0
    while await visibility_refill.next_page(database):
        paid += 1
        if paid % 4 == 0:
            samples.append(
                {
                    name: await _told(database, repository, one, pages)
                    for name, one in readers.items()
                }
            )
    assert await database.fetch_one("SELECT 1 FROM visibility_owing") is None
    after = {name: await _told(database, repository, one, pages) for name, one in readers.items()}

    assert len(samples) >= 3
    for at, sample in enumerate(samples):
        for name, told in sample.items():
            for asked, answer in told.items():
                assert answer == after[name][asked], (at, name, asked)
    for asked in after["shut"]:
        assert after["shut"][asked] != before["shut"][asked], f"the hide moves nothing of {asked}"
    # A cover of the made library is only chosen once something of it moves.
    for asked in after["guest"]:
        if not asked.startswith(("wall", "people")):
            assert after["guest"][asked] == before["guest"][asked], asked
    async with database.write() as connection:
        assert await visibility.differences(connection) == []


#: One thing of a kind with every file in Hidden and the thing itself shown, by its files' rows.
_ALL_IN_HIDDEN = (
    "SELECT object_id AS id FROM viewer_entity_counts WHERE user_id = ? AND kind = ?"
    " AND permitted > 0 AND permitted = concealed ORDER BY object_id LIMIT 1"
)
_ACT = (
    "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
    " actor_kind, actor_id, object_kind, object_id)"
    " VALUES (?, 'ledger', '', '', '{}', 9000000000000, 'decided', 'user', ?, ?, ?)"
)
_NAMED = "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, ?, ?)"


async def _hidden(database: Database, lib: FixtureLibrary, root: str, hidden: int) -> None:
    """The library folder hidden or shown, and every page of it paid."""
    if hidden:
        await database.execute(*hidden_row("root", root, lib.admin))
    else:
        await database.execute("DELETE FROM root_user_state WHERE user_id = ?", (lib.admin,))
    while await visibility_refill.next_page(database):
        pass


async def test_no_act_tells_of_a_thing_a_large_hide_takes_whole(library: Library) -> None:
    lib, database, _repository, root = library
    shut, opened = _readers(lib)["shut"], _readers(lib)["open"]
    await _hidden(database, lib, root, 1)
    things = {
        kind: str(row["id"])
        for kind in SAID
        for row in await database.fetch_all(_ALL_IN_HIDDEN, (lib.admin, kind))
    }
    assert len(things) >= 3, things
    await _hidden(database, lib, root, 0)
    acts: dict[str, str] = {}
    async with database.write() as connection:
        for kind, thing in things.items():
            done_with, about = new_id(), new_id()
            await connection.execute(_ACT, (done_with, lib.admin, kind, thing))
            await connection.execute(_ACT, (about, lib.admin, None, None))
            await connection.execute(_NAMED, (about, kind, thing))
            acts |= {done_with: f"done with a {kind}", about: f"about a {kind}"}

    async def told(viewer: Viewer) -> set[str]:
        events = await events_recent(database, viewer, limit=100)
        return {acts[one.id] for one in events if one.id in acts}

    assert await told(shut) == set(acts.values())
    await database.execute(*hidden_row("root", root, lib.admin))
    assert await database.fetch_one("SELECT 1 FROM visibility_owing") is not None
    assert await told(shut) == set()
    assert await told(opened) == set(acts.values())
    while await visibility_refill.next_page(database):
        pass
    assert await database.fetch_one("SELECT 1 FROM visibility_owing") is None
    assert await told(shut) == set()
    assert await told(opened) == set(acts.values())
