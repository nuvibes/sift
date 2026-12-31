# SPDX-License-Identifier: AGPL-3.0-or-later
"""The near-duplicate groups kept per set of dials: the version 35 step, the pruning rule, and a
kept grouping equal to a fresh one after every kind of write that moves the pairs."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Literal

import pytest

import sift.slices.dedup.schema as dedup_schema
from sift.kernel import db_judged
from sift.kernel.access import Role, Viewer
from sift.kernel.content import schema as content_schema
from sift.kernel.content.duplicate_groups import (
    KEPT_SETS,
    Changed,
    KeptGroup,
    KeptGroupings,
    pruned,
)
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Connection, Database, StatementRun, statement_budget
from sift.slices.dedup import changes as changes_module
from sift.slices.dedup.changes import PairChanges
from sift.slices.dedup.grouping import Group
from sift.slices.dedup.matcher import DEFAULT_ACCURACY, DEFAULT_MAX_DURATION_GAP_MS, Pair
from sift.slices.dedup.service import DEFAULT_RULE, DedupService, Dials
from sift.slices.dedup.tests.one_group import settle_group
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.anyio

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


async def _tables(connection: Connection) -> set[str]:
    return {str(row[0]) for row in await connection.execute_fetchall(_TABLES)}


async def _library(connection: Connection) -> None:
    await content_schema.initialize_library(connection, on_disk=0)
    await content_schema.initialize_content(connection, on_disk=0)


async def test_a_new_library_has_the_table(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        assert "duplicate_groups_kept" in await _tables(connection)


async def test_a_library_at_version_34_gets_it(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP TABLE duplicate_groups_kept")
        await content_schema.initialize_content(connection, on_disk=34)
        assert "duplicate_groups_kept" in await _tables(connection)


async def test_a_library_at_version_35_is_left_alone(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await _library(connection)
        await connection.execute("DROP TABLE duplicate_groups_kept")
        await content_schema.initialize_content(connection, on_disk=35)
        assert "duplicate_groups_kept" not in await _tables(connection)


def _group(*pairs: str) -> KeptGroup:
    return KeptGroup(("a", "b"), "phash", 1, pairs, None, False)


def test_pairs_unchanged_keep_every_group() -> None:
    kept = [_group("p1"), _group("p2", "p3")]
    assert pruned(kept, {"p1", "p2", "p3"}) == kept


def test_a_group_whose_pairs_all_went_is_taken_out() -> None:
    kept = [_group("p1"), _group("p2", "p3")]
    assert pruned(kept, {"p1"}) == [_group("p1")]


def test_a_group_losing_some_of_its_pairs_groups_again() -> None:
    assert pruned([_group("p1"), _group("p2", "p3")], {"p1", "p2"}) is None


def test_a_pair_not_kept_groups_again() -> None:
    assert pruned([_group("p1")], {"p1", "p9"}) is None


def test_nothing_kept_and_nothing_shown_is_an_empty_grouping() -> None:
    assert pruned([], set()) == []


# --- the gate: kept equals fresh after every kind of write -----------------------------------

_DIALS = Dials(
    level=DEFAULT_ACCURACY, max_duration_gap_ms=DEFAULT_MAX_DURATION_GAP_MS, rule=DEFAULT_RULE
)
_KEY = "default"
_ADMIN = Viewer(id="admin", role=Role.ADMIN)


class _Deleter:
    """Takes a file out of the library, its pairs with it, as the real deleter's last step does."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def is_there(self, asset_id: str) -> bool:
        return True

    async def remove(
        self,
        asset_id: str,
        *,
        mode: Literal["sift", "disk"],
        actor: Viewer,
        location_id: str | None = None,
        waits: bool = True,
    ) -> None:
        await self._db.execute("DELETE FROM assets WHERE id = ?", (asset_id,))

    async def remove_held(self, asset_ids: Sequence[str], **_asked: object) -> list[str]:
        raise AssertionError(f"nothing was open: {asset_ids}")


