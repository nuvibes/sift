# SPDX-License-Identifier: AGPL-3.0-or-later
"""The kept block index: a scan of the files that changed files exactly the pairs a scan of the
whole library files, and reads a bounded number of buckets whatever the library's size."""

from __future__ import annotations

import random
from typing import Any

import pytest

from sift.kernel.access import Role
from sift.kernel.content.duplicates import DuplicateReads, Fingerprint
from sift.kernel.db import Database
from sift.slices.dedup import index as index_module
from sift.slices.dedup import schema
from sift.slices.dedup.index import INDEX_VERSION, WHOLE_EVERY, KeptIndex
from sift.slices.dedup.matcher import _BLOCKS, VIDEO_FRAMES, Matcher, _block_masks
from sift.slices.dedup.service import DedupService
from sift.slices.dedup.tests.test_dedup import dials
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

_PUT = (
    "INSERT INTO assets (id, identity, media_type, phash, videohash, video_phash, duration_ms,"
    " added_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0)"
)

_TABLE = "SELECT asset_a, asset_b, method, distance, duration_gap_ms, status FROM dedup_candidates"


def _flipped(word: int, rng: random.Random, bits: int) -> int:
    for bit in rng.sample(range(64), bits):
        word ^= 1 << bit
    return word


class _Made:
    """Fingerprints in clusters of near ones, of all three kinds, from one seed."""

    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.made = 0

    def _row(self, media: str, word: int, frames: list[int] | None) -> tuple[Any, ...]:
        self.made += 1
        rng = self.rng
        name = f"f{self.made:06d}"
        phash = f"{word:016x}"
        videohash = "".join(f"{frame:016x}" for frame in frames) if frames else None
        video_phash = phash if media == "video" else None
        duration = rng.choice([None, 60_000, 61_000, 90_000]) if media == "video" else None
        return (name, f"id-{name}", media, phash, videohash, video_phash, duration)

    def near(self, media: str, word: int, frames: list[int] | None) -> tuple[Any, ...]:
        rng = self.rng
        moved = _flipped(word, rng, rng.choice([0, 1, 2, 5, 8, 11, 12, 20]))
        if frames is not None:
            frames = [_flipped(frame, rng, rng.choice([0, 1, 3, 12])) for frame in frames]
            if rng.random() < 0.3:
                rng.shuffle(frames)
        return self._row(media, moved, frames)

    def fresh(self, media: str | None = None) -> tuple[Any, ...]:
        rng = self.rng
        media = media or rng.choice(["image", "image", "image", "video", "gif"])
        frames = [rng.getrandbits(64) for _ in range(VIDEO_FRAMES)] if media == "gif" else None
        return self._row(media, rng.getrandbits(64), frames)

    def cluster(self) -> list[tuple[Any, ...]]:
        first = self.fresh()
        media, word = first[2], int(first[3], 16)
        frames = (
            [int(first[4][at : at + 16], 16) for at in range(0, len(first[4]), 16)]
            if first[4]
            else None
        )
        return [first, *(self.near(media, word, frames) for _ in range(self.rng.randint(1, 4)))]


async def _put(db: Database, rows: list[tuple[Any, ...]]) -> None:
    """The files, each in the one library folder: a file with no place left is in no group."""
    async with db.write() as connection:
        await connection.executemany(_PUT, rows)
        await connection.execute(
            "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('root', 'Videos', '/library/videos', 1)"
        )
        await connection.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) SELECT 'at-' || id, id, 'root', id, id, 1, 1"
            " FROM assets WHERE id NOT IN (SELECT asset_id FROM asset_locations)"
        )


async def _table(db: Database) -> dict[tuple[str, str, str], tuple[Any, ...]]:
    rows = await db.fetch_all(_TABLE)
    return {
        (row["asset_a"], row["asset_b"], row["method"]): (
            row["distance"],
            row["duration_gap_ms"],
            row["status"],
        )
        for row in rows
    }


async def _whole_would_file(
    service: DedupService, db: Database
) -> dict[tuple[str, str, str], tuple[Any, ...]]:
    """The table as a scan of the whole library would leave it."""
    want = await _table(db)
    for pair in (await service.plan()).pairs:
        key = (pair.asset_a, pair.asset_b, pair.method)
        want[key] = (pair.distance, pair.duration_gap_ms, "pending")
    return want


async def _ids(db: Database) -> list[str]:
    rows = await db.fetch_all("SELECT id FROM assets WHERE id LIKE 'f%' ORDER BY id")
    return [str(row["id"]) for row in rows]


