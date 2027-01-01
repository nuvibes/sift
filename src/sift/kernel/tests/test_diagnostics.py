# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import faulthandler
import gc
import json
import signal
import threading
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor

import pytest

from sift.kernel import diagnostics
from sift.kernel.db import DatabaseError
from sift.kernel.diagnostics import (
    LoopBacklogWatch,
    LoopWatchdog,
    ReadPoolWatch,
    SlowestWork,
    ThreadPoolWatch,
    WidestReads,
    boot_set_aside,
    every_stack,
    install_stack_dumper,
    where_is,
)
from sift.kernel.log import configure_logging
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS, until, until_here
from sift.testing.recorded_asyncio import RecordedAsyncio


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def a_watchdog(clock: Clock, *, stall: float = 15.0) -> LoopWatchdog:
    return LoopWatchdog(stall_seconds=stall, beat_seconds=0.01, clock=clock)


def test_a_loop_that_keeps_answering_is_never_reported() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    for _ in range(100):
        clock.now += 1.0
        watchdog.beat()
        assert watchdog.check() is False


def test_a_gap_shorter_than_the_threshold_is_not_a_stall() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now += 14.9

    assert watchdog.check() is False


def test_a_loop_that_stops_answering_is_reported() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now += 15.1

    assert watchdog.check() is True


def test_one_stall_is_reported_once_however_long_it_lasts() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now += 20.0
    assert watchdog.check() is True
    for _ in range(50):
        clock.now += 1.0
        assert watchdog.check() is False


def test_the_loop_coming_back_arms_it_again() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now += 20.0
    assert watchdog.check() is True

    clock.now += 1.0
    watchdog.beat()
    clock.now += 20.0

    assert watchdog.check() is True


def test_how_long_it_has_been_waiting_is_what_gets_reported() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now += 42.0

    assert watchdog.overdue() == pytest.approx(42.0)


async def test_the_running_loop_keeps_the_mark_moving(
    on_time: tuple[Clock, _OnlySleepsTakeTime],
) -> None:
    clock, sleeps = on_time
    watchdog = LoopWatchdog(stall_seconds=15.0, beat_seconds=0.25, clock=clock)
    watchdog.start()
    try:
        await until(lambda: len(sleeps.slept) > 3, "a few beats")
        assert watchdog.overdue() <= 0.25, "the mark is no older than one beat"
    finally:
        await watchdog.stop()


async def test_stopping_it_twice_is_harmless() -> None:
    watchdog = LoopWatchdog(beat_seconds=0.001)
    watchdog.start()

    await watchdog.stop()
    await watchdog.stop()


def test_a_stack_can_be_asked_for_from_outside() -> None:
    assert install_stack_dumper() is (hasattr(signal, "SIGUSR1"))


@pytest.mark.parametrize(
    ("filename", "said"),
    [
        ("C:\\Users\\someone\\app\\src\\sift\\kernel\\db.py", "kernel/db.py"),
        ("/home/someone/app/src/sift/slices/faces/queue.py", "slices/faces/queue.py"),
        ("C:\\Users\\someone\\Python\\Lib\\asyncio\\events.py", "asyncio/events.py"),
        ("/usr/lib/python3.13/threading.py", "python3.13/threading.py"),
    ],
)
def test_a_held_frame_names_its_file_without_the_machines_folders(filename: str, said: str) -> None:
    assert diagnostics._short(filename) == said


def test_an_unheld_loop_reports_no_lag() -> None:
    watchdog = LoopWatchdog()

    assert watchdog.record_lag(0.0) is False
    assert watchdog.worst_lag_seconds == 0.0
    assert watchdog.held_count == 0


def test_jitter_below_the_threshold_is_remembered_but_not_reported() -> None:
    watchdog = LoopWatchdog(lag_warn_seconds=0.25)

    assert watchdog.record_lag(0.1) is False
    assert watchdog.worst_lag_seconds == pytest.approx(0.1)
    assert watchdog.held_count == 0


def test_a_held_loop_is_reported() -> None:
    watchdog = LoopWatchdog(lag_warn_seconds=0.25)

    assert watchdog.record_lag(0.4) is True
    assert watchdog.worst_lag_seconds == pytest.approx(0.4)
    assert watchdog.held_count == 1


