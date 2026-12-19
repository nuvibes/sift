# SPDX-License-Identifier: AGPL-3.0-or-later
"""The count of pairs waiting for an answer is kept by triggers, equal to a fresh count after every
kind of write, and read as one row however many pairs there are."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing
from typing import Any

import pytest

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.dedup import changes, schema
from sift.slices.dedup.changes import PairChanges
from sift.slices.dedup.service import _PENDING_HELD, DedupService
from sift.slices.dedup.tests.conftest import Library
from sift.slices.dedup.tests.test_dedup import _NEAR, _PHASH, dials, set_fingerprint

_FRESH = "SELECT COUNT(*) AS n FROM dedup_candidates WHERE status = 'pending'"


async def _kept(db: Database) -> int:
    (row,) = await db.fetch_all(_PENDING_HELD)
    return int(row["n"])


async def _fresh(db: Database) -> int:
    (row,) = await db.fetch_all(_FRESH)
    return int(row["n"])


async def _pairs(db: Database, n: int, status: str = "pending") -> list[str]:
    ids = [new_id() for _ in range(n)]
    async with db.write() as connection:
        await connection.executemany(
            "INSERT INTO dedup_candidates (id, method, distance, status, created_at)"
            " VALUES (?, 'phash', 1, ?, 1)",
            [(one, status) for one in ids],
        )
    return ids


async def test_the_kept_count_is_a_fresh_count_after_every_kind_of_write(
    temp_db: Database, service: DedupService, managed: Library, add_file: Any
) -> None:
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await set_fingerprint(temp_db, first.asset.id, _PHASH)
    await set_fingerprint(temp_db, second.asset.id, _NEAR)
    assert await _kept(temp_db) == await _fresh(temp_db) == 0

    await service.scan()
    await service.scan()
    assert await _kept(temp_db) == await _fresh(temp_db) == 1, "a pair found again counted twice"

    (group,) = await service.groups(dials())
    await service.dismiss_group(group, actor=await _admin(temp_db))
    assert await _kept(temp_db) == await _fresh(temp_db) == 0
    assert await service.restore_group(group.pairs)
    assert await _kept(temp_db) == await _fresh(temp_db) == 1
    assert await service.pending_counts(dials()) == (1, 1)

    plain = await _pairs(temp_db, 3)
    await _pairs(temp_db, 2, status="dismissed")
    assert await _kept(temp_db) == await _fresh(temp_db) == 4

    await temp_db.execute(
        "UPDATE dedup_candidates SET status = 'confirmed' WHERE id = ?", (plain[0],)
    )
    await temp_db.execute("UPDATE dedup_candidates SET distance = 2 WHERE id = ?", (plain[1],))
    await temp_db.execute("DELETE FROM dedup_candidates WHERE id = ?", (plain[2],))
    assert await _kept(temp_db) == await _fresh(temp_db) == 2
    # Pairs with no files cannot be grouped; only the scanned pair stays.
    await temp_db.execute("DELETE FROM dedup_candidates WHERE id = ?", (plain[1],))

    # A file leaving takes its pairs by cascade.
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (first.asset.id,))
    assert await _kept(temp_db) == await _fresh(temp_db) == 0
    assert await service.pending_counts(dials()) == (0, 0)


async def test_a_trigger_gone_is_put_back_at_boot_and_the_count_taken_again(
    temp_db: Database, service: DedupService
) -> None:
    await temp_db.execute("DROP TRIGGER dedup_pending_added")
    await _pairs(temp_db, 3)
    assert await _kept(temp_db) == 0

    async with temp_db.write() as connection:
        await schema.keep_the_pending_count(connection)
    assert await _kept(temp_db) == await _fresh(temp_db) == 3
    await _pairs(temp_db, 1)
    assert await _kept(temp_db) == 4

    async with temp_db.write() as connection:
        await schema.keep_the_pending_count(connection)
    assert await _kept(temp_db) == 4


async def test_a_library_at_dedup_6_counts_its_waiting_pairs_once(
    temp_db: Database, service: DedupService
) -> None:
    async with temp_db.write() as connection:
        for statement in (
            "DROP TRIGGER dedup_pending_added",
            "DROP TRIGGER dedup_pending_removed",
            "DROP TRIGGER dedup_pending_moved",
            "DROP TABLE dedup_pending",
        ):
            await connection.execute(statement)
    await _pairs(temp_db, 2)
    await _pairs(temp_db, 1, status="confirmed")

    async with temp_db.write() as connection:
        await schema.initialize(connection, on_disk=6)
    assert await _kept(temp_db) == 2
    await _pairs(temp_db, 1)
    assert await _kept(temp_db) == await _fresh(temp_db) == 3


def _steps(path: Any) -> int:
    counted = [0]

    def step() -> int:
        counted[0] += 1
        return 0

    with closing(sqlite3.connect(path)) as connection:
        connection.set_progress_handler(step, 1)
        connection.execute(_PENDING_HELD).fetchall()
    return counted[0]


@pytest.mark.parametrize("pairs", [50])
async def test_the_count_reads_the_same_with_four_times_the_pairs(
    temp_db: Database, service: DedupService, pairs: int
) -> None:
    await _pairs(temp_db, pairs)
    small = _steps(temp_db.path)
    await _pairs(temp_db, 3 * pairs)
    large = _steps(temp_db.path)
    assert await _kept(temp_db) == 4 * pairs
    assert large == small > 0


async def _admin(db: Database) -> Any:
    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    return await create_user(db, Role.ADMIN)


async def test_a_pair_trigger_gone_is_put_back_at_boot(
    temp_db: Database, service: DedupService
) -> None:
    """A change no trigger wrote is one a kept grouping would never replay, so every grouping kept
    groups again."""
    lists = PairChanges(temp_db)
    await temp_db.execute("DROP TRIGGER dedup_pair_added")
    before = await lists.mark()
    await _pairs(temp_db, 2)
    assert await lists.mark() == before, "nothing was written down"

    async with temp_db.write() as connection:
        await schema.keep_the_pair_changes(connection)
    await _pairs(temp_db, 1)

    assert await lists.mark() > before
    names = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name = 'dedup_pair_added'"
    )
    assert len(names) == 1


async def test_a_grouping_kept_from_before_the_list_reaches_or_past_its_limit_groups_again(
    temp_db: Database, service: DedupService, monkeypatch: pytest.MonkeyPatch
) -> None:
    lists = PairChanges(temp_db)
    old = await lists.mark()
    await _pairs(temp_db, 1)
    await lists.let_go(await lists.mark())
    assert await lists.changed(dials(), old) is None, "the list no longer reaches back to it"

    kept = await lists.mark()
    assert await lists.changed(dials(), kept) == {}
    monkeypatch.setattr(changes, "CHANGES_LIMIT", 1)
    await _pairs(temp_db, 2)
    assert await lists.changed(dials(), kept) is None, "more changes than are worth replaying"