async def _a_round(db: Database, made: _Made) -> None:
    """Files added, changed in every way the scan reads, removed, and listed again."""
    rng = made.rng
    ids = await _ids(db)
    rows = [row for _ in range(4) for row in made.cluster()]
    old = await db.fetch_all(
        "SELECT media_type, phash, videohash FROM assets WHERE id = ? AND phash IS NOT NULL",
        (rng.choice(ids),),
    ) or await db.fetch_all(
        "SELECT media_type, phash, videohash FROM assets WHERE id = ?", (ids[0],)
    )
    frames = old[0]["videohash"]
    split = [int(frames[at : at + 16], 16) for at in range(0, 480, 16)] if frames else None
    rows.append(made.near(old[0]["media_type"], int(old[0]["phash"], 16), split))
    await _put(db, rows)
    changed = rng.sample(ids, 12)
    for one in changed[:4]:
        row = made.fresh()
        await db.execute(
            "UPDATE assets SET media_type = ?, phash = ?, videohash = ?, video_phash = ?,"
            " duration_ms = ? WHERE id = ?",
            (*row[2:7], one),
        )
    await db.execute(
        "UPDATE assets SET phash = (SELECT phash FROM assets WHERE id = ?) WHERE id = ?",
        (changed[4], changed[5]),
    )
    await db.execute("UPDATE assets SET duration_ms = 1 WHERE id = ?", (changed[6],))
    await db.execute("UPDATE assets SET videohash = 'zz' WHERE id = ?", (changed[7],))
    await db.execute(
        "UPDATE assets SET phash = NULL, video_phash = NULL WHERE id = ?", (changed[8],)
    )
    for one in changed[9:]:
        await db.execute("DELETE FROM assets WHERE id = ?", (one,))
    for one in rng.sample([one for one in ids if one not in changed], 6):
        await db.execute(
            "INSERT OR REPLACE INTO dedup_changed (asset_id, mark) VALUES (?, 0)", (one,)
        )
        await db.execute(
            "DELETE FROM dedup_candidates WHERE asset_a = ? OR asset_b = ?", (one, one)
        )


async def _held(db: Database) -> tuple[set[tuple[str, str, bytes]], set[tuple[Any, ...]]]:
    """The kept index by asset, so two builds compare whatever slots they gave."""
    import numpy as np

    rows = await db.fetch_all("SELECT slot, asset_id, method, words FROM dedup_files")
    named = {row["slot"]: row["asset_id"] for row in rows}
    members: set[tuple[Any, ...]] = set()
    for row in await db.fetch_all("SELECT method, block, key, members FROM dedup_blocks"):
        packed = np.frombuffer(row["members"], dtype=index_module._member())
        for word, slot in zip(packed["word"].tolist(), packed["slot"].tolist(), strict=True):
            members.add((row["method"], row["block"], row["key"], word, named[slot]))
    return {(row["asset_id"], row["method"], bytes(row["words"])) for row in rows}, members


async def test_a_scan_of_the_changed_files_files_exactly_what_a_whole_scan_files(
    temp_db: Database, service: DedupService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Randomized adds, changes of every column the scan reads, removals and relisted files, from a
    fixed seed: after each, the pairs table equals the whole scan's, element by element."""
    made = _Made(seed=20261211)
    await _put(temp_db, [row for _ in range(70) for row in made.cluster()])
    await _put(temp_db, [made.fresh() for _ in range(150)])
    await service.scan()
    assert await service.index.indexed() is not None
    whole: list[int] = []
    find = Matcher.find

    def counted(matcher: Matcher, rows: Any) -> Any:
        whole.append(len(rows))
        return find(matcher, rows)

    monkeypatch.setattr(Matcher, "find", counted)
    for _ in range(6):
        await _a_round(temp_db, made)
        want = await _whole_would_file(service, temp_db)
        whole.clear()
        measured = service.index.measured
        await service.scan()
        assert whole == [], "the changed files alone were compared"
        assert service.index.measured > measured
        assert await _table(temp_db) == want
        assert await temp_db.fetch_all("SELECT asset_id FROM dedup_changed") == []
    kept = await _held(temp_db)
    await service.scan(whole=True)
    assert await _held(temp_db) == kept, "the kept index is the one a whole build makes"
    methods = {row["method"] for row in await temp_db.fetch_all("SELECT method FROM dedup_files")}
    assert methods == {"phash", "video_phash", "videohash"}


async def _stills(db: Database, rng: random.Random, count: int, start: int) -> None:
    rows = []
    for at in range(start, start + count):
        word = f"{rng.getrandbits(64):016x}"
        rows.append((f"s{at:07d}", f"id-s{at:07d}", "image", word, None, None, None))
    await _put(db, rows)


async def test_a_scan_of_a_few_changed_files_reads_buckets_bounded_by_them_not_the_library(
    temp_db: Database, service: DedupService
) -> None:
    """At two library sizes eight times apart, the bucket rows a scan of three changed files reads
    stay under what three files can ask for, while the whole scan reads every fingerprint."""
    rng = random.Random(7)
    asked = 3 * _BLOCKS * len(_block_masks())
    read: list[int] = []
    inserted = 0
    for size in (2_000, 16_000):
        await _stills(temp_db, rng, size - inserted, inserted)
        inserted = size
        await service.scan(whole=True)
        for one in rng.sample(await _still_ids(temp_db), 3):
            word = f"{rng.getrandbits(64):016x}"
            await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (word, one))
        before = service.index.rows_read
        await service.scan()
        read.append(service.index.rows_read - before)
    assert all(0 < rows <= asked for rows in read)
    assert asked < 16_000 // 4