def test_the_worst_is_kept_rather_than_the_latest() -> None:
    watchdog = LoopWatchdog(lag_warn_seconds=0.25)

    watchdog.record_lag(0.9)
    watchdog.record_lag(0.05)

    assert watchdog.worst_lag_seconds == pytest.approx(0.9)


def test_repeated_holding_is_counted_but_not_logged_every_time() -> None:
    clock = Clock()
    watchdog = LoopWatchdog(lag_warn_seconds=0.25, lag_report_interval=30.0, clock=clock)

    assert watchdog.record_lag(0.4) is True
    clock.now += 1.0
    assert watchdog.record_lag(0.4) is False
    clock.now += 1.0
    assert watchdog.record_lag(0.4) is False

    assert watchdog.held_count == 3


def test_holding_again_after_the_interval_is_reported_again() -> None:
    clock = Clock()
    watchdog = LoopWatchdog(lag_warn_seconds=0.25, lag_report_interval=30.0, clock=clock)

    assert watchdog.record_lag(0.4) is True
    clock.now += 31.0
    assert watchdog.record_lag(0.4) is True


def test_the_lag_is_the_overshoot_and_not_the_whole_wait() -> None:
    assert LoopWatchdog.overshoot(elapsed=1.5, asked=1.0) == pytest.approx(0.5)


def test_a_wake_up_that_was_early_is_not_negative_lag() -> None:
    assert LoopWatchdog.overshoot(elapsed=0.99, asked=1.0) == 0.0


class _OnlySleepsTakeTime(RecordedAsyncio):
    def __init__(self, clock: Clock) -> None:
        super().__init__()
        self._clock = clock

    async def sleep[T](self, seconds: float, result: T = None) -> T:  # type: ignore[assignment]
        self.slept.append(seconds)
        self._clock.now += seconds
        return await asyncio.sleep(0, result)


@pytest.fixture
def on_time(monkeypatch: pytest.MonkeyPatch) -> tuple[Clock, _OnlySleepsTakeTime]:
    clock = Clock()
    sleeps = _OnlySleepsTakeTime(clock)
    monkeypatch.setattr(diagnostics, "asyncio", sleeps)
    return clock, sleeps


async def test_the_running_heartbeat_measures_its_own_lateness(
    on_time: tuple[Clock, _OnlySleepsTakeTime],
) -> None:
    clock, sleeps = on_time
    watchdog = LoopWatchdog(beat_seconds=0.25, lag_warn_seconds=5.0, clock=clock)
    watchdog.start()
    try:
        await until(lambda: len(sleeps.slept) > 3, "a few beats")
    finally:
        await watchdog.stop()

    assert watchdog.worst_lag_seconds == 0.0
    assert watchdog.held_count == 0


def test_a_pool_with_room_reports_no_wait() -> None:
    watch = ThreadPoolWatch()

    assert watch.record_wait(0.0) is False
    assert watch.worst_wait_seconds == 0.0
    assert watch.full_count == 0


def test_a_short_wait_is_remembered_but_not_reported() -> None:
    watch = ThreadPoolWatch(wait_warn_seconds=0.25)

    assert watch.record_wait(0.01) is False
    assert watch.worst_wait_seconds == pytest.approx(0.01)
    assert watch.full_count == 0


def test_a_full_pool_is_reported() -> None:
    watch = ThreadPoolWatch(wait_warn_seconds=0.25)

    assert watch.record_wait(0.4) is True
    assert watch.worst_wait_seconds == pytest.approx(0.4)
    assert watch.full_count == 1


def test_the_worst_wait_is_kept_rather_than_the_latest() -> None:
    watch = ThreadPoolWatch(wait_warn_seconds=0.25)

    watch.record_wait(0.9)
    watch.record_wait(0.001)

    assert watch.worst_wait_seconds == pytest.approx(0.9)


def test_a_pool_full_repeatedly_is_counted_but_not_logged_every_time() -> None:
    clock = Clock()
    watch = ThreadPoolWatch(wait_warn_seconds=0.25, report_interval=30.0, clock=clock)

    assert watch.record_wait(0.4) is True
    clock.now += 1.0
    assert watch.record_wait(0.4) is False
    clock.now += 31.0
    assert watch.record_wait(0.4) is True

    assert watch.full_count == 3


def test_the_wait_is_the_time_before_it_started_not_the_round_trip() -> None:
    assert ThreadPoolWatch.queued_for(submitted=10.0, began=10.75) == pytest.approx(0.75)