async def _service(temp_db: Database) -> DedupService:
    return DedupService(temp_db, DuplicateReads(temp_db), _Deleter(temp_db))


async def _asset(temp_db: Database, asset_id: str, width: int) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, phash, width, height, size_bytes, added_at)"
        " VALUES (?, ?, 'image', '0123456789abcdef', ?, 100, 1000, 1)",
        (asset_id, f"digest-{asset_id}", width),
    )
    # In a library folder: a file with no place left is in no group.
    await temp_db.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at)"
        " VALUES ('root', 'Pictures', '/library/pictures', 1)"
    )
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, first_seen_at,"
        " last_seen_at) VALUES (?, ?, 'root', ?, ?, 1, 1)",
        (f"at-{asset_id}", asset_id, asset_id, asset_id),
    )


@pytest.fixture
async def dedup(temp_db: Database) -> DedupService:
    await temp_db.initialize_schema()
    for n in range(10):
        await _asset(temp_db, f"f{n}", 100 + n)
    service = await _service(temp_db)
    await service._file(
        [
            Pair("f0", "f1", "phash", 1),
            Pair("f1", "f2", "phash", 2),
            Pair("f3", "f4", "phash", 1),
            Pair("f5", "f6", "phash", 3),
            Pair("f6", "f7", "phash", 1),
        ]
    )
    return service


async def _fresh(service: DedupService) -> list[Group]:
    return await service._grouped(_DIALS)


def _changed(temp_db: Database) -> Changed:
    return partial(PairChanges(temp_db).changed, _DIALS)


async def _read(kept: KeptGroupings, service: DedupService) -> tuple[list[Group], bool]:
    """The groups as a reader of the kept grouping gets them, and whether they were kept."""
    changes = PairChanges(service._db)
    mark = await changes.mark()
    held = await kept.held(_KEY, Group, partial(changes.changed, _DIALS))
    if held is not None:
        return held, True
    groups = await _fresh(service)
    await kept.keep(_KEY, groups, mark)
    await changes.let_go(mark)
    return groups, False


async def _equal(kept: KeptGroupings, service: DedupService) -> bool:
    got, was_kept = await _read(kept, service)
    assert got == await _fresh(service)
    return was_kept


async def _group_of(service: DedupService, file: str) -> Group:
    return next(one for one in await _fresh(service) if file in one.ids)


async def test_kept_equals_fresh_after_every_kind_of_write(
    temp_db: Database, dedup: DedupService
) -> None:
    kept = KeptGroupings(temp_db)
    assert not await _equal(kept, dedup)
    assert await _equal(kept, dedup)
    # A decision that the files differ takes its group out without grouping again.
    dismissed = await _group_of(dedup, "f3")
    await dedup.dismiss_group(dismissed, actor=_ADMIN)
    assert await _equal(kept, dedup)
    # Its undo puts the same group back, as the grouping kept it.
    await dedup.restore_group(dismissed.pairs)
    assert await _equal(kept, dedup)
    # Keeping one file of a group deletes the rest, their pairs with them.
    await settle_group(dedup, await _group_of(dedup, "f5"), keep="f7", actor=_ADMIN)
    assert await _equal(kept, dedup)
    # A pair filed by a scan.
    await dedup._file([Pair("f8", "f9", "phash", 1)])
    assert not await _equal(kept, dedup)
    # A file removed from the end of a group of three leaves part of it.
    await temp_db.execute("DELETE FROM assets WHERE id = 'f2'")
    assert not await _equal(kept, dedup)
    # A file removed with its whole group.
    await temp_db.execute("DELETE FROM assets WHERE id = 'f9'")
    assert await _equal(kept, dedup)
    # A pair answered before anybody was asked, and one put back after it was answered: its
    # group comes back as it was kept.
    await dedup.mark_unrelated("f3", "f4")
    assert await _equal(kept, dedup)
    await dedup.dismiss_group(await _group_of(dedup, "f3"), actor=_ADMIN)
    (pair,) = (await _group_of(dedup, "f0")).pairs
    await temp_db.execute("UPDATE dedup_candidates SET status = 'confirmed' WHERE id = ?", (pair,))
    assert await _equal(kept, dedup)
    await dedup.unsettle(pair)
    assert await _equal(kept, dedup)
    # A pair joining a kept group to another file.
    await dedup._file([Pair("f0", "f4", "phash", 2)])
    assert not await _equal(kept, dedup)
    # A file in the vault: the groups are the library's, scoped where they are shown.
    someone = await create_user(temp_db, Role.ADMIN)
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES ('f0', ?, 1, 1, 1)",
        (someone.id,),
    )
    assert await _equal(kept, dedup)