async def _still_ids(db: Database) -> list[str]:
    return [str(row["id"]) for row in await db.fetch_all("SELECT id FROM assets ORDER BY id")]


async def _one_change(db: Database, service: DedupService) -> None:
    made = _Made(seed=3)
    await _put(db, [row for _ in range(10) for row in made.cluster()])
    await service.scan()
    (one,) = (await _ids(db))[:1]
    await db.execute("UPDATE assets SET phash = 'ffffffffffffffff' WHERE id = ?", (one,))


@pytest.mark.parametrize("unkept", ["never built", "another version", "a trigger gone"])
async def test_an_index_that_is_not_whole_is_never_trusted(
    temp_db: Database, service: DedupService, monkeypatch: pytest.MonkeyPatch, unkept: str
) -> None:
    await _one_change(temp_db, service)
    if unkept == "never built":
        await temp_db.execute("UPDATE dedup_index SET version = 0")
    elif unkept == "another version":
        monkeypatch.setattr(index_module, "INDEX_VERSION", INDEX_VERSION + 1)
    else:
        await temp_db.execute("DROP TRIGGER dedup_fingerprint_removed")
    assert await service.index.indexed() is None
    read = service.index.rows_read
    await service.scan()
    assert service.index.rows_read == read, "the whole library was compared"


