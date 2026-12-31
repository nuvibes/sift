# SPDX-License-Identifier: AGPL-3.0-or-later
"""The scan as a background job: claimed under the name the queue looks for, and doing what a
scan does."""

from __future__ import annotations

import asyncio
import random
import threading
import time
from collections.abc import Mapping
from typing import Any

import pytest

from sift.kernel.content.duplicates import DuplicateReads, Fingerprint
from sift.kernel.db import Connection, Database
from sift.kernel.jobs import (
    Family,
    JobContext,
    JobHeld,
    JobQueue,
    register_handler,
    registered_handlers,
)
from sift.slices.dedup import matcher as matcher_module
from sift.slices.dedup import schema
from sift.slices.dedup import service as service_module
from sift.slices.dedup.grouping import group_pairs
from sift.slices.dedup.jobs import (
    DEDUP_SCAN,
    POSTPONED_LONGEST_SECONDS,
    WAITING_FOR_FILES,
    dedup_scan,
    register_handlers,
)
from sift.slices.dedup.matcher import VIDEO_HEX, Matcher, Pair, _parsed
from sift.slices.dedup.service import DedupService
from sift.slices.dedup.tests.conftest import Library
from sift.slices.dedup.tests.test_dedup import dials
from sift.testing.eventually import EVENTUALLY_SECONDS, until

pytestmark = pytest.mark.integration

_PHASH = "0f0f0f0f0f0f0f0f"
_NEAR = "0f0f0f0f0f0f0f0e"


async def test_the_scan_is_claimed_under_the_name_the_queue_uses(
    service: DedupService, clean_handlers: None
) -> None:
    """A job type nothing can execute is refused by the queue, so the name has to match."""
    register_handlers(service=service)

    assert DEDUP_SCAN in registered_handlers()


async def test_running_the_job_files_the_pairs(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
    job_queue: JobQueue,
    clean_handlers: None,
) -> None:
    """The handler does what a scan does, and reports itself finished."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    # Two photographs: a photograph and a video are never compared.
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))

    # Registered first: the queue refuses a job type nothing can execute, which is the guard
    # doing its job rather than something to work around.
    register_handlers(service=service)
    await job_queue.enqueue(DEDUP_SCAN, {})

    # Claimed the way a worker claims it, so the job the handler is handed is a real queued job
    # rather than one built by hand: the progress it reports has somewhere to go.
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    await dedup_scan(
        JobContext(job=claimed, worker_id="worker-one", queue=job_queue), service=service
    )

    assert len(await service.groups(dials())) == 1
    # The run's own sentence, which the Tasks row and Organize's Duplicates bar say as the last run.
    noted = await temp_db.fetch_one("SELECT note FROM jobs WHERE id = ?", (claimed.id,))
    assert noted is not None and noted["note"] == "Found 1 new pairs to review."


async def test_the_plan_is_what_the_sweep_files_and_writes_nothing(
    temp_db: Database, service: DedupService, managed: Library, add_file: Any
) -> None:
    """A dry run asks `plan`, and the sweep files exactly its pairs: planned twice, nothing is
    written; swept, the planned pair is filed; planned again, nothing is left to file."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))

    planned = await service.plan()
    assert len(planned.pairs) == 1 and planned.compared == 2
    assert (await service.plan()).pairs == planned.pairs
    counted = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM dedup_candidates")
    assert counted is not None and counted["n"] == 0

    assert await service.scan() == 1
    assert (await service.plan()).pairs == ()


async def _a_pass(
    job_queue: JobQueue, service: DedupService, requested_by: str | None = None, **kwargs: Any
) -> str:
    """One scan run the way a worker runs it; the note it left."""
    await job_queue.enqueue(DEDUP_SCAN, {}, requested_by=requested_by)
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None and claimed.type == DEDUP_SCAN
    try:
        ended = await dedup_scan(
            JobContext(job=claimed, worker_id="worker-one", queue=job_queue),
            service=service,
            **kwargs,
        )
    except JobHeld as held:
        assert held.one_waits
        assert await job_queue.hold(
            claimed.id, "worker-one", str(held), retry_in=held.retry_in, one_waits=True
        )
        return str(held)
    said = None if ended is None else ended.said
    await job_queue.complete(claimed.id, "worker-one", said=said)
    row = await job_queue.get(claimed.id)
    return str(row.note) if row is not None else ""