async def test_a_grouping_kept_with_its_closest_pairs_is_made_again(
    temp_db: Database, dedup: DedupService
) -> None:
    """A library kept its groups under this key while each carried its closest pair, and an
    unchanged library would go on answering from them."""
    closest = [replace(one, distance=1) for one in await _fresh(dedup)]
    key = f"{_DIALS.level.value}:{_DIALS.max_duration_gap_ms}:{_DIALS.rule}"
    await KeptGroupings(temp_db).keep(key, closest, await PairChanges(temp_db).mark())

    groups = await (await _service(temp_db)).groups(_DIALS)

    assert {one.ids: one.distance for one in groups} == {
        ("f0", "f1", "f2"): 2,
        ("f3", "f4"): 1,
        ("f5", "f6", "f7"): 3,
    }


async def test_a_restart_keeps_the_grouping(temp_db: Database, dedup: DedupService) -> None:
    await _equal(KeptGroupings(temp_db), dedup)
    # A new process: a new service and a new store over the same library.
    assert await _equal(KeptGroupings(temp_db), await _service(temp_db))


async def test_only_the_newest_sets_of_dials_stay(temp_db: Database, dedup: DedupService) -> None:
    kept = KeptGroupings(temp_db)
    groups = await _fresh(dedup)
    mark = await PairChanges(temp_db).mark()
    for n in range(KEPT_SETS + 2):
        await kept.keep(f"dials-{n}", groups, mark)
    rows = await temp_db.fetch_all("SELECT dials FROM duplicate_groups_kept ORDER BY dials")
    assert len(rows) == KEPT_SETS
    assert await kept.held(f"dials-{KEPT_SETS + 1}", Group, _changed(temp_db)) is not None


async def test_dials_never_kept_are_grouped(temp_db: Database, dedup: DedupService) -> None:
    assert await KeptGroupings(temp_db).held("never", Group, _changed(temp_db)) is None


