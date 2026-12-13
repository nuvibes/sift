# SPDX-License-Identifier: AGPL-3.0-or-later
"""Smart Search and the lookalike strip rank only what the asker may see.

A guest whose 300 nearest files are hidden from them is owed a full page of their own, in
nearest order, asked for the same number of times as if those files were not there.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import SIMILARITY, Repository, Role, Viewer
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.slices.search.filters import FilterCompiler
from sift.slices.semantic import kept, kept_files
from sift.slices.semantic import store as store_module
from sift.slices.semantic.search import SemanticSearch
from sift.slices.semantic.similar import Similar, Tier
from sift.slices.semantic.store import DIMENSION, VectorStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

router = importlib.import_module("sift.slices.semantic.router")

REVISION = "test-model"
HIDDEN_NEARER = 300
VISIBLE = 60


def unit(*leading: float) -> list[float]:
    values = [*leading, *([0.0] * (DIMENSION - len(leading)))]
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values]


class Service:
    """The service's two answers over the real store; no model."""

    def __init__(self, store: VectorStore) -> None:
        self.store = store
        self.asked: list[int] = []

    async def describe_query(self, text: str) -> list[float] | None:
        return unit(1.0)

    async def nearest(self, vector: list[float], *, limit: int, asker: Viewer | None) -> Any:
        self.asked.append(limit)
        return await self.store.nearest(vector, revision=REVISION, limit=limit, asker=asker)

    async def similar_to(self, asset_id: str, *, limit: int = 200, asker: Viewer | None) -> Similar:
        vector = await self.store.describes(asset_id, revision=REVISION)
        found = await self.nearest(vector, limit=limit, asker=asker)
        return Similar(
            tier=Tier.LOOKS,
            neighbours=tuple((n.asset_id, n.distance) for n in found if n.asset_id != asset_id),
        )


@dataclass
class Library:
    db: Database
    access: Repository
    store: VectorStore
    guest: Viewer
    admin: Viewer
    keeper: Viewer
    subject: str
    visible: list[str]
    hidden: list[str]


@pytest.fixture
async def library(temp_db: Database) -> Library:
    """Visible files further from the words in order; hidden ones all nearer. The keeper is an
    admin whose own vault holds the nearer ones."""
    await temp_db.initialize_schema()
    guest = await create_user(temp_db, Role.GUEST)
    admin = await create_user(temp_db, Role.ADMIN)
    keeper = await create_user(temp_db, Role.ADMIN)
    subject = new_id()
    visible = [new_id() for _ in range(VISIBLE)]
    hidden = [new_id() for _ in range(HIDDEN_NEARER)]
    placed = [(subject, "mine"), *((one, "mine") for one in visible)]
    placed += [(one, "theirs") for one in hidden]
    async with temp_db.write() as c:
        for root in ("mine", "theirs"):
            await c.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (root, root, f"/library/{root}"),
            )
        await c.execute(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES ('g', 'root', 'mine', ?, 'share', 0)",
            (guest.id,),
        )
        for asset_id, root in placed:
            await c.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                " VALUES (?, ?, 1, 'image', 0)",
                (asset_id, f"digest-{asset_id}"),
            )
            await c.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                (new_id(), asset_id, root, asset_id, asset_id),
            )
        await c.executemany(
            "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
            " VALUES (?, ?, 1, 0, 0)",
            [(one, keeper.id) for one in hidden],
        )
    store = VectorStore(temp_db)
    await store.put(subject, [(0, unit(1.0))], revision=REVISION)
    for index, one in enumerate(hidden):
        await store.put(one, [(0, unit(1.0, 0.001 * (index + 1)))], revision=REVISION)
    for index, one in enumerate(visible):
        await store.put(one, [(0, unit(1.0, 0.5 + 0.01 * index))], revision=REVISION)
    access = Repository(temp_db, None)  # type: ignore[arg-type]
    return Library(temp_db, access, store, guest, admin, keeper, subject, visible, hidden)


async def _search(
    library: Library, viewer: Viewer, query: str, *, by_meaning: bool = False
) -> tuple[Any, ...]:
    service = Service(library.store)
    compiler = FilterCompiler(library.access, semantic=SemanticSearch(service))  # type: ignore[arg-type]
    narrowed = await compiler.narrow(viewer, {"q": query}, by_meaning=by_meaning, need=50)
    page = await library.access.visible_assets(
        viewer, limit=50, offset=0, asset_filter=narrowed.asset_filter, sort=SIMILARITY
    )
    return [view.asset.id for view in page.items], narrowed.complete, service.asked