async def test_a_press_and_a_large_change_compare_the_whole_library(
    temp_db: Database, service: DedupService
) -> None:
    await _one_change(temp_db, service)
    read = service.index.rows_read
    await service.scan(whole=True)
    assert service.index.rows_read == read
    top = await service.index.indexed()
    assert top is not None
    for one in (await _ids(temp_db))[: top // WHOLE_EVERY + 1]:
        await temp_db.execute("UPDATE assets SET duration_ms = 5 WHERE id = ?", (one,))
    await service.scan()
    assert service.index.rows_read == read


async def test_a_file_that_moves_again_during_a_scan_stays_listed(
    temp_db: Database, service: DedupService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _one_change(temp_db, service)
    listed = KeptIndex.changed

    async def then_moved(index: KeptIndex) -> list[tuple[str, int]]:
        taken = await listed(index)
        await temp_db.execute(
            "UPDATE assets SET phash = '0000000000000001' WHERE id = ?", (taken[0][0],)
        )
        return taken

    monkeypatch.setattr(KeptIndex, "changed", then_moved)
    await service.scan()
    rows = await temp_db.fetch_all("SELECT asset_id FROM dedup_changed")
    assert len(rows) == 1


async def test_the_triggers_list_every_move_with_a_rising_mark(
    temp_db: Database, service: DedupService
) -> None:
    await _put(temp_db, [_Made(seed=1).fresh("image")])
    marks = [(await temp_db.fetch_all("SELECT mark FROM dedup_changed"))[0]["mark"]]
    await temp_db.execute("UPDATE assets SET phash = '0000000000000002'")
    marks.append((await temp_db.fetch_all("SELECT mark FROM dedup_changed"))[0]["mark"])
    await temp_db.execute("UPDATE assets SET title = 'x'")
    await temp_db.execute("DELETE FROM assets")
    marks.append((await temp_db.fetch_all("SELECT mark FROM dedup_changed"))[0]["mark"])
    assert marks[0] < marks[1] < marks[2]


async def test_the_final_schema_keeps_the_triggers_on_assets(temp_db: Database) -> None:
    """A step anywhere that rebuilt `assets` would drop them, and every scan would then compare
    the whole library; asserted on the schema every component's last step leaves."""
    await temp_db.initialize_schema()
    rows = await temp_db.fetch_all(
        "SELECT name, tbl_name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'dedup_%'"
    )
    assert {(row["name"], row["tbl_name"]) for row in rows} == {
        *((name, "assets") for name in schema.MARK_TRIGGERS),
        *((name, "dedup_candidates") for name in schema.PENDING_TRIGGERS),
        *((name, "dedup_candidates") for name in schema.PAIR_TRIGGERS),
    }
    (state,) = await temp_db.fetch_all("SELECT version FROM dedup_index")
    assert state["version"] == 0


async def test_a_library_at_the_counted_triggers_gains_the_list(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for statement in (
            "DROP TABLE dedup_changed",
            "DROP TABLE dedup_files",
            "DROP TABLE dedup_blocks",
            "DROP TABLE dedup_index",
        ):
            await connection.execute(statement)
        await schema.initialize(connection, on_disk=5)
    await _put(temp_db, [_Made(seed=2).fresh("image")])
    assert len(await temp_db.fetch_all("SELECT asset_id FROM dedup_changed")) == 1


def test_a_partner_gone_since_the_list_was_read_is_no_pair() -> None:
    there = Fingerprint(asset_id="a", identity="x", media_type="image", phash="0", videohash=None)
    compared = index_module.Compared(found=[(1, 2, "phash", 3)])
    assert index_module._named(compared, [], {1: "a", 2: "b"}, {"a": there}) == []


async def test_a_file_leaving_the_index_alone_and_two_loops_the_frame_rule_turns_down(
    temp_db: Database, service: DedupService
) -> None:
    """Each frame of either GIF is near one of the other's, so they are measured, but no thirty
    frames pair off: eleven frames are near every frame and the rest only those eleven."""
    made = _Made(seed=5)
    await _put(temp_db, [row for _ in range(10) for row in made.cluster()])
    await service.scan()
    await temp_db.execute("DELETE FROM assets WHERE id = ?", ((await _ids(temp_db))[0],))
    read = service.index.rows_read
    await service.scan()
    assert service.index.rows_read > read
    near_all, near_one, other_near_all, other_near_one = 0x1F, 0x7FF << 20, 0, 0x1F ^ (0x3F << 10)
    frames = [
        [near_all] * 11 + [near_one] * 19,
        [other_near_all] * 11 + [other_near_one] * 19,
    ]
    await _put(
        temp_db,
        [
            (
                f"g{at}",
                f"id-g{at}",
                "gif",
                f"{at + 7:016x}",
                "".join(f"{f:016x}" for f in mine),
                None,
                None,
            )
            for at, mine in enumerate(frames)
        ],
    )
    want = await _whole_would_file(service, temp_db)
    await service.scan()
    assert await _table(temp_db) == want
    assert ("g0", "g1", "videohash") not in want
    kept = await _held(temp_db)
    await service.scan(whole=True)
    assert await _held(temp_db) == kept


async def test_the_groups_come_from_the_kept_grouping_and_stay_right_after_a_scan(
    temp_db: Database,
    service: DedupService,
    recorder: Any,
    clock: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A restart and a decision answer from the grouping kept in the library; after a scan of the
    changed files files and removes pairs, what is answered equals a fresh grouping."""
    made = _Made(seed=11)
    await _put(temp_db, [row for _ in range(40) for row in made.cluster()])
    await service.scan()
    shown = dials()
    first = await service.groups(shown)
    assert len(first) > 1
    grouped = DedupService._grouped
    calls: list[int] = []

    async def counted(self: DedupService, asked: Any) -> Any:
        calls.append(1)
        return await grouped(self, asked)

    monkeypatch.setattr(DedupService, "_grouped", counted)
    restarted = DedupService(temp_db, DuplicateReads(temp_db), recorder, clock=clock.now)
    assert await restarted.groups(shown) == first
    await restarted.dismiss_group(first[0], actor=await create_user(temp_db, Role.ADMIN))
    assert await restarted.groups(shown) == first[1:]
    assert calls == [], "answered from the kept grouping"
    await _a_round(temp_db, made)
    await restarted.scan()
    assert await restarted.groups(shown) == await grouped(restarted, shown)
