# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person of many files given another nationality is a recorded move: its write reads no member
and moves nobody's rows, its counts follow in pages and end exact. A task about to write what a
waiting move would be read whole for can run the pages first. A library at version 37 takes the
new triggers without a rebuild."""

from __future__ import annotations

import pytest

from sift.kernel.access import visibility, visibility_moving, visibility_refill, visibility_settled
from sift.kernel.db import Database
from sift.kernel.tests.test_visibility_moved_recorded import (
    _MOVE_USERNAME,
    Library,
    _differences,
    _number,
    _paged,
    _recorded,
    _shown,
    _small,
    _username,
    _waiting,
    library,
)
from sift.testing.fixtures import World

__all__ = ["library"]

_COUNTRY = "UPDATE people SET country = ? WHERE id = ?"


async def _person(database: Database, person: str) -> set[str]:
    """The files of a person of many, who has a nationality."""
    await database.execute(_COUNTRY, ("SE", person))
    while await visibility_refill.next_page(database):
        pass
    rows = await database.fetch_all(
        "SELECT asset_id FROM asset_people WHERE person_id = ?", (person,)
    )
    files = {str(row[0]) for row in rows}
    users = await _number(database, "SELECT COUNT(*) FROM users")
    assert len(files) * users >= visibility_settled.OWED_FROM
    assert await _differences(database) == []
    return files


async def _nationalities(database: Database, user: str) -> dict[str, int]:
    rows = await database.fetch_all(
        "SELECT object_id, permitted FROM viewer_entity_counts"
        " WHERE user_id = ? AND kind = 'nationality'",
        (user,),
    )
    return {str(row[0]): int(row[1]) for row in rows}


async def test_a_person_given_another_nationality_waits_and_ends_exact(library: Library) -> None:
    lib, database = library
    files = await _person(database, lib.person)
    shown = await _shown(database)
    before = await _nationalities(database, lib.admin)
    assert before.get("SE", 0) >= len(files)
    await database.execute(_COUNTRY, ("NO", lib.person))
    await _recorded(database, files)
    # Counted under the old nationality until its page.
    assert await _nationalities(database, lib.admin) == before
    assert await _paged(database, shown) > 1
    after = await _nationalities(database, lib.admin)
    assert after.get("NO", 0) - before.get("NO", 0) == len(files)
    # And none at all, which counts the files under no nationality.
    await database.execute(_COUNTRY, (None, lib.person))
    await _recorded(database, files)
    assert await _paged(database, shown) > 1
    assert (await _nationalities(database, lib.admin)).get("NO", 0) == before.get("NO", 0)


async def test_a_nationality_put_back_between_pages_leaves_waiting_what_was_counted(
    library: Library,
) -> None:
    lib, database = library
    files = await _person(database, lib.person)
    shown = await _shown(database)
    await database.execute(_COUNTRY, ("NO", lib.person))
    assert await visibility_refill.next_page(database, _small())
    counted = files - await _waiting(database)
    assert len(counted) == 60
    await database.execute(_COUNTRY, ("SE", lib.person))
    await _recorded(database, counted)
    assert await _paged(database, shown) == 1


async def test_the_pages_run_until_no_move_waits(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    _lib, database = library
    username, _here, there, files = await _username(database)
    monkeypatch.setattr(visibility_refill, "PACED", lambda: _small(150))
    # Nothing waits: no page is run.
    await visibility_refill.until_no_move_waits(database)
    await database.execute(_MOVE_USERNAME, (there, username))
    assert await _waiting(database) == files
    await visibility_refill.until_no_move_waits(database)
    assert await _waiting(database) == set()
    assert not await database.fetch_all(visibility_moving.ANY_WAITING)
    assert await _differences(database) == []


async def test_a_library_at_version_thirty_seven_takes_the_told_moves_without_a_rebuild(
    temp_db: Database, world: World
) -> None:
    """The version 38 step: the triggers rewritten and the new step's view made, nothing rebuilt."""
    step = "visibility_step_" + visibility_moving.MOVED[visibility_moving.PERSON]
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        # nosemgrep: sift-no-string-built-sql (a constant view name)
        await connection.execute("DROP VIEW " + step)
        await connection.execute("DELETE FROM viewer_stats")
        await visibility.initialize(connection, 37)
        present = {
            str(row[0]): str(row[1])
            for row in await connection.execute_fetchall(
                "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"
            )
        }
        # Not rebuilt: the totals taken away above are still gone.
        assert not await connection.execute_fetchall("SELECT 1 FROM viewer_stats")
    built = {name: ddl for name, _table, ddl in visibility.triggers()}
    assert set(present) == set(built)
    assert step in present["vis_people_country_before"]
    assert "visibility_filing" in present["vis_recompute_moved_site"]
    columns = await temp_db.fetch_all("SELECT name FROM pragma_table_info(?)", (step,))
    assert [str(row[0]) for row in columns] == ["id", "was", "now", "kept"]
