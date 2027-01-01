# SPDX-License-Identifier: AGPL-3.0-or-later
"""After every kind of hide and show, by an admin and by a guest, large or small, the default
covers kept are what the rule run fresh gives: nothing to pick again, nothing empty to fill, and
nothing left recorded. The files a hide moves are recorded without a key (`CREATE_OWED`), so a
file recorded twice in one write is read once."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel.access import (
    default_covers,
    visibility_deferred,
    visibility_refill,
)
from sift.kernel.db import Database
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary
from sift.testing.library import hidden_row

Library = tuple[FixtureLibrary, Database]


@pytest.fixture
async def library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, built_library: Built
) -> AsyncIterator[Library]:
    """A library past the size from which a press of many files defers, the pages driven here."""
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    lib = await built_library(7_000, 7, tmp_path / "library.sqlite3", one_root=0.75)
    database = Database(lib.path, readers=1)
    await database.connect()
    await database.initialize_schema()
    try:
        yield lib, database
    finally:
        await database.close()


async def _fresh(database: Database) -> list[str]:
    """What the rule run over everything would change, and anything left recorded."""
    found: list[str] = []
    async with database.write() as connection:
        for kind in default_covers._KINDS:
            again = default_covers._pick_again(kind, "1 = 1", tail=" RETURNING id")
            found += [f"{kind.word}/{row[0]}" for row in await connection.execute_fetchall(again)]
        filled = await default_covers.fill_every_empty(connection)
        found += [f"empty {word}: {n}" for word, n in filled.items() if n]
        owed = await connection.execute_fetchall("SELECT asset_id FROM default_cover_owed")
        found += [f"owed {row[0]}" for row in owed]
    return found


_COVERS = (
    "SELECT 'person/' || id AS id, cover_asset_id FROM people UNION ALL"
    " SELECT 'photo_set/' || id, cover_asset_id FROM photo_sets UNION ALL"
    " SELECT 'collection/' || id, cover_asset_id FROM collections"
)


async def _covers(database: Database) -> dict[str, str | None]:
    rows = await database.fetch_all(_COVERS)
    return {str(row["id"]): row["cover_asset_id"] for row in rows}


async def _press(database: Database, kind: str, obj: str, user: str, hidden: bool) -> None:
    async with database.write() as connection:
        await connection.execute(visibility_deferred.MAY_DEFER)
        await connection.execute(*hidden_row(kind, obj, user, hidden=hidden))
        await connection.execute(visibility_deferred.NO_DEFER)
    while await visibility_refill.next_page(database):
        pass


async def test_every_hide_and_show_keeps_the_covers_the_rule_gives_fresh(library: Library) -> None:
    lib, database = library
    assert await _fresh(database) == []
    before = await _covers(database)
    moved = 0
    for user in (lib.admin, lib.guests[0]):
        for kind, obj in (
            ("person", lib.person),
            ("site", lib.site),
            ("tag", lib.tag),
            ("folder", lib.folder),
            ("root", lib.root),
        ):
            await _press(database, kind, obj, user, True)
            assert await _fresh(database) == [], f"{kind} hidden from {user}"
            moved += sum(1 for k, v in (await _covers(database)).items() if before[k] != v)
            await _press(database, kind, obj, user, False)
            assert await _fresh(database) == [], f"{kind} shown to {user}"
    assert moved > 0, "no hide moved a cover: the check proved nothing"


async def test_a_file_recorded_twice_in_one_write_is_picked_again_once(
    library: Library,
) -> None:
    lib, database = library
    async with database.write() as connection:
        await connection.execute(*hidden_row("person", lib.person, lib.admin))
        await connection.execute(*hidden_row("person", lib.person, lib.admin, hidden=False))
        await connection.execute(*hidden_row("person", lib.person, lib.admin))
    while await visibility_refill.next_page(database):
        pass
    assert await _fresh(database) == []


async def test_step_97_makes_the_record_again_without_a_key(library: Library) -> None:
    _lib, database = library
    async with database.write() as connection:
        await connection.execute("DROP TABLE default_cover_owed")
        await connection.execute(
            "CREATE TABLE default_cover_owed (asset_id TEXT PRIMARY KEY) WITHOUT ROWID"
        )
        await default_covers.owed_without_a_key(connection)
        made = await connection.execute_fetchall(
            "SELECT sql FROM sqlite_master WHERE name = 'default_cover_owed'"
        )
        await connection.execute("INSERT INTO default_cover_owed VALUES ('a'), ('a')")
        await connection.execute("DELETE FROM default_cover_owed")
    assert [row[0] for row in made] == [default_covers.CREATE_OWED.replace(" IF NOT EXISTS", "")]


_LARGEST_ROOT = (
    "SELECT root_id FROM asset_locations GROUP BY root_id"
    " ORDER BY COUNT(DISTINCT asset_id) DESC LIMIT 1"
)


async def test_a_large_hide_picks_the_same_covers_led_by_the_things(library: Library) -> None:
    lib, database = library
    before = await _covers(database)
    seen: list[list[tuple[str, str | None]]] = []
    steps: list[int] = []
    async with database.write() as connection:
        [largest] = await connection.execute_fetchall(_LARGEST_ROOT)
        await connection.execute(*hidden_row("root", str(largest[0]), lib.admin))
        [owed] = await connection.execute_fetchall("SELECT COUNT(*) FROM default_cover_owed")
        assert owed[0] >= default_covers.MANY_OWED
        for picks in (default_covers._picks_owed(), default_covers._picks_owed_by_many()):
            await connection.execute("SAVEPOINT led")
            counted = 0

            def count() -> int:
                nonlocal counted
                counted += 1
                return 0

            await connection.set_progress_handler(count, 100)
            for statement in picks:
                await connection.execute(statement)
            await connection.set_progress_handler(lambda: 0, 0)
            steps.append(counted)
            rows = await connection.execute_fetchall(_COVERS)
            seen.append(sorted((str(row[0]), row[1]) for row in rows))
            await connection.execute("ROLLBACK TO led")
            await connection.execute("RELEASE led")
    assert seen[0] == seen[1] != sorted(before.items())
    assert steps[1] < steps[0]
