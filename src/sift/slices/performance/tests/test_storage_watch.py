# SPDX-License-Identifier: AGPL-3.0-or-later
"""A storage measured by its own contention, given up on quickly when something else reads it, and\ntried again with the queue to itself once nothing else does."""

from __future__ import annotations

import asyncio
import importlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import sift.slices.settings_hub.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import device_load, lanes
from sift.kernel.jobs import JobQueue, JobState, register_handler, registered_handlers
from sift.slices.performance import choosing, selftest, selftest_reads, storage_watch, uncached
from sift.slices.performance.benchmark import (
    BENCHMARK,
    MEASURING_STORAGE,
    ON,
    STORAGE,
    FirstBenchmark,
    WhenQuiet,
    storage_id,
)
from sift.slices.performance.rates import MachineRates
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest import StorageCurve, StorageLevel, StorageQuiet
from sift.slices.performance.storage_watch import RETRY_SECONDS, StorageWatch
from sift.slices.performance.tests.test_runner import a_machine, a_measurement, a_runner, a_store
from sift.slices.performance.tests.test_selftest import Reader
from sift.testing.eventually import EVENTUALLY_SECONDS

router_module = importlib.import_module("sift.slices.performance.router")

NEW_SHARE = selftest.StorageToMeasure(
    storage="\\\\nas\\c\\", label="Clips", remote=True, roots=(Path("."),)
)

#: What the new share reads at, sure: two readers serve it best.
LEVELS = (
    StorageLevel(at_once=1, seconds=2.0, bytes_read=20 << 20, seeks=12),
    StorageLevel(at_once=2, seconds=2.0, bytes_read=60 << 20, seeks=24),
    StorageLevel(at_once=4, seconds=4.0, bytes_read=60 << 20, seeks=48),
)


class Loaded:
    """Other programs keep the CPU over its line the whole time: test runs, a game, an encode."""

    def busy(self) -> list[str]:
        return ["processor"]


def a_disk(storage: str = "s") -> selftest.StorageToMeasure:
    return selftest.StorageToMeasure(storage=storage, label="Clips", remote=False, roots=())


# --- the storage's own contention ----------------------------------------------------------------


async def test_a_storage_is_measured_while_other_programs_keep_the_cpu_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CPU is not the storage: a drive nothing else reads is measured however busy the CPU."""
    monkeypatch.setattr(device_load.READER, "latest", Loaded())
    monkeypatch.setattr(device_load.READER, "busy", True)
    reader = Reader({1: 40.0, 2: 75.0, 4: 30.0, 8: 10.0, 16: 5.0})

    curve = await selftest.measure_storage(
        a_disk(), read_level=reader, files=[Path(f"f{i}") for i in range(40)]
    )

    assert curve.failed is None and curve.best is not None, curve.why
    assert curve.chosen == 2 and curve.sure
    assert not any(one.busy for one in curve.levels), "no reading thrown away for the CPU"


async def test_a_drive_s_own_counters_never_count_the_measurement_against_itself(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every byte a reading takes moves the drive's counters: those are the measurement's own."""
    moved = [0]
    reader = Reader({1: 40.0, 2: 75.0, 4: 30.0, 8: 10.0, 16: 5.0})

    async def counted(files: list[Path], **kwargs: Any) -> StorageLevel:
        level = await reader(files, **kwargs)
        moved[0] += level.bytes_read
        return level

    monkeypatch.setattr(uncached, "moved", lambda _storage: moved[0])
    curve = await selftest.measure_storage(
        a_disk("E:\\"), read_level=counted, files=[Path(f"f{i}") for i in range(40)]
    )

    assert curve.best is not None and curve.sure, curve.why
    assert not any(one.busy for one in curve.levels)


class Disk:
    """A drive's counters and Sift's own lane on it, moved by hand."""

    def __init__(self, *, counted: bool = True) -> None:
        self.moved = 0
        self.counted = counted
        self.active = 0
        self.by_sift = 0
        self.now = 100.0

    def counters(self, _storage: str) -> int | None:
        return self.moved if self.counted else None

    def lane(self, _storage: str) -> tuple[int, int]:
        return self.active, self.by_sift

    def judge(self) -> StorageQuiet:
        return StorageQuiet("E:\\", moved=self.counters, ours=self.lane, clock=lambda: self.now)


