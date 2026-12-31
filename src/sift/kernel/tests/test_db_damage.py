# SPDX-License-Identifier: AGPL-3.0-or-later
"""Damage to the database file: found at start and wherever a statement meets it, fatal to every
write from then on, and repaired into a fresh file with the damaged one kept."""

from __future__ import annotations

import asyncio
import contextlib
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import pytest
from structlog.testing import capture_logs

from sift.kernel import db_boot, db_damage, db_engine, db_repair
from sift.kernel import ids as ids_module
from sift.kernel.db import (
    Connection,
    Database,
    SqliteCapabilities,
    keep_the_log_folded,
    register_schema_initializer,
)
from sift.kernel.db_boot import check_after_update_progress, checking_after_update
from sift.kernel.db_damage import DamageWatch, LibraryDamaged, QuickCheck, is_damage
from sift.kernel.db_repair_run import RepairRefused, RepairRun
from sift.kernel.ids import floor_at, new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.sizes import size_said
from sift.testing.eventually import EVENTUALLY_SECONDS, until
from sift.testing.fixtures import FakeClock

pytestmark = pytest.mark.usefixtures("clean_registry")

_ROWS = 3000


def _build(path: Path) -> None:
    """A small library-shaped file: one table and an index on it, the log folded in."""
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
    connection.execute("CREATE INDEX ix_t_name ON t (name)")
    connection.executemany(
        "INSERT INTO t (name) VALUES (?)", [(f"name-{n:05}",) for n in range(_ROWS)]
    )
    connection.commit()
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()


def _damage_an_index_page(path: Path, *, index: str = "ix_t_name") -> None:
    """Scramble the cells of one leaf of `index`, as a lost write leaves a page."""
    connection = sqlite3.connect(path)
    root = connection.execute(
        "SELECT rootpage FROM sqlite_schema WHERE name = ?", (index,)
    ).fetchone()[0]
    size = connection.execute("PRAGMA page_size").fetchone()[0]
    connection.close()
    with path.open("r+b") as raw:
        raw.seek((root - 1) * size)
        page = raw.read(size)
        assert page[0] in (2, 5), "the root is an interior page, of an index or of a table"
        first_cell = int.from_bytes(page[12:14], "big")
        leaf = int.from_bytes(page[first_cell : first_cell + 4], "big")
        raw.seek((leaf - 1) * size)
        cells = bytearray(raw.read(size))
        for at in range(int.from_bytes(cells[5:7], "big"), size, 7):
            cells[at] ^= 0x5A
        raw.seek((leaf - 1) * size)
        raw.write(cells)


def _stopped(watch: DamageWatch) -> bool:
    """Read afresh, past what an earlier assertion told the type checker."""
    return watch.writing_stopped


@pytest.fixture
def damaged(tmp_path: Path) -> Path:
    path = tmp_path / "sift.sqlite3"
    _build(path)
    _damage_an_index_page(path)
    return path


@pytest.mark.unit
def test_only_sqlites_damage_reads_as_damage() -> None:
    assert is_damage(sqlite3.DatabaseError("database disk image is malformed"))
    assert is_damage(sqlite3.DatabaseError("file is not a database"))
    assert not is_damage(sqlite3.OperationalError("database is locked"))
    assert not is_damage(RuntimeError("database disk image is malformed"))


@pytest.mark.unit
def test_damage_is_read_from_the_code_whatever_the_words_say() -> None:
    # 267 is the extended code of a damaged virtual table: 11 in its low byte.
    damaged, locked = sqlite3.DatabaseError("step failed"), sqlite3.DatabaseError("step failed")
    damaged.sqlite_errorcode, locked.sqlite_errorcode = 267, 261

    assert is_damage(damaged)
    assert not is_damage(locked)


@pytest.mark.unit
def test_damage_is_said_once_and_refuses_every_write_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[str] = []
    monkeypatch.setattr(db_damage.log, "error", lambda event, **_fields: said.append(event))
    watch = DamageWatch()
    watch.refuse()
    watch.noticed(sqlite3.OperationalError("database is locked"), source="read")
    assert not watch.writing_stopped
    for _ in range(3):
        watch.noticed(
            sqlite3.DatabaseError("database disk image is malformed"),
            source="write",
            statement="UPDATE jobs SET state = ?",
        )
    assert watch.damage is not None and watch.damage.statement == "UPDATE jobs SET state = ?"
    assert said == ["db.damaged"]
    with pytest.raises(
        LibraryDamaged,
        match=r"This library's database is damaged\. Sift stopped saving changes to prevent more damage\. Repair the library to continue\.",
    ):
        watch.refuse()


@pytest.mark.unit
def test_the_check_finds_the_damage_and_passes_a_sound_file(damaged: Path, tmp_path: Path) -> None:
    assert QuickCheck(damaged).run() != []
    sound = tmp_path / "sound.sqlite3"
    _build(sound)
    assert QuickCheck(sound).run() == []