async def test_a_guest_gets_a_full_page_of_their_own_files_in_nearest_order(
    library: Library,
) -> None:
    ids, complete, asked = await _search(library, library.guest, "words", by_meaning=True)

    assert ids == [library.subject, *library.visible[:49]]
    assert complete is True
    assert asked == [200]


async def test_the_asks_are_the_same_whatever_is_hidden(library: Library) -> None:
    """How many times the index is asked can tell nobody how many hidden files lie near."""
    _, _, near = await _search(library, library.guest, "words", by_meaning=True)
    await library.store.prune(library.hidden)
    _, _, none = await _search(library, library.guest, "words", by_meaning=True)

    assert near == none


async def test_like_ranks_only_what_the_guest_may_see(library: Library) -> None:
    ids, complete, _ = await _search(library, library.guest, f"like:{library.subject}")

    assert ids == library.visible[:50]
    assert complete is True


async def test_the_lookalike_strip_shows_what_the_guest_may_see(library: Library) -> None:
    page = await router.find_similar(
        library.subject,
        service=Service(library.store),
        access=library.access,
        viewer=library.guest,
    )

    assert [item.id for item in page.items] == library.visible[:24]


async def test_an_admins_answer_and_statement_are_unchanged(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    reads = library.db.fetch_all

    async def reading(sql: Any, *args: Any) -> Any:
        asked.append(sql)
        return await reads(sql, *args)

    monkeypatch.setattr(library.db, "fetch_all", reading)
    found = await library.store.nearest(
        unit(1.0), revision=REVISION, limit=400, asker=library.admin
    )
    unscoped = await library.store.nearest(unit(1.0), revision=REVISION, limit=400)

    assert found == unscoped
    # The frames' copy is read in the background after the first ask; until it is whole, the table.
    reading_the_copy = (kept._COUNTED, kept_files.KeptFrames.batch)
    # The second ask may find it whole already; either way no scoped statement is run.
    rest = [one for one in asked if one not in reading_the_copy]
    assert rest[0] == store_module._NEAREST and set(rest) == {store_module._NEAREST}


async def test_a_shut_vault_is_not_ranked_and_an_open_one_is(library: Library) -> None:
    shut, complete, asked = await _search(library, library.keeper, "words", by_meaning=True)
    opened, _, _ = await _search(
        library, replace(library.keeper, show_hidden=True), "words", by_meaning=True
    )

    assert shut == [library.subject, *library.visible[:49]]
    assert (complete, asked) == (True, [200])
    assert opened[:2] == [library.subject, library.hidden[0]]


async def test_files_are_ranked_among_what_the_guest_may_see(library: Library) -> None:
    found = await library.store.nearest_files(
        unit(1.0), revision=REVISION, limit=10, asker=library.guest
    )

    assert [one for one, _ in found] == [library.subject, *library.visible[:9]]


async def test_a_shut_vault_is_not_ranked_by_file_and_an_open_one_is(library: Library) -> None:
    shut = await library.store.nearest_files(
        unit(1.0), revision=REVISION, limit=10, asker=library.keeper
    )
    opened = await library.store.nearest_files(
        unit(1.0), revision=REVISION, limit=10, asker=replace(library.keeper, show_hidden=True)
    )

    assert [one for one, _ in shut] == [library.subject, *library.visible[:9]]
    assert [one for one, _ in opened] == [library.subject, *library.hidden[:9]]


async def test_an_admin_ranks_files_by_the_plain_statement(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    reads = library.db.fetch_all

    async def reading(sql: Any, *args: Any) -> Any:
        asked.append(sql)
        return await reads(sql, *args)

    monkeypatch.setattr(library.db, "fetch_all", reading)
    found = await library.store.nearest_files(
        unit(1.0), revision=REVISION, limit=400, asker=library.admin
    )

    assert len(found) == 1 + VISIBLE + HIDDEN_NEARER
    # The copy kept in memory is read in the background after the first ask.
    reading_the_copy = (kept._COUNTED, kept_files.KeptFiles.batch)
    assert [one for one in asked if one not in reading_the_copy] == [store_module._NEAREST_FILES]


async def test_the_copy_in_memory_ranks_among_the_askers_files_as_the_table_does(
    library: Library,
) -> None:
    askers = [library.guest, library.keeper, replace(library.keeper, show_hidden=True)]
    by_table = [
        await library.store.nearest_files(unit(1.0), revision=REVISION, limit=10, asker=asker)
        for asker in askers
    ]
    kept = kept_files.kept_for(library.db)
    if kept._loading is not None:
        await kept._loading
    assert kept._held is not None

    by_copy = [
        await library.store.nearest_files(unit(1.0), revision=REVISION, limit=10, asker=asker)
        for asker in askers
    ]

    assert [[one for one, _ in found] for found in by_copy] == [
        [one for one, _ in found] for found in by_table
    ]


async def test_the_frames_copy_ranks_among_the_askers_files_as_the_table_does(
    library: Library,
) -> None:
    askers = [
        library.guest,
        library.admin,
        library.keeper,
        replace(library.keeper, show_hidden=True),
    ]
    by_table = [
        await library.store.nearest(unit(1.0), revision=REVISION, limit=limit, asker=asker)
        for asker in askers
        for limit in (10, 400)
    ]
    kept = kept_files.frames_kept_for(library.db)
    if kept._loading is not None:
        await kept._loading
    assert kept._held is not None

    by_copy = [
        await library.store.nearest(unit(1.0), revision=REVISION, limit=limit, asker=asker)
        for asker in askers
        for limit in (10, 400)
    ]

    assert by_copy == by_table
    guest_sees = {library.subject, *library.visible}
    assert {one.asset_id for one in by_copy[1]} == guest_sees
    assert [one.asset_id for one in by_copy[0]] == [library.subject, *library.visible[:9]]


# --- the guard: a guest's look search asks visibility once, by key, at any size ------------------


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


async def _guest_search_at(
    size: int, tmp_path: Path, heard: list[StatementRun], *, far: bool = False
) -> list[StatementRun]:
    """A guest shown every other file of `size`, or with `far` the furthest eighth."""
    first = size - size // 8 if far else 0
    shown = [index >= first if far else index % 2 == 0 for index in range(size)]
    database = Database(tmp_path / f"guest{size}{far}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        guest = await create_user(database, Role.GUEST)
        files = [new_id() for _ in range(size)]
        async with database.write() as c:
            for root in ("mine", "theirs"):
                await c.execute(
                    "INSERT INTO library_roots (id, name, abs_path, created_at)"
                    " VALUES (?, ?, ?, 0)",
                    (root, root, f"/library/{root}"),
                )
            await c.execute(
                "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
                " created_at) VALUES ('g', 'root', 'mine', ?, 'share', 0)",
                (guest.id,),
            )
            for index, asset_id in enumerate(files):
                await c.execute(
                    "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                    " VALUES (?, ?, 1, 'image', 0)",
                    (asset_id, f"digest-{asset_id}"),
                )
                await c.execute(
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                    " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
                    (new_id(), asset_id, "mine" if shown[index] else "theirs", asset_id, asset_id),
                )
        store = VectorStore(database)
        for index, asset_id in enumerate(files):
            await store.put(asset_id, [(0, unit(1.0, 0.001 * (index + 1)))], revision=REVISION)
        await store.nearest(unit(1.0), revision=REVISION, limit=1)
        kept = kept_files.frames_kept_for(database)
        if kept._loading is not None:
            await kept._loading
        heard.clear()
        found = await store.nearest(unit(1.0), revision=REVISION, limit=2, asker=guest)
        assert [one.asset_id for one in found] == [
            f for f, s in zip(files, shown, strict=True) if s
        ][:2]
        return list(heard)
    finally:
        await database.close()


async def test_a_guests_look_search_asks_visibility_once_and_not_by_what_they_see(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    small = await _guest_search_at(60, tmp_path, hearing)
    large = await _guest_search_at(600, tmp_path, hearing)

    def seen(runs: list[StatementRun]) -> list[StatementRun]:
        return [run for run in runs if run.name.startswith("select:json_each")]

    assert len(seen(small)) == len(seen(large)) == 1
    # Sized from the guest's share, the one ask over every row fills the page: their files are
    # never read as a whole.
    assert [run for run in large if "viewer_assets" in run.sql] == seen(large)
    assert [run.name for run in small] == [run.name for run in large]
    # One seek per ranked file: a walk of the guest's files would grow tenfold here.
    assert sum(run.steps for run in seen(large)) <= 1.5 * sum(run.steps for run in seen(small))


async def test_a_guest_whose_files_sit_far_down_is_ranked_among_them_in_two_asks(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    small = await _guest_search_at(240, tmp_path, hearing, far=True)
    large = await _guest_search_at(960, tmp_path, hearing, far=True)

    def asked(runs: list[StatementRun]) -> list[str]:
        return [run.sql for run in runs if "viewer_assets" in run.sql]

    assert len(asked(small)) == len(asked(large)) == 2
    assert [run.name for run in small] == [run.name for run in large]