async def test_a_settle_over_unchanged_fingerprints_reads_one_row_and_compares_nothing(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
    job_queue: JobQueue,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A whole-library read of every fingerprint costs over a second on a large library and a
    comparison more; with no fingerprint written since the last scan neither happens. A
    fingerprint changed, its version included, or a press, compares again."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))
    register_handlers(service=service)
    compared: list[int] = []
    read: list[int] = []
    find = Matcher.find
    fingerprints = DuplicateReads.fingerprints

    def counted(matcher: Matcher, rows: Any) -> Any:
        compared.append(len(rows))
        return find(matcher, rows)

    async def reading(reads: DuplicateReads, **kwargs: Any) -> Any:
        rows = await fingerprints(reads, **kwargs)
        read.append(len(rows))
        return rows

    monkeypatch.setattr(Matcher, "find", counted)
    monkeypatch.setattr(DuplicateReads, "fingerprints", reading)

    await _a_pass(job_queue, service)
    assert compared == [2] and read == [2]
    assert await _a_pass(job_queue, service) == "Sift didn't find any new duplicates."
    assert compared == [2] and read == [2], "nothing changed: no fingerprint read, none compared"
    # A write that moves nothing the scan compares is not a change.
    await temp_db.execute("UPDATE assets SET title = 'x' WHERE id = ?", (first.asset.id,))
    await _a_pass(job_queue, service)
    assert read == [2]
    await temp_db.execute(
        "UPDATE assets SET fingerprint_version = 1, phash = ? WHERE id = ?",
        (_PHASH, second.asset.id),
    )
    await _a_pass(job_queue, service)
    assert compared == [2, 2], "a fingerprint taken again is compared"
    await _a_pass(job_queue, service, requested_by="u1")
    assert compared == [2, 2, 2], "a press always compares"


async def test_the_marks_count_each_write_to_what_a_scan_compares_and_nothing_else(
    temp_db: Database, service: DedupService, managed: Library, add_file: Any
) -> None:
    """Kept by triggers on `assets`, so every writer counts, in the transaction of its write."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    before = await service.fingerprint_changes()
    await temp_db.execute("UPDATE assets SET title = 'x' WHERE id = ?", (first.asset.id,))
    assert await service.fingerprint_changes() == before, "no fingerprint yet, nothing moved"
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    assert await service.fingerprint_changes() == before + 1
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET title = 'y' WHERE id = ?", (first.asset.id,))
    assert await service.fingerprint_changes() == before + 1, "the same value written moves nothing"
    for statement, value in (
        ("UPDATE assets SET size_bytes = ? WHERE id = ?", 7),
        ("UPDATE assets SET duration_ms = ? WHERE id = ?", 9),
        ("UPDATE assets SET oshash = ? WHERE id = ?", "ab"),
    ):
        await temp_db.execute(statement, (value, first.asset.id))
    assert await service.fingerprint_changes() == before + 4
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (first.asset.id,))
    assert await service.fingerprint_changes() == before + 5


async def test_a_library_from_before_the_marks_gains_them_at_zero(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for statement in (
            "DROP TRIGGER dedup_fingerprint_added",
            "DROP TRIGGER dedup_fingerprint_removed",
            "DROP TRIGGER dedup_fingerprint_moved",
        ):
            await connection.execute(statement)
        await connection.execute("DROP TABLE dedup_fingerprint_marks")
        await schema.initialize(connection, on_disk=4)
    row = await temp_db.fetch_one("SELECT changes FROM dedup_fingerprint_marks")
    assert row is not None and row["changes"] == 0
    triggers = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'assets'"
        " AND name LIKE 'dedup_%'"
    )
    assert len(triggers) == 3


async def test_an_import_in_flight_puts_the_scan_off_and_its_end_compares_once(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
    job_queue: JobQueue,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every fingerprint written asks for a settle; while the passes writing them still have work,
    a settle reads nothing, compares nothing and asks again, so an import is compared once."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    register_handlers(service=service)

    async def fingerprint(context: JobContext) -> None:
        return None

    register_handler(
        "fingerprint_file", fingerprint, name="Fingerprinting", family=Family.FINGERPRINT
    )
    compared: list[int] = []
    find = Matcher.find

    def counted(matcher: Matcher, rows: Any) -> Any:
        compared.append(len(rows))
        return find(matcher, rows)

    monkeypatch.setattr(Matcher, "find", counted)
    writing = await job_queue.enqueue("fingerprint_file", {"asset_id": first.asset.id})
    await temp_db.execute("UPDATE jobs SET state = 'running' WHERE id = ?", (writing,))

    assert await _a_pass(job_queue, service) == WAITING_FOR_FILES
    assert compared == []
    done = await temp_db.fetch_all(
        "SELECT id FROM jobs WHERE type = ? AND state = 'done'", (DEDUP_SCAN,)
    )
    assert done == [], "a run that only put itself off is no run"
    waiting = await temp_db.fetch_all(
        "SELECT id FROM jobs WHERE type = ? AND state = 'queued'", (DEDUP_SCAN,)
    )
    assert len(waiting) == 1, "the same row, for when the import settles"
    await temp_db.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (writing,))
    await temp_db.execute("UPDATE jobs SET run_after = NULL WHERE id = ?", (str(waiting[0]["id"]),))
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None and claimed.type == DEDUP_SCAN
    await dedup_scan(
        JobContext(job=claimed, worker_id="worker-one", queue=job_queue), service=service
    )
    assert compared == [1], "the import ended: compared once"


async def test_a_scan_is_put_off_an_hour_at_most_and_a_press_never(
    temp_db: Database,
    service: DedupService,
    job_queue: JobQueue,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    register_handlers(service=service)

    async def fingerprint(context: JobContext) -> None:
        return None

    register_handler(
        "fingerprint_file", fingerprint, name="Fingerprinting", family=Family.FINGERPRINT
    )
    writing = await job_queue.enqueue("fingerprint_file", {"asset_id": "a"})
    await temp_db.execute("UPDATE jobs SET state = 'running' WHERE id = ?", (writing,))
    compared: list[int] = []

    def counted(matcher: Matcher, rows: Any) -> list[Pair]:
        compared.append(1)
        return []

    monkeypatch.setattr(Matcher, "find", counted)
    now = [1000.0]

    async def at(seconds: float, requested_by: str | None = None) -> str:
        now[0] = 1000.0 + seconds
        await temp_db.execute("DELETE FROM jobs WHERE type = ?", (DEDUP_SCAN,))
        return await _a_pass(job_queue, service, requested_by, clock=lambda: now[0])

    assert await at(0) == WAITING_FOR_FILES
    assert await at(POSTPONED_LONGEST_SECONDS - 1) == WAITING_FOR_FILES
    assert await at(0, requested_by="u1") == "Sift didn't find any new duplicates."
    assert compared == [1], "a press compares while the import runs"
    assert await at(10) == WAITING_FOR_FILES, "the wait starts again"
    assert await at(10 + POSTPONED_LONGEST_SECONDS) == "Sift didn't find any new duplicates."
    assert compared == [1], "compared nothing: no fingerprint moved since the press"


# --- the corners ------------------------------------------------------------------------------


async def test_releasing_from_one_of_several_redundant_assets_finds_the_right_one(
    temp_db: Database, service: DedupService, managed: Library, add_file: Any, recorder: Any
) -> None:
    """Two files each sitting in two places. Releasing a copy of the second must not touch the
    first, which is the case a loop over redundancies gets wrong by stopping early."""
    first = await add_file(managed, "a-one.mp4", "accepted.mp4")
    await add_file(managed, "a-two.mp4", "accepted.mp4")
    second = await add_file(managed, "b-one.jpg", "accepted.jpg")
    await add_file(managed, "b-two.jpg", "accepted.jpg")

    entries = {entry.asset_id: entry for entry in await service.reclaim(limit=50, offset=0)}
    assert len(entries) == 2

    doomed = entries[second.asset.id].copies[1]
    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    admin = await create_user(temp_db, Role.ADMIN)
    await service.release(second.asset.id, doomed.location_id, actor=admin)

    assert len(recorder.asked) == 1
    assert recorder.asked[0].asset_id == second.asset.id
    assert recorder.asked[0].asset_id != first.asset.id


def test_a_video_fingerprint_of_the_wrong_width_is_not_comparable() -> None:
    """A video fingerprint of the wrong width is not comparable, asserted at the comparison."""
    matcher = Matcher()
    full = "ab" * (VIDEO_HEX // 2)
    short = "ab" * ((VIDEO_HEX - 16) // 2)

    assert matcher._frames_apart(short, full) is None
    assert matcher._frames_apart(full, short) is None
    assert matcher._frames_apart(full, full) == 0


def test_two_videos_sharing_one_frame_are_looked_at_and_turned_down() -> None:
    """Videos sharing one frame are compared and turned down."""
    # Spread across the 64-bit space: sequential integers are all within a few bits.
    rng = random.Random(11)
    frames_a = [f"{rng.getrandbits(64):016x}" for _ in range(30)]
    frames_b = [frames_a[0]] + [f"{rng.getrandbits(64):016x}" for _ in range(29)]

    # A third video sharing a frame with each of the others, so the comparison has to reject one
    # candidate and carry on to the next rather than giving up at the first no.
    frames_c = [frames_a[1], frames_b[1]] + [f"{rng.getrandbits(64):016x}" for _ in range(28)]

    found = Matcher().find(
        [
            Fingerprint("a", "digest-a", "video", frames_a[0], "".join(frames_a)),
            Fingerprint("b", "digest-b", "video", frames_b[0], "".join(frames_b)),
            Fingerprint("c", "digest-c", "video", frames_c[0], "".join(frames_c)),
        ]
    )

    assert found == []


def test_three_copies_of_one_video_produce_every_pair_between_them() -> None:
    """Three copies of one video give every pair between them: each is a separate decision."""
    rng = random.Random(23)
    original = [f"{rng.getrandbits(64):016x}" for _ in range(30)]

    def re_encoded(seed: int) -> list[str]:
        noise = random.Random(seed)
        out = []
        for frame in original:
            value = int(frame, 16)
            for bit in noise.sample(range(63), 3):
                value ^= 1 << bit
            out.append(f"{value:016x}")
        return out

    videos = [original, re_encoded(1), re_encoded(2)]
    found = Matcher().find(
        [
            # GIFs, because the thirty-frame comparison is the GIF one: a video is judged by a
            # single number for the whole video.
            Fingerprint(name, f"digest-{name}", "gif", frames[0], "".join(frames))
            for name, frames in zip("abc", videos, strict=True)
        ]
    )

    assert {(pair.asset_a, pair.asset_b) for pair in found} == {("a", "b"), ("a", "c"), ("b", "c")}


def test_two_fingerprints_that_cannot_be_compared_do_not_agree() -> None:
    """Fingerprints that cannot be compared do not agree, asserted at the comparison."""
    a_frame = "0123456789abcdef"
    a_video = a_frame * 30

    kept, words = _parsed([a_frame, a_video, "", None, "0123456789abcdeg", a_frame.upper()], 16)
    assert kept.tolist() == [0, 5], "only the frames of the right width that are hex are compared"
    assert words[:, 0].tolist() == [0x0123456789ABCDEF, 0x0123456789ABCDEF]
    assert Matcher()._frames_apart(a_frame, a_video) is None
    # And the comparison it is standing in for still works on things that are comparable.
    assert Matcher()._frames_apart(a_video, a_video) == 0


def test_two_videos_with_the_same_digest_never_become_a_pair() -> None:
    """Two videos with the same digest never become a pair, as for stills."""
    rng = random.Random(31)
    frames = [f"{rng.getrandbits(64):016x}" for _ in range(30)]
    videohash = "".join(frames)

    found = Matcher().find(
        [
            Fingerprint("a", "one-and-the-same", "gif", frames[0], videohash),
            Fingerprint("b", "one-and-the-same", "gif", frames[0], videohash),
        ]
    )

    assert found == []


def test_each_refusal_gets_its_own_answer() -> None:
    """Each refusal has its own status: 404 nothing there, 403 not allowed, 409 the disk says no."""
    from fastapi import status

    from sift.slices.dedup.router import _refusal
    from sift.slices.dedup.service import NotAllowed, NotFound, RemovalRefused

    assert _refusal(NotFound("gone")).status_code == status.HTTP_404_NOT_FOUND
    assert _refusal(NotAllowed("no")).status_code == status.HTTP_403_FORBIDDEN
    assert _refusal(RemovalRefused("read-only")).status_code == status.HTTP_409_CONFLICT
    # The sentence survives: it is the only thing telling somebody which of the three happened.
    assert _refusal(RemovalRefused("that folder is read-only")).detail == "that folder is read-only"


async def test_the_schema_is_not_rebuilt_over_answers_somebody_already_gave(
    temp_db: Database, service: DedupService, managed: Library, add_file: Any
) -> None:
    """The initializer leaves a schema already at its version, and the dismissals in it, alone."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    # Two photographs: a photograph and a video are never compared.
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))
    await service.scan()

    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    (group,) = await service.groups(dials())
    (candidate_id,) = group.pairs
    admin = await create_user(temp_db, Role.ADMIN)
    await service.dismiss_group(group, actor=admin)

    async with temp_db.write() as connection:
        await schema.initialize(connection, on_disk=schema.VERSION)

    assert (await service.get(candidate_id)).status == "dismissed"