def test_a_drive_is_busy_only_while_something_besides_the_measurement_reads_it() -> None:
    disk = Disk()
    quiet = disk.judge()
    disk.now += 2
    disk.moved += 500_000
    assert not quiet(), "a trickle under the floor is quiet"

    disk.now += 2
    disk.moved += 400_000_000
    quiet.took(400_000_000)
    assert not quiet(), "the measurement's own bytes are its own"

    disk.now += 2
    disk.moved += 400_000_000 + 30_000_000
    quiet.took(400_000_000)
    assert quiet(), "another app's 15 MB/s beside it is not"

    disk.now += 0.01
    disk.moved += 300_000
    assert not quiet(), "two asks a moment apart never read a file's opening as traffic"


def test_sift_s_own_readers_make_a_share_busy_and_its_other_clients_are_left_to_the_spread() -> (
    None
):
    share = Disk(counted=False)
    quiet = share.judge()
    share.now += 5
    assert not quiet(), "nothing of this device reads it"

    share.active = 2
    share.now += 5
    assert quiet(), "a scan holds places on it"

    share.active = 0
    share.by_sift += 50_000_000
    share.now += 5
    assert quiet(), "a scan read 10 MB/s from it since"


def test_sift_s_own_readers_are_read_off_its_lanes(monkeypatch: pytest.MonkeyPatch) -> None:
    class Lanes:
        def readings(self) -> dict[str, dict[str, object]]:
            return {"E:\\": {"active": 3, "bytes_read": 7}}

    monkeypatch.setattr(lanes, "installed", Lanes)
    assert selftest_reads.sift_reading("E:\\") == (3, 7)
    assert selftest_reads.sift_reading("F:\\") == (0, 0)
    monkeypatch.setattr(lanes, "installed", lambda: None)
    assert selftest_reads.sift_reading("E:\\") == (0, 0)


def test_a_drive_s_counters_are_read_and_a_share_has_none(tmp_path: Path) -> None:
    """The real counters of the drive the test's folder is on, read twice: no file is read."""
    drive = tmp_path.drive + "\\"
    first = uncached.moved(drive)
    assert first is not None and first >= 0
    assert (uncached.moved(drive) or 0) >= first
    assert uncached.moved("\\\\nas\\c\\") is None
    assert uncached.moved("s") is None
    assert uncached.moved("1:\\") is None


# --- Sift's own readers paused, and a bound on anything else ------------------------------------


def test_with_sift_s_readers_paused_they_never_make_a_storage_busy() -> None:
    """A run of one storage pauses Sift's own work: what is left of it is not somebody else."""
    disk = Disk()
    quiet = StorageQuiet(
        "E:\\", moved=disk.counters, ours=disk.lane, count_ours=False, clock=lambda: disk.now
    )
    disk.active = 2
    disk.by_sift += 50_000_000
    disk.moved += 50_000_000
    disk.now += 5
    assert not quiet(), "Sift's own bytes come off the drive's counters"

    disk.moved += 50_000_000
    disk.now += 5
    assert quiet(), "another app's 10 MB/s still shows"


def test_a_storage_read_by_something_else_gives_up_after_its_bound_and_not_before() -> None:
    disk = Disk()
    quiet = StorageQuiet(
        "E:\\", moved=disk.counters, ours=disk.lane, give_up=20.0, clock=lambda: disk.now
    )
    for _ in range(4):
        disk.moved += 100_000_000
        disk.now += 5
        assert quiet()
    assert quiet.busy_seconds == 15.0, "the first busy answer starts the count"
    disk.now += 4
    assert not quiet(), "a quiet answer adds nothing"
    disk.moved += 100_000_000
    disk.now += 5
    with pytest.raises(selftest_reads.ReadByOthers):
        quiet()


