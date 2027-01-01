# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access.viewer import Role
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.slices.semantic.records import Records
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

OLD = "siglip2-old"
NEW = "siglip2-new"


@pytest.fixture
async def records(temp_db: Database) -> Records:
    await temp_db.initialize_schema()
    return Records(temp_db)


async def seed(database: Database, *ids: str) -> None:
    await database.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at) "
        "VALUES ('root', 'Pictures', '/library/pictures', 1700000000)"
    )
    for asset_id in ids:
        await database.execute(
            "INSERT INTO assets (id, identity, media_type, size_bytes, added_at) "
            "VALUES (?, ?, 'image', 1, 1700000000)",
            (asset_id, f"digest-{asset_id}"),
        )
        await database.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename, "
            "first_seen_at, last_seen_at) VALUES (?, ?, 'root', NULL, ?, ?, 1700000000, 1700000000)",
            (f"loc-{asset_id}", asset_id, f"{asset_id}.jpg", f"{asset_id}.jpg"),
        )


async def test_a_file_nothing_has_described_is_not_settled(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a", "b")

    assert await records.settled_ids(NEW) == set()


async def test_a_described_file_is_settled(temp_db: Database, records: Records) -> None:
    await seed(temp_db, "a", "b")

    await records.mark("a", revision=NEW, frames=3, at_ms=1)

    assert await records.settled_ids(NEW) == {"a"}


async def test_which_of_these_files_the_model_has_not_described(
    temp_db: Database, records: Records, content_store: ContentStore
) -> None:
    await seed(temp_db, "a", "b", "c", "d")
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    await records.mark("a", revision=NEW, frames=3, at_ms=1000)
    await records.mark("b", revision=OLD, frames=3, at_ms=1000)
    await records.mark("d", revision=NEW, frames=3, at_ms=1000)
    await temp_db.execute("UPDATE assets SET probed_at = 5 WHERE id = 'd'")

    def among(ids: list[str], revision: str) -> Any:
        return content_store.true_among(records.lack(revision), ids)

    assert await among(["a", "b", "c", "d"], NEW) == {"b", "c", "d"}
    assert await among(["a"], NEW) == set()
    assert await among([], NEW) == set()

    for revision in (NEW, OLD):
        page = await among(["a", "b", "c", "d"], revision)
        counted = await content_store.count_lacking([records.lack(revision)])
        assert counted.each == (len(page),), revision


async def test_a_file_described_by_an_older_model_is_not_settled(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a")
    await records.mark("a", revision=OLD, frames=3, at_ms=1)

    assert await records.settled_ids(NEW) == set()
    assert await records.settled_ids(OLD) == {"a"}


async def test_how_many_files_another_model_described(temp_db: Database, records: Records) -> None:
    await seed(temp_db, "a", "b", "c")
    await records.mark("a", revision=NEW, frames=3, at_ms=1)
    await records.mark("b", revision=OLD, frames=3, at_ms=1)

    assert await records.described_by_others((NEW,)) == 1
    assert await records.described_by_others((OLD,)) == 1
    assert await records.described_by_others(("siglip2-newest",)) == 2
    assert await records.any_described_by_others((NEW,))
    assert await records.any_described_by_others(("siglip2-a",))
    assert not await records.any_described_by_others((NEW, OLD))
    assert await records.described_by_others((NEW, OLD)) == 0
    await records.mark("b", revision=NEW, frames=3, at_ms=1)
    assert await records.described_by_others((NEW,)) == 1
    assert await records.forget_revision(OLD) == 1
    assert not await records.any_described_by_others((NEW,))
    assert await records.described_count(NEW) == 2


async def test_asking_about_another_models_files_reads_the_kept_counts(
    temp_db: Database, records: Records
) -> None:
    from sift.slices.semantic import records as module

    for statement in (module._COUNT_DESCRIBED, module._COUNT_BY_OTHERS, module._ANY_BY_OTHERS):
        plan = await temp_db.fetch_all(
            "EXPLAIN QUERY PLAN " + statement,  # nosemgrep: sift-no-string-built-sql
            (NEW,) if statement == module._COUNT_DESCRIBED else (NEW, OLD),
        )
        assert not [row["detail"] for row in plan if "semantic_indexed" in str(row["detail"])]


async def test_describing_a_file_twice_replaces_its_record_under_that_set_only(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a")
    await records.mark("a", revision=OLD, frames=3, at_ms=1)
    await records.mark("a", revision=NEW, frames=7, at_ms=2)

    await records.mark("a", revision=NEW, frames=9, at_ms=3)

    new = await records.described("a", NEW)
    old = await records.described("a", OLD)
    assert new is not None and (new.revision, new.frames, new.at_ms) == (NEW, 9, 3)
    assert old is not None and (old.revision, old.frames) == (OLD, 3)
    assert (await records.described_count(NEW), await records.described_count(OLD)) == (1, 1)


async def test_a_switch_over_begins_switches_and_stops_only_on_its_row(
    temp_db: Database, records: Records
) -> None:
    from sift.slices.semantic import weights
    from sift.slices.semantic.records import LibrarySet

    await seed(temp_db, "a")
    assert await records.library_set() == LibrarySet(reading=weights.STANDARD)
    assert not await records.begin_beside(weights.STANDARD)

    await temp_db.execute("UPDATE semantic_set SET reading = 'compact'")
    await records.mark("a", revision=weights.revision_of("compact"), frames=1, at_ms=1)
    assert await records.library_set() == LibrarySet(reading="compact")
    assert await records.begin_beside(weights.STANDARD)
    assert not await records.begin_beside(weights.STANDARD)
    assert await records.library_set() == LibrarySet(reading="compact", beside=weights.STANDARD)
    assert (await records.library_set()).kept == (
        weights.revision_of("compact"),
        weights.revision_of(weights.STANDARD),
    )
    await records.mark("a", revision=weights.revision_of(weights.STANDARD), frames=1, at_ms=2)
    assert (await records.library_set()).reading == "compact"

    assert not await records.switch("compact")
    assert await records.switch(weights.STANDARD)
    assert await records.library_set() == LibrarySet(reading=weights.STANDARD)
    assert not await records.drop_beside(weights.STANDARD)


async def test_a_stopped_switch_over_reads_on_as_before(
    temp_db: Database, records: Records
) -> None:
    from sift.slices.semantic import weights
    from sift.slices.semantic.records import LibrarySet

    await temp_db.execute("UPDATE semantic_set SET reading = 'compact'")
    assert await records.begin_beside(weights.STANDARD)

    assert await records.drop_beside(weights.STANDARD)
    assert await records.library_set() == LibrarySet(reading="compact")
    assert (await records.library_set()).kept == (weights.revision_of("compact"),)


def test_the_full_set_and_the_standard_set_write_under_one_revision() -> None:
    from sift.slices.semantic import weights

    full = weights.working_set("full")
    standard = weights.working_set(weights.STANDARD)
    assert full[0].revision == standard[0].revision == full[1].revision == standard[1].revision
    assert weights.working_set("compact")[0].revision != standard[0].revision


async def test_a_file_nothing_knows_about_has_no_record(records: Records) -> None:
    assert await records.described("never-seen", NEW) is None


async def test_the_count_is_of_files_this_model_described(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a", "b")
    await records.mark("a", revision=NEW, frames=1, at_ms=1)
    await records.mark("b", revision=OLD, frames=1, at_ms=1)

    assert await records.described_count(NEW) == 1


async def test_forgetting_one_file_puts_it_back_on_the_list(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a")
    await records.mark("a", revision=NEW, frames=1, at_ms=1)

    await records.forget("a")

    assert await records.settled_ids(NEW) == set()


async def test_forgetting_everything_puts_the_whole_library_back(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a", "b")
    await records.mark("a", revision=NEW, frames=1, at_ms=1)
    await records.mark("b", revision=NEW, frames=1, at_ms=1)

    await records.forget_all()

    assert await records.settled_ids(NEW) == set()


async def test_removing_the_index_is_written_down_once_with_who_did_it(temp_db: Database) -> None:
    import sift.main  # noqa: F401
    from sift.kernel.access import Role
    from sift.kernel.ledger import Actor
    from sift.testing.fixtures import create_user

    await temp_db.initialize_schema()
    records = Records(temp_db)
    await seed(temp_db, "a")
    await records.mark("a", revision=NEW, frames=1, at_ms=1)
    admin = await create_user(temp_db, Role.ADMIN)

    await records.forget_all()
    await records.forget_all(Actor.user(admin.id))

    rows = await temp_db.fetch_all(
        "SELECT d.verb, s.kind, s.subject_id, s.name FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
    )
    assert [tuple(row) for row in rows] == [
        ("forgot", "setting", "semantic.enabled", "Smart Search")
    ]


async def test_nothing_described_by_this_model_is_nothing_to_compare_against(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a")
    await records.mark("a", revision=OLD, frames=3, at_ms=1)

    assert await records.describes_anything(OLD) is True
    assert await records.describes_anything(NEW) is False


async def test_an_empty_work_list_has_described_nothing(records: Records) -> None:
    assert await records.describes_anything(NEW) is False


async def test_a_locked_viewers_count_leaves_out_the_hidden_files_described(
    temp_db: Database, records: Records
) -> None:
    await seed(temp_db, "a", "b", "c")
    for one in ("a", "b", "c"):
        await records.mark(one, revision=NEW, frames=3, at_ms=1)
    await records.mark("c", revision=OLD, frames=3, at_ms=1)
    keeper = await create_user(temp_db, Role.ADMIN)
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            [(keeper.id, "a", 0), (keeper.id, "b", 1), (keeper.id, "c", 1)],
        )

    assert await records.described_count(NEW) == 3
    assert await records.described_hidden(keeper.id, NEW) == 2
    assert await records.described_hidden(keeper.id, OLD) == 1
    assert await records.described_hidden("nobody", NEW) == 0