# --- the third kind of finding ----------------------------------------------------------------

#: The table at version two, written out as somebody upgraded once really has it.
_V2_CANDIDATES = """
CREATE TABLE dedup_candidates (
  id         TEXT PRIMARY KEY,
  asset_a    TEXT,
  asset_b    TEXT,
  method     TEXT CHECK(method IN ('phash','videohash','scene_phash')),
  distance   INTEGER,
  status     TEXT NOT NULL DEFAULT 'pending'
             CHECK(status IN ('pending','confirmed','dismissed')),
  created_at INTEGER NOT NULL,
  UNIQUE(asset_a, asset_b, method)
)
"""

_OLD_CANDIDATES = """
CREATE TABLE dedup_candidates (
  id         TEXT PRIMARY KEY,
  asset_a    TEXT,
  asset_b    TEXT,
  method     TEXT CHECK(method IN ('phash','videohash')),
  distance   INTEGER,
  status     TEXT NOT NULL DEFAULT 'pending'
             CHECK(status IN ('pending','confirmed','dismissed')),
  created_at INTEGER NOT NULL,
  UNIQUE(asset_a, asset_b, method)
)
"""


class _Handed(DuplicateReads):
    """Fingerprints handed straight to the service; the database, writer and job are real."""

    def __init__(self, database: Database, rows: list[Fingerprint]) -> None:
        super().__init__(database)
        self._rows = rows

    async def fingerprints(
        self, *, within: tuple[str, Mapping[str, object]] | None = None
    ) -> list[Fingerprint]:
        return self._rows