async def test_a_measurement_read_by_something_else_ends_at_the_bound() -> None:
    """No two-minute hold: the readings stop once it has been read by others for the bound."""
    ticks = [0.0]
    counter = [0]

    def moved(_storage: str) -> int:
        counter[0] += 100_000_000
        return counter[0]

    async def sleep(seconds: float) -> None:
        ticks[0] += seconds

    quiet = StorageQuiet("E:\\", moved=moved, give_up=20.0, clock=lambda: ticks[0])
    reader = Reader({1: 40.0, 2: 75.0, 4: 30.0, 8: 10.0, 16: 5.0})
    with pytest.raises(selftest_reads.ReadByOthers):
        await selftest.measure_storage(
            a_disk("E:\\"),
            read_level=reader,
            files=[Path(f"f{i}") for i in range(40)],
            quiet=quiet,
            clock=lambda: ticks[0],
            sleep=sleep,
        )
    assert 20.0 <= ticks[0] <= 25.0, ticks[0]


async def test_the_runner_ends_a_storage_read_by_something_else_unmeasured_and_keeps_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    judged: list[StorageQuiet] = []

    async def read_by_others(_one: object, *, quiet: StorageQuiet) -> StorageCurve:
        judged.append(quiet)
        raise selftest_reads.ReadByOthers

    monkeypatch.setattr(selftest, "measure_storage", read_by_others)
    store = await a_store(tmp_path)
    await store.save(MachineRates.from_measurement(a_machine().profile, a_measurement(), now=5))
    runner = a_runner(tmp_path, store, on=(NEW_SHARE,))

    curve = await runner.measure_storage(NEW_SHARE.storage)

    assert curve is not None and curve.best is None and curve.why == choosing.BUSY
    rates = await runner.rates()
    assert rates is not None and NEW_SHARE.storage not in rates.storages
    assert not judged[0]._count_ours and judged[0]._give_up == selftest.GIVE_UP_SECONDS
    assert not runner.state.running


# --- tried again with the queue to itself --------------------------------------------------------


class Quiet:
    """Each storage's judge, answered by hand."""

    def __init__(self) -> None:
        self.busy: set[str] = set()

    def __call__(self, storage: str) -> Any:
        return lambda: storage in self.busy


async def _nothing(_context: object) -> None:
    return None


async def a_watch(
    tmp_path: Path,
    job_queue: JobQueue,
    *,
    measured: bool = True,
) -> tuple[StorageWatch, SelfTestRunner, Quiet, list[float], FirstBenchmark]:
    if BENCHMARK not in registered_handlers():
        register_handler(BENCHMARK, _nothing, name="Benchmarking")
    store = await a_store(tmp_path)
    if measured:
        await store.save(MachineRates.from_measurement(a_machine().profile, a_measurement(), now=5))
    runner = a_runner(tmp_path, store, on=(NEW_SHARE,))
    quiet, clock, first = Quiet(), [1000.0], FirstBenchmark()
    watch = StorageWatch(
        runner=runner, queue=job_queue, first=first, clock=lambda: clock[0], quiet=quiet
    )
    return watch, runner, quiet, clock, first


async def _asked(job_queue: JobQueue) -> list[dict[str, Any]]:
    return [job.payload for job in (await job_queue.list(job_type=BENCHMARK)).jobs]


async def _ended(job_queue: JobQueue) -> None:
    for job in (await job_queue.list(job_type=BENCHMARK)).jobs:
        if job.state is JobState.QUEUED:
            await job_queue.cancel(job.id, why="ended")


UNSURE = StorageCurve(NEW_SHARE.storage, "Clips", True, chosen=2, why=choosing.BUSY, sure=False)


