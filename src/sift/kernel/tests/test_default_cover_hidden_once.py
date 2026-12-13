# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hiding something makes the default covers it moves again once per write, not once per file.

A file going into or out of somebody's Hidden is recorded by the triggers on the stored verdict,
and the picks it can move are made again once, before the write commits
(`default_covers.pick_again_once`). Made again per file, hiding a person of thousands of files
walked her files once for each of them; asking whether a file is hidden walked every hidden file
in the library. Both are held here: the steps a hide takes grow with the files hidden, never
their square, and after any write nothing is left for the rule to pick again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, default_covers
from sift.kernel.db import Database, StatementRun, statement_budget
from sift.kernel.ids import new_id
from sift.testing import library
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.usefixtures("clean_registry")


async def _person_of(database: Database, files: int) -> tuple[str, list[str]]:
    """A person filed on `files` pictures, each with a copy there to read, in filing order."""
    root, folder, person = new_id(), new_id(), new_id()
    assets = [new_id() for _ in range(files)]
    async with database.write() as connection:
        await connection.execute(library._INSERT_ROOT, (root, "Pictures", "/pictures"))
        await connection.execute(library._INSERT_FOLDER, (folder, root, "Pictures"))
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Ysolde Farrow', 0)", (person,)
        )
        for at, asset in enumerate(assets):
            name = f"{at:05d}.jpg"
            await connection.execute(library._INSERT_ASSET, (asset, f"d-{asset}", 1, name, name))
            await connection.execute(
                library._INSERT_ASSET_LOCATION, (new_id(), asset, root, folder, name, name)
            )
        await connection.execute("UPDATE assets SET media_type = 'image'")
        for at, asset in enumerate(assets):
            await connection.execute(
                "INSERT INTO asset_people (asset_id, person_id, decided_at) VALUES (?, ?, ?)",
                (asset, person, at),
            )
    return person, assets


async def _cover(database: Database, person: str) -> str | None:
    row = await database.fetch_one("SELECT cover_asset_id FROM people WHERE id = ?", (person,))
    assert row is not None
    return None if row["cover_asset_id"] is None else str(row["cover_asset_id"])


async def _nothing_left_to_pick(database: Database) -> None:
    """Kept equals fresh: the rule run over everything moves nothing, and nothing is recorded."""
    async with database.write() as connection:
        for kind in default_covers._KINDS:
            again = default_covers._pick_again(kind, "1 = 1", tail=" RETURNING id")
            assert list(await connection.execute_fetchall(again)) == [], kind.word
        assert list(await connection.execute_fetchall("SELECT * FROM default_cover_owed")) == []


async def _hide_file(database: Database, asset: str, user: str, hidden: bool) -> None:
    await database.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, ?, 1, 1) ON CONFLICT(asset_id, user_id) DO UPDATE SET"
        " hidden = excluded.hidden",
        (asset, user, int(hidden)),
    )


async def test_a_cover_moved_by_hiding_is_picked_once_and_nothing_is_left_owed(
    temp_db: Database,
) -> None:
    """Hide the cover, unhide it, hide every file, take a user away: the cover follows each time,
    as the rule run fresh puts it, and nothing stays recorded past its write."""
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    other = await create_user(temp_db, Role.ADMIN)
    person, assets = await _person_of(temp_db, 4)
    assert await _cover(temp_db, person) == assets[0]

    await _hide_file(temp_db, assets[0], admin.id, True)
    assert await _cover(temp_db, person) == assets[1]
    await _nothing_left_to_pick(temp_db)

    await _hide_file(temp_db, assets[0], admin.id, False)
    assert await _cover(temp_db, person) == assets[1], "a cover nobody hides stays"
    await _hide_file(temp_db, assets[1], other.id, True)
    assert await _cover(temp_db, person) == assets[0]
    await _nothing_left_to_pick(temp_db)

    async with temp_db.write() as connection:
        await connection.execute(*library.hidden_row("person", person, admin.id))
    assert await _cover(temp_db, person) == assets[0], "every file hidden: the first"
    await _nothing_left_to_pick(temp_db)

    await temp_db.execute("DELETE FROM users WHERE id = ?", (admin.id,))
    await _nothing_left_to_pick(temp_db)


async def test_a_write_that_fails_leaves_nothing_recorded(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    admin = await create_user(temp_db, Role.ADMIN)
    person, assets = await _person_of(temp_db, 2)

    with pytest.raises(RuntimeError):
        async with temp_db.write() as connection:
            await connection.execute(*library.hidden_row("person", person, admin.id))
            raise RuntimeError("the press failed")

    assert await _cover(temp_db, person) == assets[0]
    await _nothing_left_to_pick(temp_db)


async def _steps_to_hide(tmp_path: Path, files: int) -> int:
    """The steps one press hiding a person of `files` pictures takes, its commit hooks with it."""
    heard: list[StatementRun] = []
    database = Database(tmp_path / f"hide-{files}.sqlite3", readers=1)
    statement_budget().heard = heard
    try:
        await database.connect()
        await database.initialize_schema()
        admin = await create_user(database, Role.ADMIN)
        await create_user(database, Role.GUEST)
        person, assets = await _person_of(database, files)
        # Her cover is a file somebody else keeps in Hidden, so every file hidden moves a pick.
        await _hide_file(database, assets[0], (await create_user(database, Role.ADMIN)).id, True)
        before = len(heard)
        async with database.write() as connection:
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(*library.hidden_row("person", person, admin.id))
        steps = sum(run.steps for run in heard[before:])
        await _nothing_left_to_pick(database)
        return steps
    finally:
        statement_budget().heard = None
        await database.close()


async def test_the_steps_a_hide_takes_grow_with_the_files_hidden_not_their_square(
    tmp_path: Path,
) -> None:
    few = await _steps_to_hide(tmp_path, 150)
    twice = await _steps_to_hide(tmp_path, 300)

    assert few > 0
    # Twice the files, about twice the steps; per file, it would be four times.
    assert twice / few < 2.6, (few, twice)


def test_whether_a_file_is_hidden_is_asked_per_user() -> None:
    """Users drive the probe: the concealed rows are sought per user, never walked whole."""
    probe = default_covers._IN_HIDDEN
    assert "users u CROSS JOIN viewer_assets v" in probe