def test_a_clock_that_went_backwards_is_not_a_negative_wait() -> None:
    assert ThreadPoolWatch.queued_for(submitted=10.0, began=9.9) == 0.0


def test_nothing_is_waiting_when_no_probe_is_in_flight() -> None:
    assert ThreadPoolWatch().waiting_seconds == 0.0


async def test_a_pool_with_room_measures_no_wait(
    on_time: tuple[Clock, _OnlySleepsTakeTime],
) -> None:
    clock, sleeps = on_time
    watch = ThreadPoolWatch(probe_seconds=0.25, wait_warn_seconds=5.0, clock=clock)
    watch.start()
    try:
        await until(lambda: len(sleeps.slept) > 3, "a few probes")
    finally:
        await watch.stop()

    assert watch.worst_wait_seconds == 0.0
    assert watch.full_count == 0


async def test_a_full_pool_is_measured_end_to_end() -> None:
    loop = asyncio.get_running_loop()
    occupied = asyncio.Event()
    release = threading.Event()

    only_one = ThreadPoolExecutor(max_workers=1)
    loop.set_default_executor(only_one)

    def hold() -> None:
        loop.call_soon_threadsafe(occupied.set)
        release.wait(timeout=HELD_SECONDS)

    holding = loop.run_in_executor(only_one, hold)
    await occupied.wait()

    watch = ThreadPoolWatch(probe_seconds=0.01, wait_warn_seconds=0.05)
    watch.start()
    try:
        await until(lambda: watch.waiting_seconds > 0.05, "a probe stuck in the queue")
    finally:
        release.set()
        await holding
    try:
        await until(lambda: watch.full_count, "the stuck probe counted")
    finally:
        await watch.stop()

    assert watch.worst_wait_seconds > 0.05
    assert watch.waiting_seconds == 0.0


def test_the_work_report_ranks_by_total_rather_than_by_the_worst_run() -> None:
    work = SlowestWork()
    for _ in range(80):
        work.record("db.read", 100.0)
    work.record("sprite.render", 1000.0)

    ranked = work.worst()

    assert [row["stage"] for row in ranked] == ["db.read", "sprite.render"]
    assert ranked[0]["total_ms"] == 8000.0
    assert ranked[0]["worst_ms"] == 100.0
    assert ranked[0]["runs"] == 80


def test_a_new_window_forgets_what_was_costing_the_time_an_hour_ago() -> None:
    work = SlowestWork()
    work.record("db.read", 5.0)
    work.reset()

    assert work.worst() == []


def test_the_widest_read_ranks_by_ONE_read_rather_than_by_a_total() -> None:
    reads = WidestReads()
    for _ in range(400):
        reads.record("db.read", 50, "SELECT id FROM assets WHERE folder_id = ?")
    reads.record("db.read", 5000, "SELECT * FROM face_tracks")

    ranked = reads.widest()

    assert ranked[0]["read"] == "SELECT * FROM face_tracks"
    assert ranked[0]["widest_rows"] == 5000
    assert ranked[1]["total_rows"] == 20000, "the narrow one moved more rows and still ranks below"


def test_the_same_statement_lands_in_the_same_bucket_however_it_is_spaced() -> None:
    reads = WidestReads()
    reads.record("db.read", 10, "SELECT a\n  FROM b")
    reads.record("db.read", 20, "SELECT a FROM b")

    ranked = reads.widest()

    assert len(ranked) == 1
    assert ranked[0]["widest_rows"] == 20
    assert ranked[0]["runs"] == 2


def test_a_read_with_no_statement_is_still_counted_under_its_stage() -> None:
    reads = WidestReads()
    reads.record("db.sweep", 900, None)

    assert reads.widest() == [
        {"read": "db.sweep", "widest_rows": 900, "runs": 1, "total_rows": 900}
    ]


