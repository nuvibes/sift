# SPDX-License-Identifier: AGPL-3.0-or-later
"""The viewers' own word indexes over time: a file removed leaves no row in any of them, and who
is lent a freed index never follows the clock."""

from __future__ import annotations

from typing import Any, cast

import structlog

from sift.kernel.access import Effect, ObjectType, Repository, Role, index_assets, viewer_words
from sift.kernel.db import Connection, Database
from sift.kernel.forgetting import forget_everywhere
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors, create_user

_HOLDING = tuple(
    f"SELECT COUNT(*) AS n FROM {viewer_words.table(slot)} WHERE asset_id = ?"  # noqa: S608
    for slot in range(1, viewer_words.SLOTS + 1)
)
_WAITING = (
    "SELECT id FROM users WHERE role <> 'admin'"
    " AND id NOT IN (SELECT user_id FROM viewer_word_slots) ORDER BY id"
)
_HOLDERS = "SELECT slot, user_id FROM viewer_word_slots ORDER BY slot"


async def _file(db: Database, root_id: str, name: str) -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
        " VALUES (?, ?, 'video', ?, ?)",
        (asset_id, f"digest-{asset_id}", name, _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root_id, name, name, _EPOCH, _EPOCH),
    )
    return asset_id


async def _held(db: Database, asset_id: str) -> list[int]:
    """How many rows each of the indexes holds for one file."""
    found = []
    for statement in _HOLDING:
        # One of sixteen texts written above, each over a table the module names.
        # nosemgrep: sift-no-string-built-sql
        row = await db.fetch_one(statement, (asset_id,))
        assert row is not None
        found.append(int(row["n"]))
    return found


async def test_a_file_removed_leaves_no_row_in_any_viewers_index(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    gone, stays = [await _file(temp_db, root_id, f"zqxw {n}.mp4") for n in "ab"]
    await index_assets(temp_db, rebuild=True)
    while await temp_db.fetch_one(_WAITING) is None:
        await create_user(temp_db, Role.GUEST)
    viewers = [str(row["user_id"]) for row in await temp_db.fetch_all(_HOLDERS)]
    assert len(viewers) == viewer_words.SLOTS
    for viewer in viewers:
        for asset_id in (gone, stays):
            await access.grant(ObjectType.ITEM, asset_id, viewer, Effect.SHARE)
    assert await _held(temp_db, gone) == [1] * viewer_words.SLOTS

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (gone,))

    assert await _held(temp_db, gone) == [0] * viewer_words.SLOTS
    await forget_everywhere(temp_db, (gone,))
    assert await _held(temp_db, gone) == [0] * viewer_words.SLOTS
    assert await _held(temp_db, stays) == [1] * viewer_words.SLOTS
    async with temp_db.write() as connection:
        assert await viewer_words.differences(connection) == []


async def _two_waiting(db: Database) -> list[str]:
    """Every index lent and two viewers waiting, the one made first given the later time: a clock
    that stepped back between the two."""
    while len(await db.fetch_all(_WAITING)) < 2:
        await create_user(db, Role.GUEST)
    first, second = (str(row["id"]) for row in await db.fetch_all(_WAITING))
    await db.execute("UPDATE users SET created_at = 2000000000 WHERE id = ?", (first,))
    await db.execute("UPDATE users SET created_at = 1000000000 WHERE id = ?", (second,))
    return [first, second]


async def test_a_freed_index_is_lent_by_id_whatever_the_clock_said(
    actors: Actors, temp_db: Database
) -> None:
    first, second = await _two_waiting(temp_db)
    holders = {str(row["user_id"]): int(row["slot"]) for row in await temp_db.fetch_all(_HOLDERS)}
    leaving = next(iter(holders))

    await temp_db.execute("DELETE FROM users WHERE id = ?", (leaving,))

    lent = {str(row["user_id"]): int(row["slot"]) for row in await temp_db.fetch_all(_HOLDERS)}
    assert lent[first] == holders[leaving]
    assert second not in lent


async def test_indexes_written_again_are_lent_by_id_whatever_the_clock_said(
    actors: Actors, temp_db: Database
) -> None:
    first, second = await _two_waiting(temp_db)
    before = [str(row["user_id"]) for row in await temp_db.fetch_all(_HOLDERS)]
    await temp_db.execute("UPDATE users SET created_at = 3000000000 WHERE id = ?", (min(before),))
    await temp_db.execute("DELETE FROM viewer_word_slots")

    async with temp_db.write() as connection:
        await viewer_words.rebuild(connection)

    lent = [str(row["user_id"]) for row in await temp_db.fetch_all(_HOLDERS)]
    assert lent == sorted([*before, first, second])[: viewer_words.SLOTS]


async def _shared(access: Repository, db: Database, viewer: str, count: int) -> list[str]:
    """That many files, their words not indexed yet, each shared with the viewer."""
    root_id = new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, "root", "/library", _EPOCH),
    )
    files = [await _file(db, root_id, f"zqxw {n}.mp4") for n in range(count)]
    for asset_id in files:
        await access.grant(ObjectType.ITEM, asset_id, viewer, Effect.SHARE)
    return files


async def _steps_a_row_taken(connection: Connection, viewer: str, rows: int) -> float:
    """Every row of a viewer taken, and undone; counted the second time, once it is prepared."""
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    for _ in range(2):
        steps = 0
        await connection.execute("SAVEPOINT taken")
        await connection.set_progress_handler(step, 1)
        try:
            await connection.execute("DELETE FROM viewer_assets WHERE user_id = ?", (viewer,))
        finally:
            await connection.set_progress_handler(cast(Any, None), 1)
        await connection.execute("ROLLBACK TO taken")
        await connection.execute("RELEASE taken")
    return steps / rows


async def test_a_row_taken_opens_its_own_viewers_index_alone(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """What the index adds to taking a row, against the same rows once the viewer holds none: a
    statement for each of the sixteen indexes adds over 350 steps a row."""
    guest = actors.guest.id
    files = await _shared(access, temp_db, guest, 40)
    async with temp_db.write() as connection:
        lent = await _steps_a_row_taken(connection, guest, len(files))
        await connection.execute("DELETE FROM viewer_word_slots")
        bare = await _steps_a_row_taken(connection, guest, len(files))
        await viewer_words.rebuild(connection)
    assert lent - bare < 200


async def test_an_index_kept_by_the_triggers_of_version_1_is_not_written_again(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    files = await _shared(access, temp_db, actors.guest.id, 2)
    await index_assets(temp_db, rebuild=True)
    async with temp_db.write() as connection:
        await connection.execute("DROP VIEW viewer_words_step_shown")
        await connection.execute("DROP VIEW viewer_words_step_unshown")
        await connection.execute("DROP TRIGGER viewer_words_unshown")
        await connection.execute(
            "CREATE TRIGGER viewer_words_unshown AFTER DELETE ON viewer_assets BEGIN"
            " DELETE FROM viewer_words_1 WHERE asset_id = OLD.asset_id; END"
        )
    with structlog.testing.capture_logs() as logged:
        async with temp_db.write() as connection:
            await viewer_words.initialize(connection, 1)
            await viewer_words.keep_true(connection)
    assert [line for line in logged if line["event"].startswith("viewer_words.")] == []
    await access.revoke(ObjectType.ITEM, files[0], actors.guest.id, Effect.SHARE)
    assert sum(await _held(temp_db, files[0])) == 0
    assert sum(await _held(temp_db, files[1])) == 1
    async with temp_db.write() as connection:
        assert await viewer_words.differences(connection) == []
