# SPDX-License-Identifier: AGPL-3.0-or-later
"""The verdict probes the grants on each thing a file belongs to: its cost per pair does not grow
with how many grants the user holds, and the plan under real statistics seeks the grants by
thing. A place is decided from the folders above it, whatever the statistics say of the grants and
the hides."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Sequence
from pathlib import Path

import pytest

from sift.kernel.access import visibility, visibility_verdict
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.sql_splice import splice
from sift.testing.built_library import Built
from sift.testing.fixture_library import FixtureLibrary, fixture_library

# The bits alone over every file for one user: the part of the verdict that reads the grants.
_BITS = splice(
    "SELECT SUM(COALESCE(({{BITS}}), 0)) FROM (SELECT ? AS user_id, a.id AS asset_id FROM assets a) p",
    BITS=visibility_verdict.LOGICAL_BITS,
)
_PLAN = splice("EXPLAIN QUERY PLAN {{BITS}}", BITS=_BITS)


def _steps(path: Path, user: str) -> int:
    connection = sqlite3.connect(path)
    steps = [0]

    def count() -> int:
        steps[0] += 1
        return 0

    connection.set_progress_handler(count, 1)
    try:
        connection.execute(_BITS, (user,)).fetchall()  # nosemgrep: sift-no-string-built-sql
    finally:
        connection.close()
    return steps[0]


def _grant_things(path: Path, user: str, how_many: int) -> None:
    """`how_many` tag shares for `user`, written past the triggers: only the grants are read, so
    tags no file carries cost what any grant costs."""
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
            " created_at) VALUES (?, 'tag', ?, ?, 'share', 0)",
            [(new_id(), new_id(), user) for _ in range(how_many)],
        )
        connection.execute("ANALYZE")
        connection.commit()
    finally:
        connection.close()


def _grants_unmeasured(path: Path) -> None:
    """The statistics as a library holds them when the grants table was too small to measure:
    no row for it, so the planner guesses that one user's grants are few."""
    connection = sqlite3.connect(path)
    try:
        connection.execute("DELETE FROM sqlite_stat1 WHERE tbl = 'acl_grants'")
        connection.commit()
    finally:
        connection.close()


async def _library(tmp_path: Path, built_library: Built) -> FixtureLibrary:
    return await built_library(2_000, 3, tmp_path / "library.sqlite3")


async def test_a_pair_costs_the_same_however_many_grants_its_user_holds(
    tmp_path: Path, built_library: Built
) -> None:
    lib = await _library(tmp_path, built_library)
    few, many = lib.guests[0], lib.guests[-1]
    assert few != many
    connection = sqlite3.connect(lib.path)
    try:
        connection.execute("DELETE FROM acl_grants WHERE subject_user_id IN (?, ?)", (few, many))
        connection.commit()
    finally:
        connection.close()
    _grant_things(lib.path, few, 2)
    _grant_things(lib.path, many, 40)
    # Led by the user's grants, every membership of a file was walked once per grant: 40 grants
    # cost about twenty times 2. Led by the memberships, the grants add one seek per thing.
    assert _steps(lib.path, many) < 1.3 * _steps(lib.path, few)
    _grants_unmeasured(lib.path)
    assert _steps(lib.path, many) < 1.3 * _steps(lib.path, few)


async def test_the_verdict_seeks_the_grants_by_thing_under_real_statistics(
    tmp_path: Path,
    built_library: Built,
) -> None:
    lib = await _library(tmp_path, built_library)
    guest = lib.guests[-1]
    _grant_things(lib.path, guest, 40)
    for measured in (True, False):
        if not measured:
            _grants_unmeasured(lib.path)
        connection = sqlite3.connect(lib.path)
        try:
            # nosemgrep: sift-no-string-built-sql
            plan = [str(row[3]) for row in connection.execute(_PLAN, (guest,))]
        finally:
            connection.close()
        probes = [line for line in plan if line.startswith("SEARCH g ")]
        assert probes, plan
        assert all("object_type=? AND object_id=?" in line for line in probes), probes
        # The probe comes after the memberships: a grant probe led by its user walks them again.
        assert plan.index(probes[0]) > max(
            i for i, line in enumerate(plan) if line.startswith("SCAN m")
        ), plan


_ROW_OF = {
    "shared": "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
    " created_at) VALUES (:id, 'folder', :folder, :user, 'share', 0)",
    "hidden": "INSERT INTO folder_user_state (folder_id, user_id, hidden, hidden_at, updated_at)"
    " VALUES (:folder, :user, 1, 0, 0)",
}