async def test_the_comparison_leaves_the_event_loop(
    temp_db: Database, recorder: Any, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The comparison runs off the event loop: it is held until the loop has turned beside it.
    A thousand videos spread over the 64-bit space, so nothing is filed."""
    await temp_db.initialize_schema()
    rng = random.Random(7)
    rows = [
        Fingerprint(
            asset_id=f"asset-{position}",
            identity=f"digest-{position}",
            media_type="video",
            phash=None,
            videohash=None,
            video_phash=f"{rng.getrandbits(64):016x}",
        )
        for position in range(1_000)
    ]
    service = DedupService(temp_db, _Handed(temp_db, rows), recorder, clock=clock.now)
    find = Matcher.find

    comparing, turned = threading.Event(), threading.Event()

    def held(matcher: Matcher, fingerprints: Any) -> Any:
        comparing.set()
        # Only a turn of the loop from here sets it, so a comparison on the loop would never see one.
        assert turned.wait(EVENTUALLY_SECONDS), "the loop never turned while files were compared"
        return find(matcher, fingerprints)

    monkeypatch.setattr(Matcher, "find", held)

    scan = asyncio.create_task(service.scan())
    await until(comparing.is_set, "the comparison began")
    turned.set()

    assert await scan == 0


async def _in_a_folder(connection: Connection) -> None:
    """Every file in one library folder: a file with no place left is in no group."""
    await connection.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at)"
        " VALUES ('root', 'Videos', '/library/videos', 1)"
    )
    await connection.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, first_seen_at,"
        " last_seen_at) SELECT 'at-' || id, id, 'root', id, id, 1, 1 FROM assets"
    )


async def test_the_cluster_fold_leaves_the_event_loop(
    temp_db: Database, recorder: Any, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cluster fold behind the Duplicates screen runs off the event loop, asserted on the
    thread it ran on. Ten thousand real pairs behind the table's foreign keys, all plain pairs."""
    await temp_db.initialize_schema()
    pairs = 10_000
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, width, height, size_bytes, added_at)"
            " VALUES (?, ?, 'video', 1920, 1080, ?, ?)",
            [
                (f"asset-{position}", f"digest-{position}", 1_000_000 + position, position)
                for position in range(pairs * 2)
            ],
        )
        await _in_a_folder(connection)
        await connection.executemany(
            "INSERT INTO dedup_candidates"
            " (id, asset_a, asset_b, method, distance, duration_gap_ms, created_at)"
            " VALUES (?, ?, ?, 'video_phash', 0, 0, 1)",
            [
                (f"pair-{position}", f"asset-{position * 2}", f"asset-{position * 2 + 1}")
                for position in range(pairs)
            ],
        )
    service = DedupService(temp_db, DuplicateReads(temp_db), recorder, clock=clock.now)

    ran_on: list[str] = []
    # The real fold from its own module: the service's copy of the name is an import, not an
    # export, and mypy refuses to read one through the module that borrowed it.
    real = group_pairs

    def watched(*args: Any, **rest: Any) -> Any:
        ran_on.append(threading.current_thread().name)
        return real(*args, **rest)

    monkeypatch.setattr(service_module, "group_pairs", watched)

    began = time.perf_counter()
    groups = await service.groups(dials())
    took = time.perf_counter() - began

    assert len(groups) == pairs, "the fixture has to reach the fold for its thread to mean anything"
    assert ran_on, "the fold did not run at all"
    assert ran_on[0] != threading.main_thread().name, (
        f"the cluster fold ran on {ran_on[0]}, which is the event loop's own thread: "
        f"{took * 1000:.0f} ms of arithmetic with every screen in the application waiting on it"
    )