def test_a_stall_writes_a_line_and_a_stack(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    clock = Clock()
    watchdog = a_watchdog(clock)
    clock.now += 42.0

    watchdog.dump()

    written = capfd.readouterr()
    assert "loop.stalled" in written.out
    assert "Thread" in written.err or "File " in written.err


async def test_the_watching_thread_dumps_when_the_loop_stops_answering(
    capfd: pytest.CaptureFixture[str],
) -> None:
    configure_logging()

    class Stepping:
        now = 0.0

        def __call__(self) -> float:
            Stepping.now += 60.0
            return Stepping.now

    watchdog = LoopWatchdog(stall_seconds=0.5, beat_seconds=0.005, clock=Stepping())
    watchdog.start()
    said: list[str] = []

    def heard() -> bool:
        said.append(capfd.readouterr().out)
        return "loop.stalled" in "".join(said)

    try:
        await until(heard, "the stall said")
    finally:
        await watchdog.stop()


class Watched(LoopWatchdog):
    looks = 0
    dumps = 0

    def look(self) -> None:
        super().look()
        self.looks += 1

    def dump(self) -> None:
        super().dump()
        self.dumps += 1

    def looked_again(self) -> None:
        seen = self.looks
        until_here(lambda: self.looks > seen + 2, "the watching thread looked")


def a_request_that_never_yields(clock: Clock, watchdog: Watched) -> None:
    clock.now += 0.6
    until_here(lambda: watchdog.dumps, "the stall written out")


async def test_a_stall_line_names_the_loop_s_frame_and_every_thread(
    capfd: pytest.CaptureFixture[str], on_time: tuple[Clock, _OnlySleepsTakeTime]
) -> None:
    configure_logging()
    release = threading.Event()

    def a_worker_waiting() -> None:
        release.wait(HELD_SECONDS)

    worker = threading.Thread(target=a_worker_waiting, daemon=True)
    worker.start()
    clock, sleeps = on_time
    watchdog = Watched(stall_seconds=0.3, beat_seconds=0.02, look_seconds=0.01, clock=clock)
    watchdog.start()
    try:
        await until(lambda: sleeps.slept, "the heartbeat under way")
        a_request_that_never_yields(clock, watchdog)
    finally:
        await watchdog.stop()
        release.set()
        worker.join(EVENTUALLY_SECONDS)

    written = capfd.readouterr()
    stalled = [json.loads(line) for line in written.out.splitlines() if "loop.stalled" in line]
    assert len(stalled) == 1, written.out
    line = stalled[0]
    assert "a_request_that_never_yields" in line["at"], line
    assert "a_request_that_never_yields" in line["held_at"], line
    assert line["seconds"] >= 0.3
    assert any("a_worker_waiting" in one for one in line["threads"]), line
    assert not any("a_request_that_never_yields" in one for one in line["threads"]), line
    assert "gc_processor_seconds" in line
    assert "File " in written.err


def test_alike_threads_are_counted_together_and_the_skipped_left_out() -> None:
    parked = threading.Barrier(4)
    release = threading.Event()

    def parked_alike() -> None:
        parked.wait(EVENTUALLY_SECONDS)
        release.wait(HELD_SECONDS)

    threads = [threading.Thread(target=parked_alike, daemon=True) for _ in range(3)]
    for thread in threads:
        thread.start()
    parked.wait(EVENTUALLY_SECONDS)
    try:

        def together() -> list[str] | None:
            seen = every_stack({threading.get_ident()})
            alike = any(one.startswith("3 x ") and "parked_alike" in one for one in seen)
            return seen if alike else None

        stacks = until_here(together, "three threads parked alike, read as one")
    finally:
        release.set()
        for thread in threads:
            thread.join(EVENTUALLY_SECONDS)

    alike = [one for one in stacks if "parked_alike" in one]
    assert len(alike) == 1 and alike[0].startswith("3 x "), stacks
    assert not any("test_alike_threads" in one for one in stacks), stacks


def test_a_collection_s_processor_time_is_set_beside_its_time() -> None:
    clock = Clock()
    processor = Clock()
    watchdog = LoopWatchdog(clock=clock, thread_clock=processor)

    clock.now, processor.now = 10.0, 1.0
    watchdog.collected("start", {"generation": 2})
    clock.now, processor.now = 12.0, 1.5
    watchdog.collected("stop", {"generation": 2})

    assert watchdog.collection_cost(10.0, 12.0) == (2.0, 2, 0.5)
    assert watchdog.collection_cost(11.0, 13.0) == (1.0, 2, 0.25)
    assert watchdog.collection_during(11.0, 13.0) == (1.0, 2)
    assert watchdog.collection_cost(12.0, 13.0) is None


async def test_a_held_loop_says_so_from_its_own_heartbeat(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()

    class Stepping:
        now = 0.0

        def __call__(self) -> float:
            Stepping.now += 5.0
            return Stepping.now

    watchdog = LoopWatchdog(stall_seconds=10_000.0, beat_seconds=0.005, clock=Stepping())
    watchdog.start()
    try:
        await until(lambda: watchdog.held_count, "a late beat")
    finally:
        await watchdog.stop()

    assert "loop.held" in capsys.readouterr().out
    assert watchdog.held_count >= 1


def test_where_a_thread_is_names_the_function_it_is_in() -> None:
    parked = threading.Event()
    release = threading.Event()

    def parked_here() -> None:
        parked.set()
        release.wait(HELD_SECONDS)

    thread = threading.Thread(target=parked_here, daemon=True)
    thread.start()
    assert parked.wait(EVENTUALLY_SECONDS)
    try:
        where = where_is(thread.ident or 0)
    finally:
        release.set()
        thread.join(EVENTUALLY_SECONDS)

    assert where is not None and where.startswith("kernel/tests/test_diagnostics.py:"), where
    assert "parked_here" in where, where
    assert ":/" not in where and "\\" not in where, where


def test_a_thread_that_is_not_there_is_nowhere() -> None:
    assert where_is(-1) is None


async def test_a_held_loop_s_line_says_where_it_was_held(
    capsys: pytest.CaptureFixture[str], on_time: tuple[Clock, _OnlySleepsTakeTime]
) -> None:
    configure_logging()
    clock, sleeps = on_time
    watchdog = Watched(
        stall_seconds=10_000.0,
        beat_seconds=0.02,
        lag_warn_seconds=0.05,
        look_seconds=0.005,
        clock=clock,
    )

    def holds_the_loop() -> None:
        clock.now += 0.4
        watchdog.looked_again()

    watchdog.start()
    try:
        await until(lambda: sleeps.slept, "the heartbeat under way")
        holds_the_loop()
        await until(lambda: watchdog.held_count, "the hold counted")
    finally:
        await watchdog.stop()

    held = [line for line in capsys.readouterr().out.splitlines() if "loop.held" in line]
    assert any("holds_the_loop" in line for line in held), held


async def test_a_hold_is_looked_up_once_and_a_loop_on_time_never(
    monkeypatch: pytest.MonkeyPatch, on_time: tuple[Clock, _OnlySleepsTakeTime]
) -> None:
    clock, sleeps = on_time
    looked: list[int] = []
    written = [0]

    class SlowToWrite:
        def warning(self, *_args: object, **_said: object) -> None:
            clock.now += 0.5
            watchdog.looked_again()
            written[0] += 1

    monkeypatch.setattr("sift.kernel.diagnostics.log", SlowToWrite())

    def where(thread_id: int) -> str | None:
        looked.append(thread_id)
        return "somewhere"

    def holds_the_loop() -> None:
        clock.now += 2.5
        watchdog.looked_again()

    watchdog = Watched(
        stall_seconds=10_000.0,
        beat_seconds=0.02,
        lag_warn_seconds=1.0,
        lag_report_interval=0.0,
        look_seconds=0.005,
        where=where,
        clock=clock,
    )
    watchdog.start()
    try:
        await until(lambda: sleeps.slept and watchdog.looks > 3, "a few looks at a loop on time")
        assert looked == [], "a loop that kept its beat was read"
        holds_the_loop()
        await until(lambda: written[0] == 1, "the first hold's line")
        assert looked == [threading.get_ident()], looked
        holds_the_loop()
        await until(lambda: written[0] == 2, "the second hold's line")
        assert len(looked) == 2, looked
    finally:
        await watchdog.stop()


def test_a_hold_just_over_the_warning_is_named_though_it_ends_between_two_looks() -> None:
    clock = Clock()
    looked: list[float] = []

    def where(_thread_id: int) -> str | None:
        looked.append(clock.now)
        return "library/scan.py:12 walk"

    watchdog = LoopWatchdog(beat_seconds=1.0, lag_warn_seconds=0.25, clock=clock, where=where)
    watchdog._loop_thread = threading.get_ident()
    watchdog.beat()
    for tick in range(6):
        clock.now = 1.04 + tick * 0.05
        watchdog.look()

    assert looked == [pytest.approx(1.14)], looked
    assert watchdog.record_lag(0.286) is True
    assert watchdog.held_where() == "library/scan.py:12 walk"


async def test_a_hold_under_the_warning_writes_nothing_and_its_look_is_dropped(
    capsys: pytest.CaptureFixture[str], on_time: tuple[Clock, _OnlySleepsTakeTime]
) -> None:
    configure_logging()
    clock, sleeps = on_time
    watchdog = Watched(
        stall_seconds=10_000.0,
        beat_seconds=0.02,
        lag_warn_seconds=0.3,
        look_seconds=0.005,
        clock=clock,
    )

    def under_the_warning() -> None:
        clock.now += 0.2
        watchdog.looked_again()

    def over_the_warning() -> None:
        clock.now += 0.5
        watchdog.looked_again()

    watchdog.start()
    try:
        await until(lambda: sleeps.slept, "the heartbeat under way")
        under_the_warning()
        await until(lambda: watchdog.worst_lag_seconds > 0.1, "the first hold measured")
        assert "loop.held" not in capsys.readouterr().out
        over_the_warning()
        await until(lambda: watchdog.held_count, "the second hold counted")
    finally:
        await watchdog.stop()

    held = [line for line in capsys.readouterr().out.splitlines() if "loop.held" in line]
    assert len(held) == 1, held
    assert "over_the_warning" in held[0], held
    assert "under_the_warning" not in held[0], held


def test_a_collection_is_set_beside_the_moments_it_overlapped() -> None:
    clock = Clock()
    watchdog = a_watchdog(clock)

    clock.now = 10.0
    watchdog.collected("start", {"generation": 2})
    clock.now = 10.4
    watchdog.collected("stop", {"generation": 2, "collected": 0, "uncollectable": 0})
    clock.now = 10.5
    watchdog.collected("start", {"generation": 0})
    clock.now = 10.52
    watchdog.collected("stop", {"generation": 0, "collected": 0, "uncollectable": 0})

    seconds, generation = watchdog.collection_during(10.1, 11.0) or (0.0, -1)
    assert seconds == pytest.approx(0.32)
    assert generation == 2
    assert watchdog.collection_during(9.0, 10.0) is None
    assert watchdog.collection_during(10.6, 12.0) is None
    watchdog.collected("stop", {"generation": 1})
    watchdog.collected("other", {})
    assert watchdog.collection_during(10.6, 12.0) is None


async def test_a_collection_that_overlaps_a_hold_is_said_on_its_line(
    capsys: pytest.CaptureFixture[str], on_time: tuple[Clock, _OnlySleepsTakeTime]
) -> None:
    configure_logging()
    clock, sleeps = on_time
    watchdog = LoopWatchdog(
        stall_seconds=10_000.0,
        beat_seconds=0.02,
        lag_warn_seconds=0.1,
        look_seconds=0.005,
        clock=clock,
    )

    def a_long_collection() -> None:
        watchdog.collected("start", {"generation": 2})
        clock.now += 0.3
        watchdog.collected("stop", {"generation": 2, "collected": 0, "uncollectable": 0})

    watchdog.start()
    try:
        await until(lambda: sleeps.slept, "the heartbeat under way")
        a_long_collection()
        await until(lambda: watchdog.held_count, "the hold counted")
        assert watchdog.collected in gc.callbacks
        watchdog._collections.clear()
        gc.collect(0)
        assert watchdog._collections, "the interpreter's own collection was not heard"
    finally:
        await watchdog.stop()
    assert watchdog.collected not in gc.callbacks

    held = [line for line in capsys.readouterr().out.splitlines() if "loop.held" in line]
    assert len(held) == 1, held
    line = json.loads(held[0])
    assert line["gc_generation"] == 2, line
    assert line["gc_seconds"] > 0.1, line


async def test_a_thread_pool_watch_that_never_started_stops_without_complaint() -> None:
    await ThreadPoolWatch().stop()


def test_the_stack_dumper_asks_for_every_thread_and_takes_the_signal_outright(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: dict[str, object] = {}

    monkeypatch.setattr(signal, "SIGUSR1", 10, raising=False)
    monkeypatch.setattr(
        faulthandler,
        "register",
        lambda number, **kwargs: asked.update({"number": number, **kwargs}),
        raising=False,
    )

    assert install_stack_dumper() is True
    assert asked["number"] == 10
    assert asked["all_threads"] is True
    assert asked["chain"] is False


def test_the_stack_dumper_answers_for_the_site_it_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(signal, "SIGUSR1", raising=False)

    assert install_stack_dumper() is False


class _Pool:
    def __init__(self, clock: Clock, *, costs: float = 0.0) -> None:
        self._clock = clock
        self._costs = costs
        self.borrowed = 0

    def borrow(self) -> contextlib.AbstractAsyncContextManager[object]:
        return self._held()

    @contextlib.asynccontextmanager
    async def _held(self) -> AsyncIterator[object]:
        self.borrowed += 1
        self._clock.now += self._costs
        yield object()


def test_a_pool_with_a_connection_free_reports_no_wait() -> None:
    watch = ReadPoolWatch(_Pool(Clock()).borrow)

    assert watch.record_wait(0.0) is False
    assert watch.worst_wait_seconds == 0.0
    assert watch.full_count == 0


def test_a_short_queue_is_remembered_but_not_reported() -> None:
    watch = ReadPoolWatch(_Pool(Clock()).borrow, wait_warn_seconds=0.25)

    assert watch.record_wait(0.05) is False
    assert watch.worst_wait_seconds == pytest.approx(0.05)
    assert watch.full_count == 0


def test_a_pool_with_nothing_free_is_reported() -> None:
    watch = ReadPoolWatch(_Pool(Clock()).borrow, wait_warn_seconds=0.25)

    assert watch.record_wait(1.5) is True
    assert watch.worst_wait_seconds == pytest.approx(1.5)
    assert watch.full_count == 1


def test_the_worst_queue_is_kept_rather_than_the_latest() -> None:
    watch = ReadPoolWatch(_Pool(Clock()).borrow, wait_warn_seconds=0.25)
    watch.record_wait(4.0)

    watch.record_wait(0.01)

    assert watch.worst_wait_seconds == pytest.approx(4.0)


def test_a_read_pool_full_repeatedly_is_counted_but_not_logged_every_time() -> None:
    clock = Clock()
    watch = ReadPoolWatch(
        _Pool(clock).borrow, wait_warn_seconds=0.25, report_interval=60.0, clock=clock
    )

    assert watch.record_wait(1.0) is True
    for _ in range(10):
        clock.now += 1.0
        assert watch.record_wait(1.0) is False
    assert watch.full_count == 11

    clock.now += 120.0
    assert watch.record_wait(1.0) is True


def test_nothing_is_queued_when_no_probe_is_in_flight() -> None:
    assert ReadPoolWatch(_Pool(Clock()).borrow).waiting_seconds == 0.0


def test_which_pass_is_holding_the_lane_is_asked_rather_than_remembered() -> None:
    watch = ReadPoolWatch(_Pool(Clock()).borrow, holding=lambda: "folder sweep")

    assert watch.holding == "folder sweep"


async def test_a_borrow_that_waits_is_measured_while_it_is_still_waiting() -> None:
    let_go = asyncio.Event()

    @contextlib.asynccontextmanager
    async def slow() -> AsyncIterator[object]:
        await let_go.wait()
        yield object()

    watch = ReadPoolWatch(slow, probe_seconds=0.01, wait_warn_seconds=0.02)
    watch.start()
    try:
        await until(lambda: watch.waiting_seconds > 0.02, "a probe stuck in the queue reported")
        let_go.set()
        await until(lambda: watch.full_count, "the stuck probe counted")
    finally:
        await watch.stop()

    assert watch.worst_wait_seconds > 0.0
    assert watch.full_count >= 1
    assert watch.waiting_seconds == 0.0


async def test_a_read_pool_watch_that_never_started_stops_without_complaint() -> None:
    await ReadPoolWatch(_Pool(Clock()).borrow).stop()


async def test_a_closed_database_skips_a_probe_and_the_watch_keeps_watching() -> None:
    closed = True
    refused = borrowed = 0

    @contextlib.asynccontextmanager
    async def borrow() -> AsyncIterator[object]:
        nonlocal borrowed, refused
        if closed:
            refused += 1
            raise DatabaseError("the database is not open: call connect() first")
        borrowed += 1
        yield object()

    watch = ReadPoolWatch(borrow, probe_seconds=0.01)
    watch.start()
    try:
        await until(lambda: refused, "a probe that found the database closed")
        closed = False
        await until(lambda: borrowed, "a probe after the one refused")
    finally:
        await watch.stop()


def test_a_queue_that_drains_immediately_is_not_reported() -> None:
    watch = LoopBacklogWatch()

    assert watch.record(0.0) is False
    assert watch.worst_seconds == 0.0
    assert watch.latest_seconds == 0.0
    assert watch.over_count == 0


def test_a_backlogged_queue_is_reported() -> None:
    watch = LoopBacklogWatch(warn_seconds=0.25)

    assert watch.record(1.5) is True
    assert watch.worst_seconds == pytest.approx(1.5)
    assert watch.latest_seconds == pytest.approx(1.5)
    assert watch.over_count == 1


def test_the_screen_shows_the_latest_and_the_record_keeps_the_worst() -> None:
    watch = LoopBacklogWatch(warn_seconds=0.25)
    watch.record(4.0)

    watch.record(0.01)

    assert watch.worst_seconds == pytest.approx(4.0)
    assert watch.latest_seconds == pytest.approx(0.01)


def test_a_queue_that_stays_backlogged_is_counted_but_not_logged_every_time() -> None:
    clock = Clock()
    watch = LoopBacklogWatch(warn_seconds=0.25, report_interval=60.0, clock=clock)

    assert watch.record(1.0) is True
    for _ in range(10):
        clock.now += 1.0
        assert watch.record(1.0) is False
    assert watch.over_count == 11

    clock.now += 120.0
    assert watch.record(1.0) is True


async def test_a_running_backlog_watch_measures_only_its_yield(
    on_time: tuple[Clock, _OnlySleepsTakeTime],
) -> None:
    clock, sleeps = on_time
    watch = LoopBacklogWatch(probe_seconds=0.25, warn_seconds=5.0, clock=clock)
    watch.start()
    watch.start()
    try:
        await until(lambda: len(sleeps.slept) > 6, "a few probes and their yields")
    finally:
        await watch.stop()

    assert watch.worst_seconds == 0.0
    assert watch.over_count == 0


async def test_a_backlogged_loop_says_so(capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    watch = LoopBacklogWatch(probe_seconds=0.005, warn_seconds=0.0)
    watch.start()
    try:
        await until(lambda: watch.over_count, "a yield measured")
    finally:
        await watch.stop()

    assert "loop.backlogged" in capfd.readouterr().out
    assert watch.over_count >= 1


async def test_a_backlog_watch_that_never_started_stops_without_complaint() -> None:
    await LoopBacklogWatch().stop()


def test_a_new_window_forgets_how_wide_the_reads_were() -> None:
    reads = WidestReads()
    reads.record("db.read", 4267, "SELECT id FROM assets")
    assert reads.widest() != []

    reads.reset()

    assert reads.widest() == []


def test_what_start_up_built_is_set_aside_and_given_back() -> None:
    built = [[n] for n in range(1000)]
    with boot_set_aside():
        aside = gc.get_freeze_count()
        assert aside >= len(built)
        assert not any(one is built for one in gc.get_objects())
    assert gc.get_freeze_count() == 0
    assert any(one is built for one in gc.get_objects())


def test_a_process_that_dies_in_native_code_leaves_every_threads_stack() -> None:
    import subprocess
    import sys

    crash = (
        "import ctypes, faulthandler, sys, threading, time\n"
        "import sift.kernel.crash_record\n"
        "if sys.platform == 'win32':\n"
        "    ctypes.windll.kernel32.SetErrorMode(0x0002)\n"
        "threading.Thread(target=time.sleep, args=(30,), name='beside', daemon=True).start()\n"
        "def loading_a_native_library():\n"
        "    faulthandler._read_null()\n"
        "loading_a_native_library()\n"
    )
    died = subprocess.run(
        [sys.executable, "-I", "-c", crash],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )

    assert died.returncode != 0
    assert "in loading_a_native_library" in died.stderr
    assert died.stderr.count("most recent call first") >= 2


@pytest.mark.parametrize("module", ["main.py", "kernel/ml/worker.py"])
def test_the_recorder_is_switched_on_before_anything_else_is_imported(module: str) -> None:
    import ast
    from pathlib import Path

    import sift

    source = (Path(sift.__file__).parent / module).read_text(encoding="utf-8")
    imports = [
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.Import)
        or (isinstance(node, ast.ImportFrom) and node.module != "__future__")
    ]

    first = imports[0]
    assert isinstance(first, ast.ImportFrom) and first.module == "sift.kernel"
    assert [alias.name for alias in first.names] == ["crash_record"]
    from sift.kernel import crash_record  # noqa: F401

    assert faulthandler.is_enabled()