async def test_a_new_storage_is_asked_for_once_quiet_as_a_run_with_the_queue_to_itself(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    watch, runner, quiet, _clock, first = await a_watch(tmp_path, job_queue)

    await watch.look()
    assert await _asked(job_queue) == [], "its first look only starts the span the next judges"
    assert runner.unmeasured == {NEW_SHARE.storage: storage_watch.WAITING}
    quiet.busy.add(NEW_SHARE.storage)
    await watch.look()
    assert await _asked(job_queue) == [], "never while something else reads it"

    quiet.busy.clear()
    await watch.look()

    assert await _asked(job_queue) == [{STORAGE: True, ON: storage_id(NEW_SHARE.storage)}], (
        "the run of it alone, named without its path"
    )
    assert first.run is not None and (first.run.state, first.run.holds) == ("waiting", False)
    assert first.run.said == MEASURING_STORAGE
    await watch.look()
    assert len(await _asked(job_queue)) == 1, "one at a time"


async def test_a_try_that_could_not_measure_backs_off_and_after_the_last_says_run_it(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    watch, runner, _quiet, clock, _first = await a_watch(tmp_path, job_queue)
    await watch.look()

    for wait in RETRY_SECONDS:
        await watch.look()
        tried = len(await _asked(job_queue))
        await _ended(job_queue)
        said = watch.missed(NEW_SHARE.storage, UNSURE)
        assert said == f"{storage_watch.READ_BY_OTHERS}. {storage_watch.TRIES_AGAIN}"
        assert runner.unmeasured[NEW_SHARE.storage] == said
        clock[0] += wait - 1
        await watch.look()
        assert len(await _asked(job_queue)) == tried, "not before its wait"
        clock[0] += 1
    await watch.look()
    await _ended(job_queue)

    assert len(await _asked(job_queue)) == len(RETRY_SECONDS) + 1
    said = watch.missed(NEW_SHARE.storage, UNSURE)
    assert said == f"{storage_watch.READ_BY_OTHERS}. {storage_watch.RUN_IT}"
    clock[0] += 10 * max(RETRY_SECONDS)
    await watch.look()
    assert len(await _asked(job_queue)) == len(RETRY_SECONDS) + 1, "bounded: none after the last"


async def test_a_run_that_ended_without_a_word_is_not_asked_for_again_at_once(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    watch, _runner, _quiet, clock, _first = await a_watch(tmp_path, job_queue)
    await watch.look()
    await watch.look()
    await _ended(job_queue)

    await watch.look()
    assert len(await _asked(job_queue)) == 1, "a quiet moment is waited for, not every look"
    clock[0] += RETRY_SECONDS[0]
    await watch.look()
    assert len(await _asked(job_queue)) == 2


async def test_nothing_is_asked_for_on_a_device_never_measured_or_beside_a_run(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    never, _runner, _q, _c, _f = await a_watch(tmp_path / "a", job_queue, measured=False)
    for _ in range(3):
        await never.look()
    assert await _asked(job_queue) == [], "the first folder's whole run measures every storage"

    watch, runner, _quiet, _clock, _first = await a_watch(tmp_path / "b", job_queue)
    await watch.look()
    runner.state.running = True
    await watch.look()
    assert await _asked(job_queue) == [], "never beside a whole run going"
    runner.state.running = False
    await job_queue.enqueue(BENCHMARK, {"pressed": True})
    await watch.look()
    assert await _asked(job_queue) == [{"pressed": True}], "nor beside one waiting to"


async def test_a_storage_gone_from_the_library_is_forgotten(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    watch, runner, _quiet, _clock, _first = await a_watch(tmp_path, job_queue)
    runner.unmeasured["\\\\nas\\gone\\"] = storage_watch.WAITING
    await watch.look()
    assert set(runner.unmeasured) == {NEW_SHARE.storage}


async def test_the_runner_measures_one_storage_or_a_whole_run_never_both(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def measured(one: selftest.StorageToMeasure, **_kwargs: object) -> StorageCurve:
        asked.append(one.storage)
        return StorageCurve(one.storage, one.label, one.remote, levels=LEVELS)

    monkeypatch.setattr(selftest, "measure_storage", measured)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, on=(NEW_SHARE,))
    runner.state.running = True
    assert await runner.measure_storage(NEW_SHARE.storage) is None
    assert asked == []


async def test_a_whole_run_asked_while_a_storage_is_measured_starts_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    go = asyncio.Event()

    async def storage(one: selftest.StorageToMeasure, **_kwargs: object) -> StorageCurve:
        order.append("storage began")
        await go.wait()
        order.append("storage ended")
        return StorageCurve(one.storage, one.label, one.remote, levels=LEVELS)

    async def whole(**_kwargs: object) -> selftest.Measurement:
        order.append("whole run")
        return a_measurement()

    monkeypatch.setattr(selftest, "measure_storage", storage)
    monkeypatch.setattr(selftest, "measure", whole)
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store, on=(NEW_SHARE,))
    measuring = asyncio.create_task(runner.measure_storage(NEW_SHARE.storage))
    await asyncio.sleep(0)
    running = asyncio.create_task(runner.run())
    for _ in range(5):
        await asyncio.sleep(0)
    assert order == ["storage began"], "the whole run waits"
    go.set()
    await asyncio.gather(measuring, running)
    assert order == ["storage began", "storage ended", "whole run"]


async def test_quiet_s_clock_looks_for_storages_too(tmp_path: Path, job_queue: JobQueue) -> None:
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store)
    looked = asyncio.Event()

    async def look() -> None:
        looked.set()

    stop = asyncio.Event()
    quiet = WhenQuiet(
        runner=runner,
        queue=job_queue,
        first=FirstBenchmark(),
        kinds=list,
        since_input=lambda: None,
        storages=look,
    )
    going = asyncio.create_task(quiet.keep_looking(stop, every=0.01))
    await asyncio.wait_for(looked.wait(), EVENTUALLY_SECONDS)
    stop.set()
    await going


def test_the_screen_names_a_storage_with_no_number_yet_and_why() -> None:
    state = selftest.SelfTest()
    state.measurement = a_measurement()
    why = f"{storage_watch.READ_BY_OTHERS}. {storage_watch.TRIES_AGAIN}"
    waiting = StorageCurve(NEW_SHARE.storage, "Clips", True, failed=why)
    view = router_module._view(state, current={}, rounds=3, measured=True, unmeasured=(waiting,))
    assert view.measurement is not None
    named = {one.storage: one.failed for one in view.measurement.storages}
    assert named[storage_id(NEW_SHARE.storage)] == why
    assert len(named) == len(a_measurement().storages) + 1


async def test_a_storage_measured_since_the_last_look_is_no_longer_waited_on(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    watch, runner, _quiet, _clock, _first = await a_watch(tmp_path, job_queue)
    await watch.look()
    assert runner.unmeasured == {NEW_SHARE.storage: storage_watch.WAITING}
    measured = StorageCurve(NEW_SHARE.storage, "Clips", True, levels=LEVELS)
    known = a_measurement()
    with_it = replace(known, storages=(*known.storages, measured))
    await runner._rates.save(MachineRates.from_measurement(a_machine().profile, with_it, now=6))
    await watch.look()
    await watch.look()
    assert runner.unmeasured == {} and await _asked(job_queue) == []


def test_the_watch_s_own_judge_leaves_sift_s_readers_out(monkeypatch: pytest.MonkeyPatch) -> None:
    class Lanes:
        def readings(self) -> dict[str, dict[str, object]]:
            return {NEW_SHARE.storage: {"active": 3, "bytes_read": 50_000_000}}

    monkeypatch.setattr(lanes, "installed", Lanes)
    judge = storage_watch._others_only(NEW_SHARE.storage)
    assert not judge() and not judge(), "Sift pauses its own readers for the run"
    assert StorageQuiet(NEW_SHARE.storage)(), "where they count, they make it busy"


async def test_a_share_it_could_not_tell_for_sure_is_kept_not_set(
    temp_db: Any, job_queue: JobQueue
) -> None:
    from sift.slices.performance.tests.test_benchmark import Measures, _receipts, a_run

    unsure = StorageCurve(
        NEW_SHARE.storage, "Clips", True, levels=LEVELS, chosen=4, why=choosing.BUSY, sure=False
    )
    runner = Measures(selftest.Measurement(cores=8, storages=(unsure,)))
    first, _hub, go = await a_run(
        temp_db,
        job_queue,
        None,
        runner=runner,
        payload={"root_id": "root-2", "scan": True, STORAGE: True},
        on=NEW_SHARE.storage,
    )
    await go()
    assert first.run is not None
    assert (first.run.state, first.run.said) == ("agreed", storage_watch.STORAGE_KEPT)
    assert await _receipts(temp_db) == []