async def test_a_pair_filed_between_the_plan_and_the_write_is_not_counted_or_reset(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another scan files the pair after this one planned it: this one counts nothing new and
    leaves the row, and the answer somebody gave it, exactly as they are."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))
    planned = await service.plan()
    assert await service.scan() == 1
    await temp_db.execute("UPDATE dedup_candidates SET status = 'dismissed'")

    async def _planned_before(_: object) -> object:
        return planned

    monkeypatch.setattr(service, "_planned", _planned_before)

    assert await service.scan(whole=True) == 0
    rows = await temp_db.fetch_all("SELECT status FROM dedup_candidates")
    assert [row["status"] for row in rows] == ["dismissed"]


async def test_a_scan_files_its_pairs_a_batch_per_write_and_has_the_groups_ready(
    temp_db: Database, recorder: Any, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Five alike pictures are ten pairs, filed two to a write, and a pair already answered keeps
    its answer; the groups are ready again before anybody asks."""
    await temp_db.initialize_schema()
    names = [f"asset-{one}" for one in range(5)]
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, size_bytes, added_at)"
            " VALUES (?, ?, 'image', 1000, 1)",
            [(name, f"digest-{name}") for name in names],
        )
        await _in_a_folder(connection)
        await connection.execute(
            "INSERT INTO dedup_candidates (id, asset_a, asset_b, method, distance, status,"
            " created_at) VALUES ('answered', 'asset-0', 'asset-1', 'phash', 1, 'dismissed', 1)"
        )
    alike = [f"{int(_PHASH, 16) ^ (1 << one):016x}" for one in range(5)]
    rows = [
        Fingerprint(name, f"digest-{name}", "image", value, None)
        for name, value in zip(names, alike, strict=True)
    ]
    service = DedupService(temp_db, _Handed(temp_db, rows), recorder, clock=clock.now)
    monkeypatch.setattr(service_module, "FILED_PER_WRITE", 2)
    writes: list[int] = []
    file = service._file

    async def counted(pairs: Any) -> int:
        writes.append(len(pairs))
        return await file(pairs)

    monkeypatch.setattr(service, "_file", counted)
    assert await service.groups(dials()) == []

    # The pair already answered is planned again, as one filed by another scan meanwhile would be.
    planned = await service.plan()
    monkeypatch.setattr(service, "_planned", lambda _: _answered(planned, "asset-0", "asset-1"))
    assert await service.scan() == 9

    assert writes == [2, 2, 2, 2, 2]
    (status,) = await temp_db.fetch_all("SELECT status FROM dedup_candidates WHERE id = 'answered'")
    assert status["status"] == "dismissed"

    async def recomputed(_: Any) -> Any:
        raise AssertionError("the scan left the groups to the next screen that asks")

    monkeypatch.setattr(service, "_grouped", recomputed)
    assert len(await service.groups(dials())) == 1


async def _answered(
    planned: service_module.DuplicatePlan, first: str, second: str
) -> service_module.DuplicatePlan:
    pair = Pair(asset_a=first, asset_b=second, method="phash", distance=1)
    return service_module.DuplicatePlan(compared=planned.compared, pairs=(pair, *planned.pairs))


async def _triggers(db: Database) -> set[str]:
    rows = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'assets'"
        " AND name LIKE 'dedup_%'"
    )
    return {str(row["name"]) for row in rows}


async def test_a_trigger_gone_is_put_back_and_the_next_settle_compares_the_whole_library(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
    job_queue: JobQueue,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rebuild of `assets` drops its triggers, and an uncounted write would otherwise read as
    nothing changed for the life of the process: the settle checks them before it skips, puts
    them back and compares everything; a boot puts them back too."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    register_handlers(service=service)
    compared: list[int] = []
    find = Matcher.find

    def counted(matcher: Matcher, rows: Any) -> Any:
        compared.append(len(rows))
        return find(matcher, rows)

    monkeypatch.setattr(Matcher, "find", counted)
    await _a_pass(job_queue, service)
    assert compared == [1]
    await temp_db.execute("DROP TRIGGER dedup_fingerprint_moved")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))
    assert await _a_pass(job_queue, service) == "Found 1 new pairs to review."
    assert compared == [1, 2], "the whole library, not the list the gone trigger never kept"
    assert await _triggers(temp_db) == set(schema.MARK_TRIGGERS)
    assert await service.index.indexed() is not None, "built again by that scan"

    await temp_db.execute("DROP TRIGGER dedup_fingerprint_added")
    await temp_db.initialize_schema()
    assert await _triggers(temp_db) == set(schema.MARK_TRIGGERS), "and at every boot"
    assert await service.index.indexed() is None


async def test_a_new_identity_is_a_change_and_the_scan_files_what_a_whole_scan_files(
    temp_db: Database,
    service: DedupService,
    managed: Library,
    add_file: Any,
) -> None:
    """A file found to hold other bytes is listed and counted like any fingerprint write, so the
    scan of the files that changed compares it again: here against a pair since cleared."""
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_PHASH, first.asset.id))
    await temp_db.execute("UPDATE assets SET phash = ? WHERE id = ?", (_NEAR, second.asset.id))
    rng = random.Random(5)
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, phash, added_at)"
            " VALUES (?, ?, 'image', ?, 0)",
            [(f"s{at}", f"id-s{at}", f"{rng.getrandbits(64):016x}") for at in range(12)],
        )
    await service.scan()
    await temp_db.execute("DELETE FROM dedup_candidates")
    before = await service.fingerprint_changes()
    await temp_db.execute("UPDATE assets SET identity = 'other' WHERE id = ?", (second.asset.id,))
    assert await service.fingerprint_changes() == before + 1
    listed = await temp_db.fetch_all("SELECT asset_id FROM dedup_changed")
    assert [row["asset_id"] for row in listed] == [second.asset.id]
    whole = (await service.plan()).pairs
    read = service.index.rows_read
    assert await service.scan() == 1
    assert service.index.rows_read > read, "the changed file alone was compared"
    rows = await temp_db.fetch_all("SELECT asset_a, asset_b, method FROM dedup_candidates")
    assert [(row["asset_a"], row["asset_b"], row["method"]) for row in rows] == [
        (pair.asset_a, pair.asset_b, pair.method) for pair in whole
    ]


@pytest.mark.parametrize("ended", ["failed", "canceled"])
async def test_an_import_that_failed_or_was_canceled_puts_nothing_off(
    temp_db: Database,
    service: DedupService,
    job_queue: JobQueue,
    clean_handlers: None,
    ended: str,
) -> None:
    register_handlers(service=service)

    async def fingerprint(context: JobContext) -> None:
        return None

    register_handler(
        "fingerprint_file", fingerprint, name="Fingerprinting", family=Family.FINGERPRINT
    )
    writing = await job_queue.enqueue("fingerprint_file", {"asset_id": "a"})
    await temp_db.execute("UPDATE jobs SET state = ? WHERE id = ?", (ended, writing))
    assert await _a_pass(job_queue, service) == "Sift didn't find any new duplicates."


def test_gifs_sharing_a_frame_are_paired_a_share_at_a_time_with_the_same_pairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A frame many GIFs share makes sides with the square of their number; past the bound the
    GIFs are paired a share at a time, and the pairs are the ones a single pass finds."""
    import numpy as np

    rng = np.random.default_rng(11)
    words = rng.integers(0, 2**63, size=(60, matcher_module.VIDEO_FRAMES), dtype=np.int64)
    words = words.view(np.uint64)
    words[:, 0] = np.uint64(0x0123456789ABCDEF)
    words[40:] = words[:20] ^ np.uint64(0b101)
    words[45, 3:9] ^= np.uint64(0xFFFF0000)
    once = matcher_module._loop_candidates(words)
    assert len(once) == 20
    shares: list[int] = []
    cut = matcher_module._shares

    def counted(load: Any) -> Any:
        for share in cut(load):
            shares.append(int(share.sum()))
            yield share

    monkeypatch.setattr(matcher_module, "LOOP_SIDES", 40)
    monkeypatch.setattr(matcher_module, "_shares", counted)
    assert matcher_module._loop_candidates(words) == once
    assert len(shares) > 2 and sum(shares) == len(words)