@pytest.mark.unit
def test_a_check_stopped_before_it_starts_reads_nothing(tmp_path: Path) -> None:
    sound = tmp_path / "sound.sqlite3"
    _build(sound)
    check = QuickCheck(sound)
    check.stop()
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        check.run()


@pytest.mark.unit
def test_a_check_says_how_much_of_the_file_it_has_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step a page while it reads the file, so what it says is a share of the file and only
    grows; what follows has no length known ahead, and reads as all of it."""
    sound = tmp_path / "sound.sqlite3"
    _build(sound)
    monkeypatch.setattr(db_damage, "_CHECK_LOOK_STEPS", 1)
    monkeypatch.setattr(db_damage, "_PACE_AFTER_SECONDS", 0.0)
    seen: list[db_damage.CheckProgress] = []

    class Watched(QuickCheck):
        def _stepped(self) -> None:
            super()._stepped()
            now = self.progress()
            assert now is not None
            seen.append(now)

    check = Watched(sound)
    assert check.progress() is None
    assert check.run() == []
    assert check.progress() is None

    pages = sound.stat().st_size // 4096
    assert {one.whole for one in seen} == {sound.stat().st_size}
    assert [one.read // 4096 for one in seen[:pages]] == list(range(1, pages + 1))
    assert all(one.read == one.whole for one in seen[pages:])
    assert all((one.seconds_left is None) is (one.read == one.whole) for one in seen)


@pytest.mark.unit
def test_an_empty_page_is_not_counted_as_one_to_read(tmp_path: Path) -> None:
    emptied = tmp_path / "emptied.sqlite3"
    _build(emptied)
    with contextlib.closing(sqlite3.connect(emptied)) as connection:
        connection.execute("CREATE TABLE gone AS SELECT zeroblob(400000) AS long")
        connection.execute("DROP TABLE gone")
        connection.commit()
        [free] = connection.execute("PRAGMA freelist_count").fetchone()
    assert free > 90
    seen: list[db_damage.CheckProgress | None] = []

    class Watched(QuickCheck):
        def _stepped(self) -> None:
            super()._stepped()
            seen.append(self.progress())

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db_damage, "_CHECK_LOOK_STEPS", 1)
        assert Watched(emptied).run() == []

    assert {one.whole for one in seen if one} == {emptied.stat().st_size - free * 4096}


@pytest.mark.unit
async def test_a_check_that_could_not_finish_says_so_and_finds_nothing(tmp_path: Path) -> None:
    sound = tmp_path / "sound.sqlite3"
    _build(sound)
    check = QuickCheck(sound)
    check.stop()
    watch = DamageWatch()
    assert await db_damage.check_once(check, watch, reason="open") is None
    assert not watch.writing_stopped
    assert check.finished(0)


@pytest.mark.unit
async def test_a_file_that_is_not_a_database_at_all_is_damage(tmp_path: Path) -> None:
    garbage = tmp_path / "garbage.sqlite3"
    garbage.write_bytes(b"\x5a" * 8192)
    watch = DamageWatch()
    assert await db_damage.check_once(QuickCheck(garbage), watch, reason="open") is False
    assert watch.writing_stopped


@pytest.mark.integration
async def test_a_failing_check_still_lets_the_start_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(_check: QuickCheck, _watch: DamageWatch, *, reason: str) -> None:
        raise RuntimeError(reason)

    monkeypatch.setattr("sift.kernel.db.check_once", broken)
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        await asyncio.wait_for(database.checked(), timeout=EVENTUALLY_SECONDS)
        await database.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    finally:
        await database.close()
    await database.close()


def test_the_daily_check_waits_for_quiet_and_is_never_put_off_twice() -> None:
    day, idle = db_damage.CHECK_EVERY_SECONDS, db_damage.CHECK_AFTER_IDLE_SECONDS
    due = db_damage.check_due
    assert due(since_last=day - 1, idle_for=10 * day, quiet=True) is None
    assert due(since_last=day, idle_for=0, quiet=True) == "quiet"
    assert due(since_last=day, idle_for=10 * day, quiet=False) is None
    assert due(since_last=day, idle_for=idle, quiet=None) == "idle"
    assert due(since_last=day, idle_for=idle - 1, quiet=None) is None
    assert due(since_last=2 * day - 1, idle_for=0, quiet=False) is None
    assert due(since_last=2 * day, idle_for=0, quiet=False) == "overdue"
    assert due(since_last=2 * day, idle_for=0, quiet=None) == "overdue"


@pytest.mark.integration
async def test_the_daily_check_asks_quiet_hours_and_holds_the_log_unless_overdue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[bool | None] = []
    runs: list[tuple[str, int | None]] = []
    said = iter([None, "quiet", "quiet", "overdue"])
    done = asyncio.Event()

    def due(*, since_last: float, idle_for: float, quiet: bool | None) -> str | None:
        assert since_last >= 0 and idle_for >= 0
        asked.append(quiet)
        return next(said, None)

    async def check_now(self: Database, reason: str, *, cap: int | None) -> bool:
        runs.append((reason, cap))
        if reason == "overdue":
            done.set()
        # The first daily run gives way to the writes, so the next look runs it again.
        return reason == "open" or len(runs) > 2

    monkeypatch.setattr("sift.kernel.db.CHECK_LOOK_EVERY_SECONDS", 0.01)
    monkeypatch.setattr("sift.kernel.db.check_due", due)
    monkeypatch.setattr(Database, "_check_now", check_now)
    database = Database(tmp_path / "f.sqlite3")

    async def quiet_open() -> bool:
        return True

    database.declare_quiet_hours(quiet_open)
    await database.connect()
    try:
        await asyncio.wait_for(done.wait(), timeout=EVENTUALLY_SECONDS)
    finally:
        await database.close()
    cap = db_damage.CHECK_LOG_CAP_BYTES
    late = db_damage.CHECK_OVERDUE_LOG_CAP_BYTES
    assert runs == [("open", None), ("quiet", cap), ("quiet", cap), ("overdue", late)]
    assert asked[:4] == [True, True, True, True]


def test_an_overdue_check_is_put_off_a_few_times_and_then_runs_whatever_the_log_does() -> None:
    cap, late = db_damage.CHECK_LOG_CAP_BYTES, db_damage.CHECK_OVERDUE_LOG_CAP_BYTES
    assert late > cap
    assert db_damage.check_cap("quiet", 0) == db_damage.check_cap("idle", 9) == cap
    most = db_damage.CHECK_OVERDUE_PUT_OFF
    assert [db_damage.check_cap("overdue", n) for n in range(most + 1)] == [*[late] * most, None]


@pytest.mark.integration
async def test_an_overdue_check_that_gave_way_runs_uncapped_in_the_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[int | None] = []
    done = asyncio.Event()

    async def check_now(self: Database, reason: str, *, cap: int | None) -> bool:
        if reason == "open":
            return True
        runs.append(cap)
        if cap is None:
            done.set()
        # It gives way to the writes while it is capped.
        return cap is None

    monkeypatch.setattr("sift.kernel.db.CHECK_LOOK_EVERY_SECONDS", 0.01)
    monkeypatch.setattr("sift.kernel.db.check_due", lambda **_asked: "overdue")
    monkeypatch.setattr(Database, "_check_now", check_now)
    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        await asyncio.wait_for(done.wait(), timeout=EVENTUALLY_SECONDS)
    finally:
        await database.close()
    late = db_damage.CHECK_OVERDUE_LOG_CAP_BYTES
    assert runs[: db_damage.CHECK_OVERDUE_PUT_OFF + 1] == [
        *[late] * db_damage.CHECK_OVERDUE_PUT_OFF,
        None,
    ]


@pytest.mark.integration
async def test_a_check_gives_way_once_the_log_passes_its_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gave_way = asyncio.Event()
    loop = asyncio.get_running_loop()

    async def held(check: QuickCheck, _watch: DamageWatch, *, reason: str) -> None:
        del reason
        await gave_way.wait()
        # Given way, the next check is still free to run.
        assert await asyncio.to_thread(check.run) == []

    database = Database(tmp_path / "f.sqlite3")
    await database.connect()
    try:
        await database.checked()
        before = database._last_wrote
        await asyncio.sleep(0.02)
        await database.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        # A write is what a quiet moment is measured from.
        assert database._last_wrote > before
        monkeypatch.setattr("sift.kernel.db.check_once", held)
        real = database._check.give_way

        def give_way() -> None:
            real()
            loop.call_soon_threadsafe(gave_way.set)

        monkeypatch.setattr(database._check, "give_way", give_way)
        assert (
            await asyncio.wait_for(database._check_now("quiet", cap=1), timeout=EVENTUALLY_SECONDS)
            is False
        )
        assert gave_way.is_set()
    finally:
        await database.close()


async def test_a_check_with_no_cap_is_never_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def sound(_check: QuickCheck, _watch: DamageWatch, *, reason: str) -> bool:
        del reason
        return True

    async def failing(_check: QuickCheck, _watch: DamageWatch, *, reason: str) -> bool:
        raise RuntimeError(reason)

    database = Database(tmp_path / "f.sqlite3")
    monkeypatch.setattr("sift.kernel.db.check_once", sound)
    assert await database._check_now("overdue", cap=None) is True
    monkeypatch.setattr("sift.kernel.db.check_once", failing)
    # A check that fails outright counts as run: it is not retried at every look.
    assert await database._check_now("quiet", cap=db_damage.CHECK_LOG_CAP_BYTES) is True


@pytest.mark.integration
async def test_damage_an_inline_read_meets_stops_writing(
    damaged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never_done(_check: QuickCheck, _watch: DamageWatch, *, reason: str) -> None:
        del reason
        await asyncio.Event().wait()

    monkeypatch.setattr("sift.kernel.db.check_once", never_done)
    database = Database(damaged)
    await database.connect()
    try:

        def malformed(*_args: object) -> object:
            raise sqlite3.DatabaseError("database disk image is malformed")

        with pytest.raises(sqlite3.DatabaseError):
            database._noticing(malformed, database._point, "SELECT 1", ())  # type: ignore[arg-type]
        assert database.damage.writing_stopped
    finally:
        await database.close()


@pytest.mark.integration
async def test_damage_found_at_open_stops_writing_and_the_queue(damaged: Path) -> None:
    database = Database(damaged)
    await database.connect()
    try:
        await asyncio.wait_for(database.checked(), timeout=EVENTUALLY_SECONDS)
        assert database.damage.writing_stopped
        with pytest.raises(LibraryDamaged):
            await database.execute("INSERT INTO t (name) VALUES ('more')")
        with pytest.raises(LibraryDamaged):
            await database.fold_the_log_back()
        # A file with no versions at all cannot be started on.
        with pytest.raises(LibraryDamaged):
            await database.initialize_schema()
        assert await JobQueue(database, clock=FakeClock(1000).now).claim("worker") is None
        rows = await database.fetch_all("SELECT count(*) AS n FROM t NOT INDEXED")
        assert rows[0]["n"] == _ROWS, "reads go on"
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_damaged_library_with_its_schema_current_still_starts(tmp_path: Path) -> None:
    """Read as it stands: the start goes on, writes nothing, and starts no work after it."""
    database = Database(tmp_path / "current.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        started = list(database._after_boot)
        database.damage.found(source="test", detail="database disk image is malformed")
        await database.initialize_schema()
        assert database._after_boot == started
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_last_id_that_cannot_be_read_neither_stops_the_start_nor_the_other_floors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lost table costs its own component the floor under its ids, and nothing else."""

    async def notes(connection: Connection, _on_disk: int) -> None:
        await connection.execute("CREATE TABLE notes (id TEXT PRIMARY KEY)")

    async def letters(connection: Connection, _on_disk: int) -> None:
        await connection.execute("CREATE TABLE letters (id TEXT PRIMARY KEY)")

    async def stamps(connection: Connection, _on_disk: int) -> None:
        await connection.execute("CREATE TABLE stamps (id TEXT PRIMARY KEY)")

    register_schema_initializer("notes", 1, notes)
    register_schema_initializer("letters", 1, letters)
    # The unreadable one is asked first, so the other's floor is set after it.
    monkeypatch.setattr(
        db_boot,
        "_LAST_IDS",
        {
            "notes": "SELECT MAX(id) AS last FROM notes",
            "letters": "SELECT MAX(id) AS last FROM letters",
        },
    )
    monkeypatch.setattr(ids_module, "_last_random", 0)
    monkeypatch.setattr(ids_module, "_last_ms", -1)
    database = Database(tmp_path / "lost.sqlite3")
    await database.connect()
    try:
        await database.initialize_schema()
        # Kept by a clock a day ahead of this one.
        kept = floor_at(int(time.time() * 1000) + 86_400_000)
        await database.execute("INSERT INTO letters (id) VALUES (?)", (kept,))
        await database.execute("DROP TABLE notes")
        assert new_id() < kept

        register_schema_initializer("stamps", 1, stamps)
        with capture_logs() as logs:
            await database.initialize_schema()

        unread = [entry for entry in logs if entry["event"] == "db.last_id_unread"]
        assert [(entry["component"], entry["log_level"]) for entry in unread] == [
            ("notes", "warning")
        ]
        assert new_id() > kept, "the other component's ids went on below its last"
        assert await database.fetch_all("SELECT id FROM stamps") == [], "the step due was taken"
    finally:
        await database.close()


