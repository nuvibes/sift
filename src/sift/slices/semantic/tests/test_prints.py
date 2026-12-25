# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file's Similar from the kept copy and from the mirror's indexes is the whole read's answer.

The whole read (every fingerprint, `similar._nearest`) is the reference: the copy in memory, the
block indexes it falls back to, and the copy caught up after every kind of write must name the
same files at the same shares, whichever hashes they hold and whatever shape those are in."""

from __future__ import annotations

import random
from typing import Any

import pytest

from sift.kernel.access import Role
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.semantic import kept_files, kept_prints, prints, schema
from sift.slices.semantic.kept import Allowance
from sift.slices.semantic.similar import SimilarFinder, _nearest
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

_ADD = (
    "INSERT INTO assets (id, identity, identity_version, media_type, added_at, phash, videohash,"
    " video_phash) VALUES (?, ?, 1, ?, 0, ?, ?, ?)"
)


def _flipped(value: int, bits: int, pick: random.Random, width: int = 64) -> int:
    for bit in pick.sample(range(width), bits):
        value ^= 1 << bit
    return value


def _library(pick: random.Random) -> list[tuple[str, str, str | None, str | None, str | None]]:
    """Clusters of near pictures and videos, and every odd shape a stored hash can take."""
    files: list[tuple[str, str, str | None, str | None, str | None]] = []
    for _ in range(6):
        base = pick.getrandbits(64)
        for _ in range(25):
            files.append(
                (new_id(), "image", f"{_flipped(base, pick.randint(0, 14), pick):016x}", None, None)
            )
    for _ in range(3):
        base = pick.getrandbits(64 * 3)
        for _ in range(12):
            near = f"{_flipped(base, pick.randint(0, 40), pick, 192):048x}"
            files.append((new_id(), "video", f"{pick.getrandbits(64):016x}", near, "ab"))
    odd = [
        "7FFFFFFFFFFFFFF0",  # upper case: read as the same number
        "7ffffffffffffff1",
        "7fffffffffffffzz",  # not hex: never comparable
        "0x7ffffffffffff1",  # read as a number that fits
        "-x7fffffffffffff",  # read as no number
        "-7fffffffffffff1",  # read as one that does not fit
        "abc",  # another length
        "abd",
        "",
    ]
    files += [(new_id(), "image", value, None, None) for value in odd]
    files.append((new_id(), "video", None, "00" * 24, "cd"))  # a video_phash alone joins
    files.append((new_id(), "video", None, "00" * 24, None))  # nothing at all does not
    files.append((new_id(), "gif", "0" * 16, "0" * 48, None))
    return files


async def _add(
    database: Database, files: list[tuple[str, str, str | None, str | None, str | None]]
) -> None:
    async with database.write() as connection:
        await connection.executemany(
            _ADD,
            [(one, f"digest-{one}", kind, phash, vh, vp) for one, kind, phash, vh, vp in files],
        )


async def _reference(database: Database) -> tuple[list[Any], dict[str, dict[str, float]]]:
    every = await DuplicateReads(database).fingerprints()
    return every, {row.asset_id: dict(_nearest(every, row.asset_id, 10_000, None)) for row in every}


async def _held(database: Database, budget: int | None = None) -> kept_prints.KeptPrints:
    kept = kept_prints.KeptPrints(Allowance())
    if budget is not None:
        kept.allowance.budget = budget
    assert await kept.near(database, "nobody") is None
    await kept.read_through()
    return kept


@pytest.fixture
async def database(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    return temp_db


async def _same_everywhere(database: Database, kept: kept_prints.KeptPrints) -> None:
    every, reference = await _reference(database)
    table = prints.PrintsTable(database)
    assert await table.filled()
    asked = [row.asset_id for row in every] + ["nobody"]
    for one in asked:
        expected = reference.get(one, {})
        from_copy = await kept.near(database, one)
        from_table = await table.near(one)
        assert from_copy == expected, one
        assert from_table is None or from_table == expected, one
        assert prints.nearest_first(expected) == list(_nearest(every, one, 10_000, None))


async def test_the_copy_and_the_indexes_answer_as_the_whole_read(database: Database) -> None:
    await _add(database, _library(random.Random(3)))

    kept = await _held(database)

    assert kept._held is not None
    await _same_everywhere(database, kept)


async def test_the_copy_follows_every_kind_of_write(database: Database) -> None:
    pick = random.Random(5)
    files = _library(pick)
    await _add(database, files)
    kept = await _held(database)
    ids = [one for one, *_ in files]
    async with database.write() as connection:
        for first, second in zip(ids[:20], ids[20:40], strict=True):
            await connection.execute(
                "UPDATE assets SET phash = (SELECT phash FROM assets WHERE id = ?) WHERE id = ?",
                (second, first),
            )
        await connection.execute(
            "UPDATE assets SET phash = NULL, video_phash = NULL WHERE id = ?", (ids[50],)
        )
        await connection.execute("UPDATE assets SET videohash = '1' || substr(videohash, 2)")
        await connection.execute("UPDATE assets SET phash = 'zz' WHERE id = ?", (ids[60],))
        await connection.execute("DELETE FROM assets WHERE id IN (?, ?)", (ids[70], ids[71]))
        # Unrelated columns move no mark.
        await connection.execute("UPDATE assets SET added_at = 5")
    await _add(database, [(new_id(), "image", files[0][2], None, None)])
    async with database.write() as connection:
        await connection.execute("UPDATE assets SET phash = ? WHERE id = ?", (files[1][2], ids[50]))

    await _same_everywhere(database, kept)


async def test_a_copy_too_large_for_its_share_is_refused_and_the_indexes_answer(
    database: Database,
) -> None:
    await _add(database, _library(random.Random(9)))

    kept = await _held(database, budget=100)

    assert kept._held is None and kept._refused
    assert await kept.near(database, "nobody") is None
    every, reference = await _reference(database)
    finder = SimilarFinder(DuplicateReads(database), database)
    for row in every:
        found = await finder.perceptual(row.asset_id)
        assert found.neighbours == tuple(prints.nearest_first(reference[row.asset_id])[:200])


async def test_writes_past_the_limit_drop_the_copy(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _library(random.Random(1))
    await _add(database, files)
    kept = await _held(database)
    monkeypatch.setattr(prints, "CHANGES_LIMIT", 2)
    async with database.write() as connection:
        await connection.execute("UPDATE assets SET phash = 'abcd' WHERE media_type = 'image'")

    assert await kept.near(database, files[0][0]) is None
    await kept.read_through()
    await _same_everywhere(database, kept)


async def test_a_fill_mirrors_what_the_triggers_never_saw(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _add(database, _library(random.Random(2)))
    rows = "SELECT asset_id, phash, videohash FROM similar_prints ORDER BY asset_id"
    written = [tuple(row) for row in await database.fetch_all(rows)]
    async with database.write() as connection:
        await connection.execute("DELETE FROM similar_prints")
        for statement in schema.OWE_EVERY_PRINT:
            await connection.execute(statement)
    table = prints.PrintsTable(database)
    assert await table.near(written[0][0]) is None
    monkeypatch.setattr(prints, "FILL_BATCH", 7)

    await table.fill()

    assert [tuple(row) for row in await database.fetch_all(rows)] == written
    assert await table.filled()


async def test_a_gone_trigger_is_made_again_and_the_mirror_owed_whole(database: Database) -> None:
    await _add(database, _library(random.Random(4)))
    async with database.write() as connection:
        await connection.execute("DROP TRIGGER similar_print_moved")
    kept = await _held(database)
    assert kept._refused

    async with database.write() as connection:
        await schema.keep_the_print_triggers(connection)
        await schema.keep_the_print_triggers(connection)

    table = prints.PrintsTable(database)
    assert await table.triggers_present()
    assert not await table.filled()
    await table.fill()
    await _same_everywhere(database, await _held(database))


async def test_the_newest_mark_outlives_the_forgetting(database: Database) -> None:
    files = _library(random.Random(6))
    await _add(database, files)
    async with database.write() as connection:
        await connection.execute(
            "DELETE FROM assets WHERE id IN (?, ?)", (files[0][0], files[1][0])
        )
    top = await database.fetch_one(prints.TOP)
    assert top is not None

    await database.execute(prints.FORGET_SEEN, (int(top["top"]),))

    gone = "SELECT asset_id FROM similar_prints WHERE phash IS NULL AND videohash IS NULL"
    assert [row["asset_id"] for row in await database.fetch_all(gone)] == [files[1][0]]
    after = await database.fetch_one(prints.TOP)
    assert after is not None and after["top"] == top["top"]


async def test_a_file_the_viewer_may_not_see_has_no_lookalikes_for_them(database: Database) -> None:
    files = _library(random.Random(8))
    await _add(database, files)
    guest = await create_user(database, Role.GUEST)
    mine = files[0][0]
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(guest.id, one) for one, *_ in files[1:]],
        )
    finder = SimilarFinder(DuplicateReads(database), database)
    kept = kept_files.prints_kept_for(database)
    await kept.near(database, mine)
    await kept.read_through()

    assert (await finder.perceptual(files[1][0], asker=guest)).neighbours
    assert (await finder.perceptual(mine, asker=guest)).neighbours == ()


async def test_a_hash_that_is_no_plain_hex_is_compared_only_among_the_viewers_own(
    database: Database,
) -> None:
    subject, mine, theirs = new_id(), new_id(), new_id()
    near = "0x7ffffffffffff1"
    await _add(
        database,
        [
            (subject, "image", "007ffffffffffff1", None, None),
            (mine, "image", near, None, None),
            (theirs, "image", near, None, None),
        ],
    )
    guest = await create_user(database, Role.GUEST)
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(guest.id, one) for one in (subject, mine)],
        )
    kept = kept_files.prints_kept_for(database)
    await kept.near(database, subject)
    await kept.read_through()
    assert kept._held is not None
    finder = SimilarFinder(DuplicateReads(database), database)

    assert {one for one, _ in (await finder.perceptual(subject)).neighbours} == {mine, theirs}
    assert (await finder.perceptual(subject, asker=guest)).neighbours == ((mine, 0.0),)


async def test_with_no_copy_held_a_guest_is_answered_from_their_own_files_alone(
    database: Database,
) -> None:
    files = _library(random.Random(13))
    await _add(database, files)
    guest = await create_user(database, Role.GUEST)
    # Every other file, so each cluster of near ones holds some the guest may not see.
    mine = {one for one, *_ in files[::2]}
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(guest.id, one) for one in mine],
        )
    kept = kept_files.prints_kept_for(database)
    kept.allowance.budget = 100
    await kept.near(database, "nobody")
    await kept.read_through()
    assert kept._held is None and kept._refused
    every, reference = await _reference(database)
    finder = SimilarFinder(DuplicateReads(database), database)

    left_out = 0
    for row in every:
        if row.asset_id not in mine:
            continue
        near = reference[row.asset_id]
        own = {one: share for one, share in near.items() if one in mine}
        left_out += len(near) - len(own)
        found = await finder.perceptual(row.asset_id, asker=guest)
        assert found.neighbours == tuple(prints.nearest_first(own))
    assert left_out


async def test_one_copy_per_database(database: Database) -> None:
    assert kept_files.prints_kept_for(database) is kept_files.prints_kept_for(database)


def test_a_non_hex_mine_is_measured_one_at_a_time() -> None:
    held = kept_prints._built(
        0,
        [b"a", b"b", b"c"],
        [("0x0f", None), ("000f", None), ("zz0f", None)],
    )

    assert held.near("a") == {"b": 0.0}


async def test_the_viewers_files_are_read_a_batch_at_a_time_until_the_page_is_full(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _library(random.Random(10))
    await _add(database, files)
    guest = await create_user(database, Role.GUEST)
    ids = [one for one, *_ in files[:7]]
    async with database.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(guest.id, one) for one in ids if one != ids[3]],
        )
    monkeypatch.setattr(prints, "SEEN_BATCH", 2)
    ranked = [(one, 0.1 * at) for at, one in enumerate(ids[1:], 1)]
    asked: list[int] = []
    fetch_all = database.fetch_all

    async def counted(*args: Any, **options: Any) -> Any:
        asked.append(1)
        return await fetch_all(*args, **options)

    monkeypatch.setattr(database, "fetch_all", counted)

    found = await prints.seen_among(database, {"viewer": guest.id, "open": 0}, ids[0], ranked, 3)

    # The hidden fourth is passed over, and the last batch is never read.
    assert found == (ranked[0], ranked[1], ranked[3])
    assert len(asked) == 2


def test_a_file_with_neither_hash_is_given_no_slot() -> None:
    held = kept_prints._built(0, [b"a"], [("00ff", None)])

    held.change("b", None, None)

    assert held.slot("b") is None and held.added == {}


def test_an_odd_hash_with_no_regular_one_of_its_length_is_measured_against_the_odd_ones() -> None:
    from sift.kernel.content import perceptual

    held = kept_prints._built(0, [b"a", b"b"], [("0x7f", None), ("0x7e", None)])

    assert held.near("a") == {"b": perceptual.apart("0x7f", "0x7e")}


def test_a_change_read_twice_or_before_the_mark_is_applied_once() -> None:
    held = kept_prints._built(5, [b"a"], [("00ff", None)])
    changed = {"asset_id": "a", "phash": "0f0f", "videohash": None}
    rows: list[Any] = [
        {**changed, "mark": 6},
        {**changed, "mark": 6, "phash": "ffff"},
        {**changed, "mark": 4, "phash": "f0f0"},
    ]

    kept_prints._apply(held, rows)

    slot = held.slot("a")
    assert slot is not None and held.value(slot, "phash") == "0f0f" and held.mark == 6


async def test_nothing_to_wait_for_while_no_read_is_under_way() -> None:
    kept = kept_prints.KeptPrints(Allowance())

    await kept.read_through()

    assert kept._held is None and kept._loading is None


async def test_an_ask_that_outlives_its_copy_answers_nothing(database: Database) -> None:
    files = _library(random.Random(11))
    await _add(database, files)
    kept = await _held(database)
    held = kept._held
    assert held is not None

    kept.reset()

    assert kept._near(held, (), files[0][0]) is None


async def test_a_read_that_fails_leaves_the_indexes_answering(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _add(database, _library(random.Random(12)))

    async def broken(self: prints.PrintsTable) -> bool:
        raise RuntimeError("disk I/O error")

    monkeypatch.setattr(prints.PrintsTable, "triggers_present", broken)
    kept = await _held(database)

    assert kept._held is None and kept._refused
    assert await kept.near(database, "nobody") is None
    assert kept._loading is None
