# SPDX-License-Identifier: AGPL-3.0-or-later
"""A share or a role decided in pages after its press tells a guest of nothing added, however
many things its pages bring; once the last page is done, a new person is told again."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    visibility_deferred,
    visibility_refill,
)
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.messages import tell_what_arrived
from sift.slices.sharing import SharingService
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary

pytestmark = [pytest.mark.integration]

Library = tuple[FixtureLibrary, Database, SharingService, str, str]


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A root one guest sees none of, of more files than a share decides in its press; the pages
    run here, not behind the press."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    service = SharingService(database, Repository(database, ContentStore(database, settings)))
    guest = lib.guests[-1]
    row = await database.fetch_one(
        "SELECT l.root_id, COUNT(DISTINCT l.asset_id) AS n FROM asset_locations l"
        " WHERE NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = ?"
        " AND v.asset_id = l.asset_id) GROUP BY l.root_id ORDER BY n DESC LIMIT 1",
        (guest,),
    )
    assert row is not None and row["n"] >= visibility_deferred.DEFER_FROM
    try:
        yield lib, database, service, guest, str(row["root_id"])
    finally:
        if service._folding is not None:
            await service._folding
        await database.close()


async def _count(database: Database, sql: str, *values: str) -> int:
    row = await database.fetch_one(sql, values)
    assert row is not None
    return int(row[0])


async def _people(database: Database, guest: str) -> int:
    return await _count(
        database,
        "SELECT COUNT(*) FROM viewer_entity_counts"
        " WHERE user_id = ? AND kind = 'person' AND permitted > 0",
        guest,
    )


async def _every_page(database: Database, guest: str) -> None:
    """Every page a press left owed, with nothing recorded for the guest at any of them."""
    paced = visibility_refill.Paced()
    while await visibility_refill.next_page(database, paced):
        assert not await _count(
            database, "SELECT COUNT(*) FROM viewer_arrivals WHERE user_id = ?", guest
        )


async def _a_person_on_a_file_of(database: Database, guest: str, root: str) -> None:
    file = await database.fetch_one(
        "SELECT v.asset_id FROM viewer_assets v JOIN asset_locations l ON l.asset_id = v.asset_id"
        " WHERE v.user_id = ? AND l.root_id = ? LIMIT 1",
        (guest, root),
    )
    assert file is not None
    person = new_id()
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
            (person, "Juno Pellerin", "juno pellerin"),
        )
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
            (file["asset_id"], person),
        )


async def test_a_share_decided_in_pages_adds_nothing_and_a_person_after_it_is_told(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib, database, service, guest, root = library

    async def nothing() -> None:
        return None

    monkeypatch.setattr(service, "_fold_soon", nothing)
    before = await _people(database, guest)

    await service.share(
        Viewer(id=lib.admin, role=Role.ADMIN), ObjectType.ROOT, root, guest, Effect.SHARE
    )
    assert await _count(database, "SELECT COUNT(*) FROM visibility_filing") == 1
    await _every_page(database, guest)

    assert await _people(database, guest) > before, "the pages brought people the guest had not"
    assert await tell_what_arrived(database) == 0
    assert not await _count(database, "SELECT COUNT(*) FROM messages WHERE kind = 'added'")
    assert not await _count(database, "SELECT COUNT(*) FROM visibility_granting")

    await _a_person_on_a_file_of(database, guest, root)
    assert await tell_what_arrived(database) == 1


async def test_a_guest_made_again_in_a_large_library_is_told_of_nothing_refilled(
    library: Library,
) -> None:
    lib, database, _service, _guest, _root = library
    guest = lib.guests[0]
    assert await _people(database, guest)

    for role in ("admin", "guest"):
        await database.execute("UPDATE users SET role = ? WHERE id = ?", (role, guest))
        await _every_page(database, guest)

    assert await _people(database, guest)
    assert await tell_what_arrived(database) == 0
    assert not await _count(database, "SELECT COUNT(*) FROM visibility_granting")


async def test_nothing_is_taken_while_a_page_is_left(library: Library) -> None:
    lib, database, service, guest, root = library
    other = lib.guests[0]
    file = await database.fetch_one(
        "SELECT asset_id FROM viewer_assets WHERE user_id = ? LIMIT 1", (other,)
    )
    assert file is not None
    person = new_id()
    await database.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'Cassia Lynn', 'c', 0)",
        (person,),
    )
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (file["asset_id"], person)
    )
    await database.execute(visibility_deferred.MAY_DEFER)
    await service._access.grant(ObjectType.ROOT, root, guest, Effect.SHARE)

    seen_by = await _count(
        database,
        "SELECT COUNT(*) FROM viewer_assets v JOIN users u ON u.id = v.user_id AND u.role = 'guest'"
        " WHERE v.asset_id = ?",
        str(file["asset_id"]),
    )

    assert await tell_what_arrived(database) is None
    await _every_page(database, guest)
    assert await tell_what_arrived(database) == seen_by >= 1


async def test_a_share_stopped_between_its_pages_is_taken_up_and_the_guest_is_told_again(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sift closed with pages left: the guest stays named until the next start's pages are done,
    and no longer."""
    lib, database, service, guest, root = library

    async def nothing() -> None:
        return None

    monkeypatch.setattr(service, "_fold_soon", nothing)
    admin = Viewer(id=lib.admin, role=Role.ADMIN)
    await service.share(admin, ObjectType.ROOT, root, guest, Effect.SHARE)
    assert await visibility_refill.next_page(database, visibility_refill.Paced())
    assert await _count(database, "SELECT COUNT(*) FROM visibility_granting") == 1
    await database.close()

    again = Database(lib.path, readers=1)
    await again.connect()
    try:
        await again.initialize_schema()
        assert await _count(again, "SELECT COUNT(*) FROM visibility_granting") == 1
        await _every_page(again, guest)
        assert not await _count(again, "SELECT COUNT(*) FROM visibility_granting")
        assert await tell_what_arrived(again) == 0
        await _a_person_on_a_file_of(again, guest, root)
        assert await tell_what_arrived(again) == 1
    finally:
        await again.close()
    await database.connect()


async def test_a_guest_left_named_with_no_page_owed_is_let_go_by_the_next_write(
    library: Library,
) -> None:
    """However a name came to be left, it cannot outlive the first write that finds no page."""
    lib, database, _service, _guest, _root = library
    await database.execute("INSERT INTO visibility_granting (user_id) VALUES (?)", (lib.guests[0],))

    await database.execute("UPDATE users SET username = username WHERE id = ?", (lib.admin,))

    assert not await _count(database, "SELECT COUNT(*) FROM visibility_granting")