@pytest.mark.integration
async def test_damage_a_read_meets_stops_writing(
    damaged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check is not the only way to find it: the first statement that meets it says so."""

    async def never_done(_check: QuickCheck, _watch: DamageWatch, *, reason: str) -> None:
        del reason
        await asyncio.Event().wait()

    monkeypatch.setattr("sift.kernel.db.check_once", never_done)
    database = Database(damaged)
    await database.connect()
    try:
        watch = database.damage
        assert not watch.writing_stopped
        with pytest.raises(sqlite3.DatabaseError, match="malformed"):
            await database.fetch_all("SELECT count(*) FROM t WHERE name > 'name-00100'")
        assert database.damage is watch and _stopped(watch), "the read that met it said so"
        with pytest.raises(LibraryDamaged):
            async with database.write():
                pass
    finally:
        await database.close()


@pytest.mark.integration
async def test_damage_a_write_meets_stops_the_next_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "w.sqlite3")
    await database.connect()
    try:
        await database.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        with pytest.raises(sqlite3.DatabaseError):
            async with database.write():
                raise sqlite3.DatabaseError("database disk image is malformed")
        with pytest.raises(LibraryDamaged):
            await database.execute("INSERT INTO t VALUES (1)")
    finally:
        await database.close()


@pytest.mark.integration
async def test_the_keeper_copies_nothing_into_a_damaged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "k.sqlite3")
    await database.connect()
    copies: list[int] = []

    async def counted(**_asked: object) -> tuple[int, int]:
        copies.append(1)
        return 0, 0

    monkeypatch.setattr(database, "copy_the_log_back", counted)
    database.damage.found(source="test", detail="database disk image is malformed")
    stop = asyncio.Event()
    try:
        keeper = asyncio.create_task(
            keep_the_log_folded(database, stop, interval=0.01, look=0.005, copy_at=0)
        )
        await asyncio.sleep(0.1)
        stop.set()
        await keeper
        assert copies == []
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_schema_step_waits_for_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Steps rewrite tables, so none is committed before the file is known sound."""
    answered = asyncio.Event()
    real = db_damage.check_once

    async def held(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
        await answered.wait()
        return await real(check, watch, reason=reason)

    def versions() -> int:
        raw = sqlite3.connect(f"file:{tmp_path / 's.sqlite3'}?mode=ro", uri=True)
        try:
            return int(raw.execute("SELECT count(*) FROM schema_version").fetchone()[0])
        finally:
            raw.close()

    monkeypatch.setattr("sift.kernel.db.check_once", held)
    database = Database(tmp_path / "s.sqlite3")
    await database.connect()
    try:
        stepping = asyncio.create_task(database.initialize_schema())
        await asyncio.sleep(0.2)
        assert not stepping.done(), "the steps finished before the check answered"
        assert versions() == 0, "a step was committed before the check answered"
        answered.set()
        await asyncio.wait_for(stepping, timeout=EVENTUALLY_SECONDS)
        assert versions() > 0
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_start_with_steps_due_says_it_is_checking_until_the_check_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The start screen asks, so a long check after an update does not read as a stuck start."""
    answered = asyncio.Event()
    real = db_damage.check_once

    async def held(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
        await answered.wait()
        return await real(check, watch, reason=reason)

    monkeypatch.setattr("sift.kernel.db.check_once", held)
    database = Database(tmp_path / "s.sqlite3")
    await database.connect()
    try:
        assert checking_after_update() is False
        stepping = asyncio.create_task(database.initialize_schema())
        await until(checking_after_update, "the start said it is checking")
        assert not stepping.done()
        # Nothing read yet, so nothing to say of how far it is.
        assert check_after_update_progress() is None
        answered.set()
        await asyncio.wait_for(stepping, timeout=EVENTUALLY_SECONDS)
        assert checking_after_update() is False
    finally:
        await database.close()


@pytest.mark.integration
async def test_the_file_is_being_checked_from_its_open_until_the_first_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the task list reads to say why no work has begun."""
    answered = asyncio.Event()
    real = db_damage.check_once

    async def held(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
        await answered.wait()
        return await real(check, watch, reason=reason)

    monkeypatch.setattr("sift.kernel.db.check_once", held)
    database = Database(tmp_path / "s.sqlite3")
    seen = [database.being_checked]
    await database.connect()
    try:
        seen.append(database.being_checked)
        answered.set()
        await asyncio.wait_for(database.checked(), timeout=EVENTUALLY_SECONDS)
        seen.append(database.being_checked)
    finally:
        await database.close()
    assert seen == [False, True, False], "before the open, while it reads, once it has an answer"


@pytest.mark.integration
async def test_nothing_is_claimed_before_the_check_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answered = asyncio.Event()
    real = db_damage.check_once

    async def held(check: QuickCheck, watch: DamageWatch, *, reason: str) -> bool | None:
        await answered.wait()
        return await real(check, watch, reason=reason)

    first = Database(tmp_path / "q.sqlite3")
    await first.connect()
    await first.initialize_schema()
    await first.close()
    monkeypatch.setattr("sift.kernel.db.check_once", held)
    database = Database(tmp_path / "q.sqlite3")
    await database.connect()
    try:
        claiming = asyncio.create_task(
            JobQueue(database, clock=FakeClock(1000).now).claim("worker")
        )
        await asyncio.sleep(0.05)
        assert not claiming.done(), "a claim went ahead of the check"
        answered.set()
        assert await asyncio.wait_for(claiming, timeout=EVENTUALLY_SECONDS) is None
    finally:
        await database.close()


@pytest.mark.integration
def test_the_repair_rebuilds_the_file_and_keeps_the_damaged_one(damaged: Path) -> None:
    done = db_repair.repair_database(damaged, now=1_700_000_000)
    assert done.tables == 1 and done.rows == _ROWS
    assert QuickCheck(damaged).run() == []
    connection = sqlite3.connect(damaged)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert (
            connection.execute("SELECT count(*) FROM t WHERE name > 'name-00100'").fetchone()[0]
            == _ROWS - 101
        )
    finally:
        connection.close()
    kept = done.set_aside / damaged.name
    assert kept.is_file() and QuickCheck(kept).run() != [], "the damaged file is kept as it was"
    assert not list(damaged.parent.glob("repair-*")), "the working folder is gone"


@pytest.mark.integration
def test_a_rebuild_that_does_not_prove_whole_moves_nothing(
    damaged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = damaged.read_bytes()
    monkeypatch.setattr(
        db_repair, "_prove", lambda _copy, _rebuilt: ({}, ["row counts differ in t"])
    )
    with pytest.raises(db_repair.RepairFailed, match="Nothing was moved"):
        db_repair.repair_database(damaged, now=1_700_000_000)
    assert damaged.read_bytes() == before
    assert not list(damaged.parent.glob("damaged-*"))


@pytest.mark.unit
def test_the_proof_refuses_a_rebuild_missing_rows(tmp_path: Path) -> None:
    whole, short = tmp_path / "whole.sqlite3", tmp_path / "short.sqlite3"
    _build(whole)
    _build(short)
    connection = sqlite3.connect(short)
    connection.execute("DELETE FROM t WHERE id = 7")
    connection.commit()
    connection.close()
    _counts, problems = db_repair._prove(whole, short)
    assert problems == ["row counts differ in t"]


@pytest.mark.unit
def test_the_proof_refuses_a_damaged_or_changed_rebuild(tmp_path: Path) -> None:
    whole, astray = tmp_path / "whole.sqlite3", tmp_path / "astray.sqlite3"
    _build(whole)
    _build(astray)
    # An index whose entries no longer match its table: what integrity_check exists to find.
    connection = sqlite3.connect(astray)
    connection.execute("PRAGMA writable_schema = ON")
    connection.execute(
        "UPDATE sqlite_schema SET sql = 'CREATE INDEX ix_t_name ON t (id, name)'"
        " WHERE name = 'ix_t_name'"
    )
    connection.commit()
    connection.close()
    _counts, problems = db_repair._prove(whole, astray)
    assert problems[0].startswith("integrity: ")
    stamped = tmp_path / "stamped.sqlite3"
    _build(stamped)
    connection = sqlite3.connect(stamped)
    connection.execute("PRAGMA user_version = 7")
    connection.close()
    _counts, problems = db_repair._prove(whole, stamped)
    assert problems == ["the schema or its version stamps changed"]
    for path in (whole, stamped):
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA user_version = 0")
        connection.execute("CREATE TABLE child (id INTEGER PRIMARY KEY, t_id REFERENCES t (id))")
        connection.execute("INSERT INTO child (t_id) VALUES (999999)")
        connection.commit()
        connection.close()
    _counts, problems = db_repair._prove(whole, stamped)
    assert problems == ["a foreign key points at nothing"]


@pytest.mark.unit
def test_a_repair_never_writes_over_an_earlier_one(damaged: Path) -> None:
    db_repair.repair_database(damaged, now=1_700_000_000)
    with pytest.raises(FileExistsError, match="already there"):
        db_repair.repair_database(damaged, now=1_700_000_000)


def _scramble_a_leaf_of(path: Path, table: str) -> None:
    """Scramble the cells of one leaf of `table` itself, not of an index on it."""
    _damage_an_index_page(path, index=table)


@pytest.mark.integration
def test_a_table_whose_rows_cannot_be_read_is_named_and_nothing_moves(tmp_path: Path) -> None:
    path = tmp_path / "sift.sqlite3"
    _build(path)
    before = path.read_bytes()
    _scramble_a_leaf_of(path, "t")
    damaged_bytes = path.read_bytes()
    assert damaged_bytes != before
    with pytest.raises(db_repair.RepairFailed, match="The rows of t couldn't be read"):
        db_repair.repair_database(path, now=1_700_000_000)
    assert path.read_bytes() == damaged_bytes
    assert not list(path.parent.glob("damaged-*"))


@pytest.mark.integration
def test_every_kind_of_table_comes_through_and_a_full_text_index_is_built_again(
    tmp_path: Path,
) -> None:
    """A table without row ids, one numbering by AUTOINCREMENT, one with a computed column, a
    trigger, a view and a full-text table whose own index is damaged: all whole after a repair."""
    path = tmp_path / "sift.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA user_version=7;
        CREATE TABLE plain (k TEXT PRIMARY KEY, v INTEGER) WITHOUT ROWID;
        CREATE TABLE counted (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT);
        CREATE TABLE sized (id INTEGER PRIMARY KEY, a INTEGER, twice INTEGER AS (a * 2));
        CREATE TABLE said (id INTEGER PRIMARY KEY, what TEXT);
        CREATE TRIGGER said_counted AFTER INSERT ON counted BEGIN
          INSERT INTO said (what) VALUES (NEW.name);
        END;
        CREATE VIEW names AS SELECT name FROM counted;
        CREATE VIRTUAL TABLE words USING fts5(body, tokenize='trigram');
        """
    )
    connection.executemany("INSERT INTO plain VALUES (?, ?)", [(f"k{n:04}", n) for n in range(500)])
    connection.executemany(
        "INSERT INTO counted (name) VALUES (?)", [(f"n{n}",) for n in range(500)]
    )
    connection.execute("DELETE FROM counted WHERE id > 490")
    connection.executemany("INSERT INTO sized (a) VALUES (?)", [(n,) for n in range(500)])
    connection.executemany(
        "INSERT INTO words (body) VALUES (?)",
        [(f"a line of words number {n:05}",) for n in range(3000)],
    )
    connection.commit()
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()
    _damage_an_index_page(path, index="words_data")

    done = db_repair.repair_database(path, now=1_700_000_000)

    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 7
        assert connection.execute("SELECT count(*) FROM plain").fetchone()[0] == 500
        assert connection.execute("SELECT seq FROM sqlite_sequence").fetchone()[0] == 500
        assert connection.execute("SELECT sum(twice) FROM sized").fetchone()[0] == 2 * sum(
            range(500)
        )
        assert connection.execute("SELECT count(*) FROM names").fetchone()[0] == 490
        connection.execute("INSERT INTO counted (name) VALUES ('after')")
        assert (
            connection.execute("SELECT id FROM counted WHERE name = 'after'").fetchone()[0] == 501
        )
        assert (
            connection.execute("SELECT count(*) FROM said WHERE what = 'after'").fetchone()[0] == 1
        )
        found = connection.execute("SELECT count(*) FROM words WHERE words MATCH '02999'")
        assert found.fetchone()[0] == 1
        assert connection.execute(
            "INSERT INTO words (words) VALUES ('integrity-check')"
        ).rowcount in (-1, 0, 1)
    finally:
        connection.close()
    assert done.rows > 0


@pytest.mark.unit
def test_a_virtual_table_of_another_module_keeps_its_rows_through_its_shadow_tables(
    tmp_path: Path,
) -> None:
    """A virtual table that is not full-text (an R*Tree here, as a vector index elsewhere) is
    written back as its schema row alone; its rows come through in its shadow tables."""
    path = tmp_path / "sift.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        "PRAGMA journal_mode=WAL; CREATE VIRTUAL TABLE boxes USING rtree(id, x0, x1, y0, y1);"
    )
    connection.executemany(
        "INSERT INTO boxes VALUES (?, ?, ?, ?, ?)",
        [(n, n, n + 1.0, n, n + 1.0) for n in range(200)],
    )
    connection.commit()
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()

    db_repair.repair_database(path, now=1_700_000_000)

    connection = sqlite3.connect(path)
    try:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        rows = connection.execute("SELECT type, sql FROM sqlite_schema WHERE name = 'boxes'")
        assert rows.fetchall() == [
            ("table", "CREATE VIRTUAL TABLE boxes USING rtree(id, x0, x1, y0, y1)")
        ]
        found = connection.execute(
            "SELECT id FROM boxes WHERE x0 >= 150.0 AND x1 <= 152.0 ORDER BY id"
        ).fetchall()
        assert found == [(150,), (151,)]
        assert connection.execute("SELECT count(*) FROM boxes").fetchone()[0] == 200
    finally:
        connection.close()


@pytest.mark.unit
def test_a_file_with_no_log_is_repaired_too(tmp_path: Path) -> None:
    plain = tmp_path / "plain.sqlite3"
    _build(plain)
    connection = sqlite3.connect(plain)
    connection.execute("PRAGMA journal_mode=DELETE")
    connection.close()
    done = db_repair.repair_database(plain, now=1_700_000_000)
    assert [side.name for side in done.set_aside.iterdir()] == [plain.name]


@pytest.mark.unit
def test_a_table_that_cannot_be_counted_is_named(
    damaged: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(db_repair, "_COUNT_ONE", "SELECT count(*) FROM missing_{table}")
    assert db_repair.main([str(damaged)]) == 0
    assert "Not counted, because their module isn't loaded here: t" in capsys.readouterr().out


@pytest.mark.integration
async def test_a_repair_is_refused_with_nothing_damaged_or_no_room(damaged: Path) -> None:
    database = Database(damaged)
    await database.connect()
    try:
        sound = RepairRun(database, restart=lambda: False)
        with pytest.raises(
            RepairRefused, match=r"This library isn't damaged, so there's nothing to repair\."
        ):
            sound.start(by="admin")
        database.damage.found(source="test", detail="database disk image is malformed")
        cramped = RepairRun(database, restart=lambda: False, free_bytes=lambda: 0)
        room = f"needs {size_said(db_repair.room_needed(damaged))} of free disk space"
        with pytest.raises(RepairRefused, match=re.escape(room)):
            cramped.start(by="admin")
        assert cramped.state().state == "idle"
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_repair_in_flight_says_its_step_and_the_time_left(damaged: Path) -> None:
    database = Database(damaged)
    await database.connect()
    await asyncio.wait_for(database.checked(), timeout=EVENTUALLY_SECONDS)
    stopped: list[bool] = []
    restarted: list[bool] = []

    async def stop_work() -> None:
        stopped.append(True)

    def restart() -> bool:
        restarted.append(True)
        return True

    run = RepairRun(database, stop_work=stop_work, restart=restart)
    try:
        run.start(by="admin")
        run._reached("rebuilding")
        state = run.state()
        assert state.state == "running" and state.step == "rebuilding"
        assert state.seconds_left is not None and state.seconds_left >= 0
        await run.wait()
        assert run.state().state == "done"
        assert stopped == [True] and restarted == [True]
        assert not database.damage.writing_stopped
        await database.execute("CREATE TABLE after (id INTEGER PRIMARY KEY)")
    finally:
        await database.close()


@pytest.mark.integration
async def test_a_repair_that_fails_leaves_the_library_refusing_writes(
    damaged: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        db_repair, "_prove", lambda _copy, _rebuilt: ({}, ["row counts differ in t"])
    )
    database = Database(damaged)
    await database.connect()
    await asyncio.wait_for(database.checked(), timeout=EVENTUALLY_SECONDS)
    before = damaged.read_bytes()
    run = RepairRun(database, restart=lambda: False)
    await run.wait()
    try:
        run.start(by="admin")
        with pytest.raises(RepairRefused, match="already repairing"):
            run.start(by="admin")
        await run.wait()
        assert run.state().state == "failed"
        assert database.damage.writing_stopped, "refused immediately, not after a second check"
        with pytest.raises(LibraryDamaged):
            await database.execute("CREATE TABLE after (id INTEGER PRIMARY KEY)")
    finally:
        await database.close()
    assert damaged.read_bytes() == before


@pytest.mark.unit
def test_a_check_in_flight_is_interrupted(tmp_path: Path) -> None:
    check = QuickCheck(tmp_path / "any.sqlite3")
    reading = sqlite3.connect(":memory:")
    try:
        check._connection = reading
        check.stop()
    finally:
        reading.close()


@pytest.mark.unit
def test_the_repair_says_what_it_did(damaged: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert db_repair.main([str(damaged)]) == 0
    assert "3000 rows, the same as before" in capsys.readouterr().out
    assert db_repair.main([str(damaged.parent / "missing.sqlite3")]) == 1
    assert db_repair.main([]) == 2


@pytest.mark.unit
def test_an_engine_without_the_fix_is_said_at_start(monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[dict[str, object]] = []
    monkeypatch.setattr(db_engine.log, "error", lambda _event, **fields: said.append(fields))
    monkeypatch.setattr(db_engine, "running_version", lambda: (3, 51, 3))
    assert db_engine.say_the_engine() is True and said == []
    monkeypatch.setattr(db_engine, "running_version", lambda: (3, 50, 4))
    assert db_engine.say_the_engine() is False
    assert "3.50.4 has the write-ahead log reset bug" in str(said[0]["detail"])


@pytest.mark.unit
def test_the_running_engine_is_read_from_the_library_this_process_linked() -> None:
    assert db_engine.running_version() == tuple(sqlite3.sqlite_version_info[:3])


@pytest.mark.unit
def test_the_health_reading_says_whether_the_engine_has_the_fix() -> None:
    assert SqliteCapabilities("3.51.3", True, True).wal_reset_fixed
    assert not SqliteCapabilities("3.50.4", True, True).wal_reset_fixed
    assert not SqliteCapabilities("3.51", True, True).wal_reset_fixed


# --- the set-aside copy ---------------------------------------------------------------------------


def test_only_a_folder_a_repair_named_is_outlived_and_only_by_two_backups(tmp_path: Path) -> None:
    moment = 1_790_000_000.0
    outlived = tmp_path / db_repair.set_aside_name(moment)
    outlived.mkdir()
    once = tmp_path / db_repair.set_aside_name(moment + 10)
    once.mkdir()
    (tmp_path / db_repair.set_aside_name(moment - 1)).write_bytes(b"a file, not a folder")
    (tmp_path / "damaged-notes").mkdir()

    assert db_repair.outlived_set_asides(tmp_path, [moment + 1, moment + 20]) == [outlived]


def test_a_set_aside_name_says_its_moment_with_or_without_its_offset() -> None:
    moment = 1_790_000_000.0
    legacy = datetime.fromtimestamp(moment).strftime("damaged-%Y-%m-%d-%H%M%S")

    assert db_repair.set_aside_moment(db_repair.set_aside_name(moment)) == moment
    assert db_repair.set_aside_moment(legacy) == moment
    assert db_repair.set_aside_moment("repair-2026-12-20-064000") is None