async def _hold_folders(database: Database, press: str, user: str, how_many: int) -> str:
    """`how_many` folders four deep given to `user` or hidden by them, the statistics taken when
    there were eight such rows, two a User. The folder one more is pressed on, beside them and
    with a file in it."""
    root, above = new_id(), [new_id() for _ in range(4)]
    folders = [new_id() for _ in range(how_many + 1)]
    async with database.write() as connection:
        await visibility._drop_triggers(connection)
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, kind, created_at)"
            " VALUES (?, 'many', '/many', 'local', 0)",
            (root,),
        )
        await connection.executemany(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, 'f')",
            [
                *(
                    (one, root, up, f"u{one}")
                    for up, one in zip([None, *above], above, strict=False)
                ),
                *((one, root, above[-1], f"d{one}") for one in folders),
            ],
        )
        await connection.execute(
            "UPDATE asset_locations SET root_id = ?, folder_id = ?"
            " WHERE id = (SELECT MIN(id) FROM asset_locations)",
            (root, folders[-1]),
        )
        await connection.execute("DELETE FROM acl_grants")
        await visibility.refresh_everything(connection)
        await visibility._drop_triggers(connection)
        users = [
            str(row[0]) for row in await connection.execute_fetchall("SELECT id FROM users LIMIT 4")
        ]
        rows = [{"id": new_id(), "folder": one, "user": user} for one in folders[:-1]]
        for n, row in enumerate(rows[:8]):
            row["user"] = users[n % 4]
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.executemany(_ROW_OF[press], rows[:8])
        await connection.execute("ANALYZE")
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.executemany(_ROW_OF[press], rows[8:])
        await visibility.refresh_everything(connection)
    return folders[-1]


async def _pressed(connection: Connection, press: str, user: str, folder: str) -> int:
    """The engine steps of giving `user` one folder, or of hiding it for them."""
    steps = [0]

    def count() -> int:
        steps[0] += 1
        return 0

    await connection.set_progress_handler(count, 1)
    try:
        # nosemgrep: sift-no-string-built-sql (module constants)
        await connection.execute(_ROW_OF[press], {"id": new_id(), "folder": folder, "user": user})
    finally:
        await connection.set_progress_handler(None, 0)  # type: ignore[arg-type]
    return steps[0]


@pytest.mark.parametrize("press", sorted(_ROW_OF))
async def test_a_folder_more_costs_the_same_however_many_are_held(
    tmp_path: Path, press: str
) -> None:
    taken = {}
    for held in (8, 800):
        (tmp_path / str(held)).mkdir()
        lib = await fixture_library(200, 3, tmp_path / str(held) / "library.sqlite3")
        user = lib.guests[-1]
        database = Database(lib.path, readers=1)
        await database.connect()
        try:
            await database.initialize_schema()
            folder = await _hold_folders(database, press, user, held)
        finally:
            await database.close()
        # Opened again, as a connection reads the statistics once.
        await database.connect()
        try:
            async with database.write() as connection:
                taken[held] = await _pressed(connection, press, user, folder)
            async with database.write() as connection:
                assert await visibility.differences(connection) == []
        finally:
            await database.close()
    assert taken[800] < 1.3 * taken[8], taken


_VERDICTS = visibility_verdict._VERDICT_ROWS.replace(
    visibility_verdict.PAIRS,
    "SELECT ? AS user_id, id AS asset_id FROM (SELECT id FROM assets LIMIT 50)",
)


def _decided(path: Path, user: str) -> int:
    connection = sqlite3.connect(path)
    steps = [0]

    def count() -> int:
        steps[0] += 1
        return 0

    connection.set_progress_handler(count, 1)
    try:
        connection.execute(_VERDICTS, (user,)).fetchall()  # nosemgrep: sift-no-string-built-sql
    finally:
        connection.close()
    return steps[0]


def _hide_sites(path: Path, users: Sequence[str], how_many: int, *, counted: bool) -> None:
    """`how_many` Sites no file is under hidden, shared round `users`, past the triggers."""
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            "INSERT INTO site_user_state (site_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 0)",
            [(new_id(), users[n % len(users)]) for n in range(how_many)],
        )
        if counted:
            connection.execute("ANALYZE")
        connection.commit()
    finally:
        connection.close()


async def test_a_file_is_decided_at_one_cost_however_many_sites_its_user_hides(
    tmp_path: Path,
    built_library: Built,
) -> None:
    lib = await _library(tmp_path, built_library)
    user = lib.guests[-1]
    _hide_sites(lib.path, lib.guests[-4:], 8, counted=True)
    few = _decided(lib.path, user)
    _hide_sites(lib.path, [user], 1_000, counted=False)
    assert _decided(lib.path, user) < 1.3 * few