async def test_a_library_at_dedup_version_7_gains_the_change_list(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for name in dedup_schema.PAIR_TRIGGERS:
            await connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        await connection.execute("DROP TABLE dedup_pair_changes")
        await connection.execute("DROP TABLE dedup_pair_floor")
        await dedup_schema.initialize(connection, on_disk=7)
        assert {"dedup_pair_changes", "dedup_pair_floor"} <= await _tables(connection)
    assert await PairChanges(temp_db).mark() == 0


async def test_a_grouping_kept_with_no_mark_groups_again(
    temp_db: Database, dedup: DedupService
) -> None:
    await _equal(KeptGroupings(temp_db), dedup)
    # As a grouping was kept before the change list: the groups alone, and a list from the start.
    await temp_db.execute("UPDATE duplicate_groups_kept SET groups = groups ->> '$.groups'")
    await temp_db.execute("UPDATE dedup_pair_floor SET floor = 0")
    assert not await _equal(KeptGroupings(temp_db), dedup)


async def test_a_pair_changed_while_it_waits_groups_again(
    temp_db: Database, dedup: DedupService
) -> None:
    kept = KeptGroupings(temp_db)
    await _equal(kept, dedup)
    (pair,) = (await _group_of(dedup, "f3")).pairs
    await temp_db.execute("UPDATE dedup_candidates SET distance = 4 WHERE id = ?", (pair,))
    assert not await _equal(kept, dedup)
    # A pair the dials no longer show is placed by its row as it is now.
    await temp_db.execute("UPDATE dedup_candidates SET distance = 99 WHERE id = ?", (pair,))
    assert not await _equal(kept, dedup)


async def test_more_changes_than_the_limit_group_again(
    temp_db: Database, dedup: DedupService, monkeypatch: pytest.MonkeyPatch
) -> None:
    changes = PairChanges(temp_db)
    mark = await changes.mark()
    await temp_db.execute("UPDATE dedup_candidates SET status = 'dismissed'")
    assert await changes.changed(_DIALS, mark)
    monkeypatch.setattr(changes_module, "CHANGES_LIMIT", 1)
    assert await changes.changed(_DIALS, mark) is None


async def test_a_grouping_kept_before_the_list_was_let_go_of_groups_again(
    temp_db: Database, dedup: DedupService
) -> None:
    kept = KeptGroupings(temp_db)
    changes = PairChanges(temp_db)
    early = await changes.mark()
    await kept.keep("other", await _fresh(dedup), early)
    await dedup.dismiss_group(await _group_of(dedup, "f3"), actor=_ADMIN)
    assert await kept.held("other", Group, _changed(temp_db)) is not None
    await changes.let_go(await changes.mark())
    assert await kept.held("other", Group, _changed(temp_db)) is None


async def test_a_gone_trigger_is_made_again_and_every_grouping_groups_again(
    temp_db: Database, dedup: DedupService
) -> None:
    kept = KeptGroupings(temp_db)
    await _equal(kept, dedup)
    await temp_db.execute("DROP TRIGGER dedup_pair_removed")
    async with temp_db.write() as connection:
        await dedup_schema.keep_the_pair_changes(connection)
    assert not await _equal(kept, dedup)
    await temp_db.execute("DELETE FROM assets WHERE id = 'f3'")
    assert await _equal(kept, dedup)


# --- the gate: a kept grouping is read at what changed, whatever the number of pairs ----------


@pytest.fixture
def hearing() -> Iterator[list[StatementRun]]:
    heard: list[StatementRun] = []
    statement_budget().heard = heard
    try:
        yield heard
    finally:
        statement_budget().heard = None


def _by_name(heard: list[StatementRun]) -> dict[str, int]:
    return {run.name: run.steps for run in heard}


async def _steps_at(
    size: int, tmp_path: Path, heard: list[StatementRun]
) -> tuple[dict[str, int], dict[str, int]]:
    """Steps of the groups read after a restart, and after a decision, over `size` groups."""
    database = Database(tmp_path / f"groups{size}.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        for n in range(size * 2):
            await _asset(database, f"g{n:05d}", 100 + n)
        await (await _service(database))._file(
            [Pair(f"g{2 * n:05d}", f"g{2 * n + 1:05d}", "phash", 1) for n in range(size)]
        )
        await (await _service(database)).groups(_DIALS)
        after_restart = await _service(database)
        heard.clear()
        groups = await after_restart.groups(_DIALS)
        restarted = _by_name(heard)
        await after_restart.dismiss_group(groups[0], actor=_ADMIN)
        heard.clear()
        assert len(await after_restart.groups(_DIALS)) == size - 1
        return restarted, _by_name(heard)
    finally:
        await database.close()


async def test_the_groups_read_costs_what_changed_not_every_pair(
    tmp_path: Path, hearing: list[StatementRun]
) -> None:
    """A statement's steps are counted every `STEP_EVERY`, so each may differ by one count."""
    small = await _steps_at(40, tmp_path, hearing)
    large = await _steps_at(160, tmp_path, hearing)
    for at_small, at_large in zip(small, large, strict=True):
        slack = db_judged.STEP_EVERY * len(at_large)
        assert sum(at_large.values()) <= sum(at_small.values()) + slack, (at_small, at_large)
