# SPDX-License-Identifier: AGPL-3.0-or-later
"""The benchmark job, and what Sift runs by itself when a library folder is added."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import device_load, measured
from sift.kernel.access import Role
from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs import (
    WAITED_ON_PRIORITY,
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    register_handler,
)
from sift.kernel.jobs.quiet_hours import AT_QUIET
from sift.kernel.jobs.recovery import recover
from sift.kernel.jobs.tuning import JUST_CHANGED_PRIORITY
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.kernel.vocabulary import VIA_BENCHMARK
from sift.kernel.wiring import part_of_app
from sift.kernel.workbench import DOER, Recorded
from sift.main import create_app
from sift.slices import player
from sift.slices.performance import (
    benchmark,
    choosing,
    measure_encoder,
    measure_together,
    selftest,
    storage_watch,
)
from sift.slices.performance.benchmark import (
    BENCHMARK,
    PRESSED,
    RECEIPTS,
    STORAGE,
    BenchmarkReceipts,
    Changed,
    FirstBenchmark,
    FirstFolder,
    ThenScan,
    WhenQuiet,
    ask_for_run,
    drain,
    run_benchmark,
    tasks_said,
    undrain,
)
from sift.slices.performance.measure_models import RECOGNITION_SHARE_KEY
from sift.slices.performance.rates import MachineRates
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest import (
    Measurement,
    StorageCurve,
    StorageLevel,
    StorageToMeasure,
)
from sift.slices.performance.selftest_advice import Recommendation
from sift.slices.performance.storage_watch import StorageWatch
from sift.slices.performance.tests.test_runner import (
    a_machine,
    a_measurement,
    a_runner,
    a_store,
)
from sift.slices.settings_hub.service import SettingsService
from sift.testing.auth import establish_session
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.fixtures import create_user, png_bytes
from sift.testing.recorded_asyncio import RecordedAsyncio

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("first_folder_benchmarks")]

ROOTS = "/api/library/roots"


# --- the trigger ---------------------------------------------------------------------------------


async def _nothing(_context: JobContext) -> None:
    return None


class Folders:
    """How many library folders there are, as the trigger reads it."""

    def __init__(self, count: int) -> None:
        self.count = count

    async def __call__(self) -> int:
        return self.count


#: A share the kept measurement has a number for, and one it does not (`a_measurement`).
KNOWN_SHARE = "\\\\nas\\a\\"
NEW_SHARE = "\\\\nas\\c\\"


async def a_trigger(
    tmp_path: Path,
    queue: JobQueue,
    *,
    folders: int = 1,
    measured: bool = False,
    on: str = "C:\\",
    remote: bool = False,
) -> tuple[FirstFolder, FirstBenchmark]:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store)
    if measured:
        await store.save(MachineRates.from_measurement(a_machine().profile, a_measurement(), now=0))
    first = FirstBenchmark()

    async def storage(root_id: str) -> StorageToMeasure | None:
        if root_id == "gone":
            return None
        return StorageToMeasure(storage=on, label="Clips", remote=remote, roots=(tmp_path,))

    quiet = WhenQuiet(runner=runner, queue=queue, first=first, kinds=list, since_input=_nobody)
    trigger = FirstFolder(
        runner=runner,
        queue=queue,
        roots=Folders(folders),
        first=first,
        storage=storage,
        give_way=quiet.give_way_to_folder,
    )
    return trigger, first


def _nobody() -> float | None:
    return None


async def _waiting(queue: JobQueue, job_type: str) -> int:
    return (await queue.unfinished_by_type()).get(job_type, 0)


async def test_the_first_folder_on_a_device_never_measured_queues_the_benchmark(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    trigger, first = await a_trigger(tmp_path, job_queue)

    assert await trigger("root-1", "admin-1", True) is True

    assert await _waiting(job_queue, BENCHMARK) == 1
    assert first.run is not None and first.run.state == "waiting"
    job = await job_queue.get(first.run.job_id)
    assert job is not None
    assert job.payload == {"root_id": "root-1", "scan": True}, "the whole run, not a first part"
    assert job.requested_by == "admin-1", "the run is the press of whoever added the folder"


async def test_a_second_folder_does_not_queue_it(tmp_path: Path, job_queue: JobQueue) -> None:
    trigger, first = await a_trigger(tmp_path, job_queue, folders=2)

    assert await trigger("root-2", "admin-1", True) is False
    assert await _waiting(job_queue, BENCHMARK) == 0
    assert first.run is None


async def test_a_measured_device_does_not_queue_it(tmp_path: Path, job_queue: JobQueue) -> None:
    """A library restored with a measurement for this hardware is a measured device too."""
    trigger, _first = await a_trigger(
        tmp_path, job_queue, measured=True, on=KNOWN_SHARE, remote=True
    )

    assert await trigger("root-1", "admin-1", True) is False
    assert await _waiting(job_queue, BENCHMARK) == 0


async def test_nobody_s_press_and_a_run_already_waiting_do_not_queue_it(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    trigger, _first = await a_trigger(tmp_path, job_queue)

    assert await trigger("root-1", None, True) is False
    assert await trigger("root-1", "admin-1", True) is True
    assert await trigger("root-1", "admin-1", True) is False, (
        "one run, not two measuring each other"
    )
    assert await _waiting(job_queue, BENCHMARK) == 1


@pytest.mark.parametrize("folders", [1, 2], ids=["its only folder", "a second folder"])
@pytest.mark.parametrize(
    ("on", "remote"), [(NEW_SHARE, True), ("C:\\", False)], ids=["share", "local disk"]
)
async def test_a_folder_on_a_storage_never_measured_holds_its_scan_behind_a_run_of_it_alone(
    tmp_path: Path, job_queue: JobQueue, on: str, remote: bool, folders: int
) -> None:
    """On a device measured before, the run of that storage alone comes first, with the queue to
    itself; the folder's scan follows it (`ThenScan`), on what it measured."""
    trigger, first = await a_trigger(
        tmp_path, job_queue, folders=folders, measured=True, on=on, remote=remote
    )

    assert await trigger("root-2", "admin-1", True) is True, "the scan waits for it"

    assert first.run is not None and first.run.state == "waiting" and first.run.holds
    assert first.run.said == benchmark.MEASURING_STORAGE
    job = await job_queue.get(first.run.job_id)
    assert job is not None and job.payload == {"root_id": "root-2", "scan": True, STORAGE: True}


@pytest.mark.parametrize(
    ("on", "remote", "root"),
    [(KNOWN_SHARE, True, "root-2"), (NEW_SHARE, True, "gone")],
    ids=["share measured before", "folder gone"],
)
async def test_a_folder_on_a_measured_storage_or_gone_queues_nothing(
    tmp_path: Path, job_queue: JobQueue, on: str, remote: bool, root: str
) -> None:
    trigger, first = await a_trigger(tmp_path, job_queue, measured=True, on=on, remote=remote)

    assert await trigger(root, "admin-1", True) is False
    assert await _waiting(job_queue, BENCHMARK) == 0 and first.run is None


async def test_a_press_queues_one_whole_run_even_behind_a_storage_run(
    job_queue: JobQueue,
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    await job_queue.enqueue(BENCHMARK, {"root_id": "r", "scan": True, STORAGE: True})

    asked = await ask_for_run(job_queue, requested_by="admin-1")

    assert asked is not None
    job = await job_queue.get(asked)
    assert job is not None and job.payload == {PRESSED: True} and job.requested_by == "admin-1"
    assert await ask_for_run(job_queue, requested_by="admin-1") is None, "one whole run coming"
    assert await _waiting(job_queue, BENCHMARK) == 2


# --- through the route: the order against the scan -----------------------------------------------


@pytest.fixture
def idle_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_folder_benchmarks: None
) -> Iterator[TestClient]:
    """The application with no workers, so what is WAITING in the queue can be read."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    app: FastAPI = create_app()
    with TestClient(app) as client:
        yield client
    get_settings.cache_clear()


def _sign_in(client: TestClient, role: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"bench-{role}", password="Bench-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def _queued(client: TestClient) -> list[tuple[str, str]]:
    db = client.app.state.database.path  # type: ignore[attr-defined]
    with sqlite3.connect(db) as connection:  # nosemgrep: sift-no-database-driver-outside-kernel
        return [
            (str(kind), str(state))
            for kind, state in connection.execute(
                "SELECT type, state FROM jobs WHERE type IN (?, 'scan') ORDER BY created_at, id",
                (BENCHMARK,),
            )
        ]


def test_the_first_folder_s_scan_waits_behind_the_benchmark_and_a_second_s_does_not(
    idle_app: TestClient, tmp_path: Path
) -> None:
    """The first folder's scan waits for the benchmark to settle; a second folder's doesn't."""
    _sign_in(idle_app, "admin")
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()

    first = idle_app.post(ROOTS, json={"abs_path": str(tmp_path / "one")})
    assert first.status_code == 201, first.text
    assert _queued(idle_app) == [(BENCHMARK, "queued")], "the benchmark, and no scan yet"

    second = idle_app.post(ROOTS, json={"abs_path": str(tmp_path / "two")})
    assert second.status_code == 201, second.text
    assert _queued(idle_app) == [(BENCHMARK, "queued"), ("scan", "queued")]

    run = idle_app.get("/api/performance/benchmark").json()
    assert run["state"] == "waiting" and run["said"] == benchmark.MEASURING_FIRST
    test = idle_app.get("/api/performance/self-test").json()
    assert test["running"] and test["job_id"] == run["job_id"], "what the wait's Skip cancels"

    # Skipped (the wait's Skip cancels the job): the first folder's own scan is queued now.
    cancelled = idle_app.post(f"/api/jobs/{run['job_id']}/cancel")
    assert cancelled.status_code == 204, cancelled.text
    assert [one for one in _queued(idle_app) if one[0] == "scan"] == [
        ("scan", "queued"),
        ("scan", "queued"),
    ]
    stopped = idle_app.get("/api/performance/benchmark").json()
    assert stopped["state"] == "gave_way"
    assert stopped["said"] == benchmark.SKIPPED


def test_a_press_queues_the_run_and_reads_as_going_while_it_waits(idle_app: TestClient) -> None:
    _sign_in(idle_app, "admin")

    first = idle_app.post("/api/performance/self-test")
    again = idle_app.post("/api/performance/self-test")

    assert first.status_code == again.status_code == 202
    assert first.json()["running"] is True, "queued and not begun is still going"
    assert first.json()["notes"] == []
    assert _queued(idle_app) == [(BENCHMARK, "queued")], "one run, not two"


def test_a_guest_cannot_add_a_folder_so_never_queues_it(
    idle_app: TestClient, tmp_path: Path
) -> None:
    _sign_in(idle_app, "guest")
    (tmp_path / "one").mkdir()

    refused = idle_app.post(ROOTS, json={"abs_path": str(tmp_path / "one")})

    assert refused.status_code == 403
    assert _queued(idle_app) == []
    assert idle_app.get("/api/performance/benchmark").status_code == 403


# --- the run, the apply and the record ------------------------------------------------------------


class Measures:
    """A runner whose measurement is planted: what is checked is what the run does with it."""

    def __init__(self, measurement: Measurement | None) -> None:
        self.measurement = measurement
        self.state = selftest.SelfTest()
        self.is_measured = False
        self.notes: list[str] = []
        self.lengths: dict[str, float] = {}
        self.unsure: frozenset[str] = frozenset()
        self.stood: int | None = None
        self.to_come = False
        self.parts: list[bool] = []
        self.unmeasured: dict[str, str] = {}
        self.told: set[str] = set()

    async def measured(self) -> bool:
        return self.is_measured

    async def whole_to_come(self) -> bool:
        return self.to_come

    async def lasted(self, kind: str) -> float | None:
        return self.lengths.get(kind)

    async def keep_length(self, kind: str, seconds: float) -> None:
        self.lengths[kind] = seconds

    def recommend(
        self, measurement: Measurement, *, current: dict[str, int]
    ) -> list[Recommendation]:
        return selftest.recommend(measurement, current=current)

    def use_measured(self) -> None:
        """What was measured, behind Automatic, as the real runner puts it."""
        if self.measurement is None or self.measurement.failed or self.stood is not None:
            return
        found = self.recommend(self.measurement, current={})
        measured.install({one.key: one.suggested for one in found if one.key not in self.unsure})

    async def run(self, *, since: float | None = None) -> None:
        self.parts.append(False)  # every run is the whole one
        self.state.measurement = self.measurement
        self.is_measured = self.measurement is not None and self.measurement.failed is None
        self.use_measured()

    async def storages(self) -> list[StorageToMeasure]:
        found = self.measurement.storages if self.measurement is not None else ()
        return [StorageToMeasure(one.storage, one.label, one.remote, ()) for one in found]

    async def reasons_told(self, _storage: str) -> frozenset[str]:
        return frozenset(self.told)

    async def keep_told(self, _storage: str, reason: str) -> None:
        self.told.add(reason)

    async def measure_storage(self, storage: str) -> StorageCurve | None:
        self.state.measurement = self.measurement
        self.use_measured()
        found = self.measurement.storages if self.measurement is not None else ()
        return next((one for one in found if one.storage == storage), None)


#: What Automatic uses here before anything is measured.
ESTIMATED = 99


def uses(stored: dict[str, int]) -> dict[str, int]:
    """The numbers in force: what is stored, or behind Automatic what was measured."""
    return {key: one or measured.number(key) or ESTIMATED for key, one in stored.items()}


async def a_run(
    temp_db: Database,
    job_queue: JobQueue,
    measurement: Measurement | None,
    runner: Measures | None = None,
    payload: dict[str, Any] | None = None,
    on: str = KNOWN_SHARE,
) -> tuple[FirstBenchmark, SettingsService, Any]:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    await job_queue.enqueue(
        BENCHMARK, payload or {"root_id": "root-1", "scan": True}, requested_by=None
    )
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    hub = SettingsService(temp_db)
    first = FirstBenchmark()
    runner = runner or Measures(measurement)

    async def storage_of(root_id: str) -> StorageToMeasure | None:
        if root_id == "gone":
            return None
        return StorageToMeasure(storage=on, label="Clips", remote=True, roots=())

    async def go() -> None:
        from sift.slices.performance.runner import current_settings

        await run_benchmark(
            JobContext(job=claimed, worker_id="worker-one", queue=job_queue),
            runner=runner,  # type: ignore[arg-type]
            first=first,
            current=lambda: current_settings(hub),
            in_force=lambda: _in_force(hub),
            storage_of=storage_of,
            storages=StorageWatch(runner=runner, queue=job_queue, first=first),  # type: ignore[arg-type]
        )

    return first, hub, go


async def _receipts(temp_db: Database) -> list[dict[str, Any]]:
    rows = await temp_db.fetch_all(
        "SELECT id, title, payload, actor_kind, actor_id, verb FROM workbench_decisions"
        " WHERE queue = ?",
        (RECEIPTS,),
    )
    return [dict(row) for row in rows]


async def _in_force(hub: SettingsService) -> dict[str, int]:
    return uses(await _current(hub))


async def _an_earlier_receipt(hub: SettingsService) -> tuple[Changed, ...]:
    """The line an earlier version's benchmark left in History: the numbers it wrote."""
    changes = tuple(
        Changed(key=one.key, label=one.label, before=0, after=one.suggested)
        for one in selftest.recommend(a_measurement(), current={})
        if one.suggested
    )
    await hub.apply_as_sift(
        {one.key: one.after for one in changes},
        via=VIA_BENCHMARK,
        queue=RECEIPTS,
        title=benchmark.receipt_title(changes),
        detail="Undo puts back the values each setting had before.",
    )
    return changes


async def test_the_automatic_run_moves_what_automatic_uses_and_writes_no_setting(
    temp_db: Database, job_queue: JobQueue
) -> None:
    first, hub, go = await a_run(temp_db, job_queue, a_measurement())

    await go()

    advice = selftest.recommend(a_measurement(), current={})
    expected = {one.key: one.suggested for one in advice if one.suggested}
    assert {selftest.WORKER_COUNT_KEY, selftest.GENERATION_LIMIT_KEY} <= expected.keys()
    assert set((await _current(hub)).values()) == {0}, "every setting is on Automatic still"
    assert await _receipts(temp_db) == [], "no setting was changed, so History has no line"
    assert {key: measured.number(key) for key in expected} == expected
    assert first.run is not None and first.run.state == "set"
    assert {one.key: one.after for one in first.run.changes} == expected
    assert {one.before for one in first.run.changes} == {ESTIMATED}
    assert first.run.said == benchmark.moved_sentence(first.run.changes)
    assert await _note(job_queue) == first.run.said


@pytest.mark.parametrize("payload", [None, {PRESSED: True}], ids=["by itself", "pressed"])
async def test_a_number_a_person_set_outlives_every_run(
    temp_db: Database, job_queue: JobQueue, payload: dict[str, Any] | None
) -> None:
    first, hub, go = await a_run(temp_db, job_queue, a_measurement(), payload=payload)
    theirs = dict.fromkeys(await _current(hub), 3)
    await hub.apply(await create_user(temp_db, Role.ADMIN), theirs)

    await go()

    assert await _current(hub) == theirs
    assert await _note(job_queue) == benchmark.KEPT_YOURS
    assert (first.run.state if first.run else None) == (None if payload else "agreed")


async def test_a_number_the_run_got_only_in_part_is_not_taken_up(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = Measures(a_measurement())
    runner.unsure = frozenset({selftest.WORKER_COUNT_KEY})
    first, _hub, go = await a_run(temp_db, job_queue, None, runner=runner)

    await go()

    assert measured.number(selftest.WORKER_COUNT_KEY) is None
    assert first.run is not None
    assert selftest.WORKER_COUNT_KEY not in {one.key for one in first.run.changes}


def test_a_run_names_each_number_it_moved_with_the_one_before() -> None:
    one, two = (
        Changed(key=label, label=label, before=4, after=after)
        for label, after in (("How many tasks run", 6), ("How many scans run", 2))
    )
    assert benchmark.moved_sentence([one]) == (
        "The benchmark finished. Automatic now uses 6 for how many tasks run (4 before)."
    )
    assert benchmark.moved_sentence([one, two]) == (
        "The benchmark finished. Automatic now uses 6 for how many tasks run (4 before) "
        "and 2 for how many scans run (4 before)."
    )
    share = Changed(key=RECOGNITION_SHARE_KEY, label="Share to use", before=50, after=12)
    assert benchmark.moved_sentence([share]) == (
        "The benchmark finished. Automatic now uses 12% for share to use (50% before)."
    )
    assert benchmark.label_of("no.such.setting") == "no.such.setting"


async def test_the_receipt_is_worded_from_what_it_recorded(temp_db: Database) -> None:
    """From the changes recorded, by each setting's name now; a row with none keeps its title."""
    await temp_db.initialize_schema()
    hub = SettingsService(temp_db)
    await _an_earlier_receipt(hub)
    (line,) = await _receipts(temp_db)

    async def notify(keys: set[str]) -> None:
        return None

    receipts = BenchmarkReceipts(hub, notify)
    recorded = Recorded(
        id=line["id"], queue=RECEIPTS, payload=line["payload"], title="", detail="", decided_at=0
    )
    worded = receipts.worded(recorded)

    assert worded is not None
    doer, said = worded.said
    assert doer is DOER
    assert isinstance(said, str)
    # By the name the setting has on Settings today, which is what a reader can go and find.
    assert said.startswith(" set tasks at the same time to ")
    assert "(automatic before)" in said
    assert said.endswith(" from the benchmark")
    unread = Recorded(id="x", queue=RECEIPTS, payload="{}", title="", detail="", decided_at=0)
    assert receipts.worded(unread) is None


async def test_undo_puts_back_each_value_nobody_changed_since(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    hub = SettingsService(temp_db)
    await _an_earlier_receipt(hub)
    admin = await create_user(temp_db, Role.ADMIN)
    # Somebody changes one of them by hand after the run: that value is theirs now.
    await hub.apply(admin, {selftest.GENERATION_LIMIT_KEY: 1})
    told: list[set[str]] = []

    async def notify(changed: set[str]) -> None:
        told.append(changed)

    line = (await _receipts(temp_db))[0]
    undone = await BenchmarkReceipts(hub, notify).reverse(admin, line["id"], line["payload"])

    assert undone is True
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0, "back to automatic"
    assert await hub.get_app(selftest.GENERATION_LIMIT_KEY) == 1, "changed since, so kept"
    assert selftest.GENERATION_LIMIT_KEY not in told[0]
    payload = json.loads(line["payload"])
    assert {one["key"] for one in payload["changes"]} >= {selftest.WORKER_COUNT_KEY}


async def test_a_pressed_run_moves_automatic_too_and_leaves_the_toasts_alone(
    temp_db: Database, job_queue: JobQueue
) -> None:
    first, hub, go = await a_run(temp_db, job_queue, a_measurement(), payload={PRESSED: True})

    await go()

    assert first.run is None, "the toasts are the automatic run's"
    assert set((await _current(hub)).values()) == {0} and await _receipts(temp_db) == []
    assert measured.number(selftest.WORKER_COUNT_KEY) is not None
    said = await _note(job_queue)
    assert said is not None and said.startswith("The benchmark finished. Automatic now uses ")


@pytest.mark.parametrize(
    ("payload", "said"), [({PRESSED: True}, benchmark.STOOD), (None, benchmark.UNSURE)]
)
async def test_a_run_whose_earlier_result_stands_says_so_and_sets_nothing(
    temp_db: Database, job_queue: JobQueue, payload: dict[str, Any] | None, said: str
) -> None:
    """The result on screen then is the earlier one: its advice is not this run's to apply."""
    runner = Measures(a_measurement())
    runner.stood = 1234
    _first, hub, go = await a_run(temp_db, job_queue, a_measurement(), runner, payload=payload)

    await go()

    assert (await _note(job_queue)) == said
    assert await _receipts(temp_db) == []
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0


async def test_a_pressed_run_that_could_not_measure_fails_with_why(
    temp_db: Database, job_queue: JobQueue
) -> None:
    failed = Measurement(cores=8, failed="the video encoder couldn't be run")
    _first, _hub, go = await a_run(temp_db, job_queue, failed, payload={PRESSED: True})

    with pytest.raises(JobFailedPermanently) as raised:
        await go()

    assert str(raised.value) == benchmark.failed_sentence("the video encoder couldn't be run")


#: What a new share reads at, sure: two readers serve it best.
NEW_SHARE_LEVELS = (
    StorageLevel(at_once=1, seconds=2.0, bytes_read=20 << 20, seeks=12),
    StorageLevel(at_once=2, seconds=2.0, bytes_read=60 << 20, seeks=24),
    StorageLevel(at_once=4, seconds=4.0, bytes_read=60 << 20, seeks=48),
)


def _with(curve: StorageCurve) -> Measurement:
    return dataclasses.replace(a_measurement(), storages=(*a_measurement().storages, curve))


async def _note(job_queue: JobQueue) -> str | None:
    [job] = (await job_queue.list(job_type=BENCHMARK)).jobs
    return job.note


async def test_a_storage_run_says_what_it_moved_and_its_folder_waited(
    temp_db: Database, job_queue: JobQueue
) -> None:
    curve = StorageCurve(NEW_SHARE, "Clips", True, levels=NEW_SHARE_LEVELS)
    runner = Measures(_with(curve))
    runner.unmeasured[NEW_SHARE] = "named before"
    first, hub, go = await a_run(
        temp_db,
        job_queue,
        None,
        runner=runner,
        payload={"root_id": "root-2", "scan": True, STORAGE: True},
        on=NEW_SHARE,
    )
    await go()

    assert first.run is not None and (first.run.state, first.run.holds) == ("set", True)
    assert first.run.said == benchmark.moved_sentence(first.run.changes)
    assert set((await _current(hub)).values()) == {0} and await _receipts(temp_db) == []
    assert runner.unmeasured == {}, "named as measured on the screen"
    assert STORAGE in runner.lengths, "its length is kept for the next run's note"


async def test_a_storage_run_of_a_local_disk_ends_done_with_nothing_suggested(
    temp_db: Database, job_queue: JobQueue
) -> None:
    disk = StorageCurve(
        storage="C:\\",
        label="Clips",
        remote=False,
        levels=(
            StorageLevel(at_once=1, seconds=1.0, bytes_read=400 << 20),
            StorageLevel(at_once=2, seconds=1.0, bytes_read=410 << 20),
        ),
    )
    runner = Measures(Measurement(cores=8, storages=(disk,)))
    first, _hub, go = await a_run(
        temp_db,
        job_queue,
        None,
        runner=runner,
        payload={"root_id": "root-2", "scan": True, STORAGE: True},
        on="C:\\",
    )

    await go()

    assert first.run is not None
    assert (first.run.state, first.run.said) == ("agreed", storage_watch.STORAGE_KEPT)
    assert await _receipts(temp_db) == []


@pytest.mark.parametrize(
    ("curve", "why"),
    [
        (
            StorageCurve(NEW_SHARE, "Clips", True, chosen=2, why=choosing.BUSY, sure=False),
            storage_watch.READ_BY_OTHERS,
        ),
        (
            StorageCurve(NEW_SHARE, "Clips", True, failed=selftest.TOO_FEW_FOUND),
            selftest.TOO_FEW_FOUND,
        ),
    ],
    ids=["read by something else", "could not read it"],
)
async def test_a_storage_run_that_could_not_measure_says_why_reads_the_folder_and_tries_again(
    temp_db: Database, job_queue: JobQueue, curve: StorageCurve, why: str
) -> None:
    """Never a failure: the folder's scan follows it on the usual numbers, and the storage is
    handed to the next try (`StorageWatch.missed`)."""
    runner = Measures(_with(curve))
    first, hub, go = await a_run(
        temp_db,
        job_queue,
        None,
        runner=runner,
        payload={"root_id": "root-2", "scan": True, STORAGE: True},
        on=NEW_SHARE,
    )

    await go()

    told_why = f"{why}. {storage_watch.TRIES_AGAIN}"
    said = f"{storage_watch.NOT_MEASURED} {told_why}. {storage_watch.READ_NOW}"
    toast = f"{storage_watch.NOT_MEASURED} {why}."
    assert first.run is not None and (first.run.state, first.run.said) == ("gave_way", toast)
    assert not first.run.holds
    assert await _note(job_queue) == said
    assert runner.unmeasured == {NEW_SHARE: told_why}, "named on the screen with why"
    assert await hub.get_app(selftest.SHARE_READS_KEY) == 0
    assert STORAGE not in runner.lengths, "a try that measured nothing is no run's length"


class RaisesOnStorage(Measures):
    async def measure_storage(self, storage: str) -> StorageCurve | None:
        raise OSError("gone")


async def test_a_storage_run_that_broke_says_so_and_still_reads_the_folder(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = RaisesOnStorage(a_measurement())
    first, _hub, go = await a_run(
        temp_db,
        job_queue,
        None,
        runner=runner,
        payload={"root_id": "root-2", "scan": True, STORAGE: True},
        on=NEW_SHARE,
    )

    await go()

    told_why = f"{benchmark.WENT_WRONG}. {storage_watch.TRIES_AGAIN}"
    assert first.run is not None and first.run.state == "gave_way"
    assert first.run.said == f"{storage_watch.NOT_MEASURED} {benchmark.WENT_WRONG}."
    assert runner.unmeasured == {NEW_SHARE: told_why}


@pytest.mark.parametrize(
    ("storage", "root"), [(NEW_SHARE, "root-2"), (NEW_SHARE, "gone")], ids=["no folder", "removed"]
)
async def test_a_storage_run_with_no_folder_on_it_ends_with_nothing_to_measure(
    temp_db: Database, job_queue: JobQueue, storage: str, root: str
) -> None:
    first, _hub, go = await a_run(
        temp_db,
        job_queue,
        a_measurement(),
        payload={"root_id": root, "scan": True, STORAGE: True},
        on=storage,
    )

    await go()

    assert first.run is not None and (first.run.state, first.run.said) == (
        "already",
        benchmark.GONE,
    )
    assert await _note(job_queue) == benchmark.GONE


async def test_a_storage_run_the_watch_asked_for_names_its_storage_and_holds_no_folder(
    temp_db: Database, job_queue: JobQueue
) -> None:
    curve = StorageCurve(NEW_SHARE, "Clips", True, chosen=2, why=choosing.BUSY, sure=False)
    first, _hub, go = await a_run(
        temp_db,
        job_queue,
        _with(curve),
        payload={STORAGE: True, benchmark.ON: benchmark.storage_id(NEW_SHARE)},
        on="never asked",
    )

    await go()

    why = f"{storage_watch.NOT_MEASURED} {storage_watch.READ_BY_OTHERS}."
    assert first.run is not None and first.run.said == why
    said = f"{why} {storage_watch.TRIES_AGAIN}."
    assert await _note(job_queue) == said, "no folder waited to be read"


async def test_a_storage_run_pauses_what_is_running_and_starts_it_again_after(
    temp_db: Database, job_queue: JobQueue
) -> None:
    """The queue to itself, as a whole run has it: the task that heard the pause runs again."""
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    register_handler("listens", _nothing, name="Listening for a pause")
    listens = await job_queue.enqueue("listens", {})
    assert await job_queue.claim("worker-a") is not None
    await job_queue.enqueue(
        BENCHMARK, {STORAGE: True, benchmark.ON: benchmark.storage_id(NEW_SHARE)}
    )
    bench = await job_queue.claim("worker-c")
    assert bench is not None
    listener = await job_queue.get(listens)
    assert listener is not None and listener.claimed_by is not None
    runner = Measures(_with(StorageCurve(NEW_SHARE, "Clips", True, levels=NEW_SHARE_LEVELS)))
    first = FirstBenchmark()
    paused: list[JobState] = []

    async def measured(storage: str) -> StorageCurve | None:
        job = await job_queue.get(listens)
        assert job is not None
        paused.append(job.state)
        return await Measures.measure_storage(runner, storage)

    runner.measure_storage = measured  # type: ignore[method-assign]

    async def hears_it() -> None:
        await asyncio.sleep(0.3)
        await job_queue.pause_running(listens, str(listener.claimed_by), "asked")

    heard = asyncio.create_task(hears_it())
    hub = SettingsService(temp_db)
    await run_benchmark(
        JobContext(job=bench, worker_id="worker-c", queue=job_queue),
        runner=runner,  # type: ignore[arg-type]
        first=first,
        current=lambda: _current(hub),
        in_force=lambda: _in_force(hub),
        storage_of=_no_folder,
        storages=StorageWatch(runner=runner, queue=job_queue, first=first),  # type: ignore[arg-type]
    )
    await heard

    assert paused and paused[0] is not JobState.RUNNING, "paused while it measured"
    started_again = await job_queue.get(listens)
    assert started_again is not None and started_again.state is JobState.QUEUED
    note = await job_queue.get(bench.id)
    assert note is not None and "Sift paused 1 task while it measured" in (note.note or "")


async def _current(hub: SettingsService) -> dict[str, int]:
    from sift.slices.performance.runner import current_settings

    return await current_settings(hub)


async def _no_folder(_root_id: str) -> StorageToMeasure | None:
    return None


async def test_a_run_that_could_not_measure_says_why_and_sets_nothing(
    temp_db: Database, job_queue: JobQueue
) -> None:
    failed = Measurement(cores=8, failed="the video encoder couldn't be run")
    first, hub, go = await a_run(temp_db, job_queue, failed)

    with pytest.raises(JobFailedPermanently) as raised:
        await go()

    said = benchmark.failed_sentence("the video encoder couldn't be run")
    assert str(raised.value) == said
    assert said == (
        "Sift couldn't run the benchmark because the video encoder couldn't be run. "
        "You can run the benchmark from Settings > Performance."
    )
    assert first.run is not None and (first.run.state, first.run.said) == ("failed", said)
    assert await _receipts(temp_db) == []
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0


async def test_a_run_too_busy_to_measure_says_so(temp_db: Database, job_queue: JobQueue) -> None:
    busy = Measurement(cores=8)  # nothing finished in time: no level to recommend from
    first, _hub, go = await a_run(temp_db, job_queue, busy)

    with pytest.raises(JobFailedPermanently):
        await go()

    assert first.run is not None
    assert first.run.said == benchmark.failed_sentence(benchmark.TOO_BUSY)


async def test_a_device_measured_while_the_run_waited_is_not_measured_again(
    temp_db: Database, job_queue: JobQueue
) -> None:
    """A press on the Performance screen measured it first: the run says so and sets nothing."""
    measured = Measures(a_measurement())
    measured.is_measured = True
    first, hub, go = await a_run(temp_db, job_queue, None, runner=measured)

    await go()

    assert first.run is not None
    assert (first.run.state, first.run.said) == ("already", benchmark.ALREADY)
    assert await _receipts(temp_db) == []
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0


class Raises(Measures):
    """A runner whose measuring breaks part way, as an encoder that crashes would."""

    async def run(self, *, first_part: bool = False, since: float | None = None) -> None:
        raise RuntimeError("the encoder went away")


@pytest.mark.parametrize("runner", [Raises(None), Measures(None)], ids=["raised", "nothing"])
async def test_a_run_that_broke_or_left_no_measurement_says_something_went_wrong(
    temp_db: Database, job_queue: JobQueue, runner: Measures
) -> None:
    """Whether the measuring raised or simply came back with nothing, the run ends failed with a
    sentence a person can act on, and nothing is set."""
    first, hub, go = await a_run(temp_db, job_queue, None, runner=runner)

    with pytest.raises(JobFailedPermanently) as raised:
        await go()

    said = benchmark.failed_sentence(benchmark.WENT_WRONG)
    assert str(raised.value) == said
    assert first.run is not None and (first.run.state, first.run.said) == ("failed", said)
    assert await _receipts(temp_db) == []
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0


async def test_a_run_whose_settings_already_suit_the_device_changes_nothing_and_says_so(
    temp_db: Database, job_queue: JobQueue
) -> None:
    first, hub, go = await a_run(temp_db, job_queue, a_measurement())
    admin = await create_user(temp_db, Role.ADMIN)
    await hub.apply(
        admin, {one.key: one.suggested for one in selftest.recommend(a_measurement(), current={})}
    )

    await go()

    assert first.run is not None
    assert (first.run.state, first.run.said) == ("agreed", benchmark.AGREED)
    assert await _receipts(temp_db) == []


async def test_a_run_that_is_no_longer_queued_starts_no_scan(job_queue: JobQueue) -> None:
    """Cleared from Activity before it settled: there is no job to say which folder to read."""
    scans: list[tuple[str, str | None]] = []

    async def scan(root_id: str, by: str | None) -> None:
        scans.append((root_id, by))

    await ThenScan(queue=job_queue, first=FirstBenchmark(), scan=scan)("no-such-job")

    assert scans == []


async def test_a_receipt_this_build_cannot_read_is_left_with_its_stored_title(
    temp_db: Database, job_queue: JobQueue
) -> None:
    """A payload that is not JSON, values that are not, a setting this build does not know or a
    value that is not a number: each is None, so History keeps the title written on the day."""
    hub = SettingsService(temp_db)

    async def notify(keys: set[str]) -> None:
        return None

    receipts = BenchmarkReceipts(hub, notify)
    known = selftest.WORKER_COUNT_KEY
    payloads = [
        "not json",
        json.dumps({"changes": [{"key": known, "before": "{", "after": "2"}]}),
        json.dumps({"changes": [{"key": "no.such.setting", "before": "0", "after": "2"}]}),
        json.dumps({"changes": [{"key": known, "before": "0", "after": '"two"'}]}),
    ]

    for payload in payloads:
        recorded = Recorded(
            id="x", queue=RECEIPTS, payload=payload, title="", detail="", decided_at=0
        )
        assert receipts.worded(recorded) is None, payload
    admin = await create_user(temp_db, Role.ADMIN)
    assert await receipts.pictures_of(admin, payloads[1]) == ()


async def test_undo_with_every_value_changed_since_puts_nothing_back(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    hub = SettingsService(temp_db)
    await _an_earlier_receipt(hub)
    admin = await create_user(temp_db, Role.ADMIN)
    line = (await _receipts(temp_db))[0]
    # Each put back by hand to what it was, so none still says what Sift set.
    changed = {
        one["key"]: json.loads(one["before"]) for one in json.loads(line["payload"])["changes"]
    }
    await hub.apply(admin, changed)
    told: list[set[str]] = []

    async def notify(keys: set[str]) -> None:
        told.append(keys)

    undone = await BenchmarkReceipts(hub, notify).reverse(admin, line["id"], line["payload"])

    assert undone is False and told == []
    for key, value in changed.items():
        assert await hub.get_app(key) == value, key


async def test_the_scan_follows_the_settled_run_named_for_who_added_the_folder(
    job_queue: JobQueue,
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    job_id = await job_queue.enqueue(
        BENCHMARK, {"root_id": "root-1", "scan": True}, requested_by="admin-1"
    )
    scans: list[tuple[str, str | None]] = []

    async def scan(root_id: str, by: str | None) -> None:
        scans.append((root_id, by))

    first = FirstBenchmark()
    then = ThenScan(queue=job_queue, first=first, scan=scan)

    await then(job_id)

    assert scans == [("root-1", "admin-1")]


@pytest.mark.parametrize("by", ["a restart", "the watchdog"])
async def test_a_folder_is_read_after_a_run_that_was_cut_off(job_queue: JobQueue, by: str) -> None:
    """The run has one try: a start and the watchdog fail it, and the folder still gets its scan."""
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    await job_queue.enqueue(
        BENCHMARK, {"root_id": "root-1", "scan": True}, requested_by="admin-1", max_attempts=1
    )
    await job_queue.claim("worker-one")
    scans: list[tuple[str, str | None]] = []

    async def scan(root_id: str, by: str | None) -> None:
        scans.append((root_id, by))

    then = ThenScan(queue=job_queue, first=FirstBenchmark(), scan=scan)
    if by == "a restart":
        # A start settles what the last one left before anything listens.
        await recover(job_queue)
        job_queue.listen_for_settled(BENCHMARK, then)
        await job_queue.tell_settled_at_start()
        await job_queue.tell_settled_at_start()
    else:
        job_queue.listen_for_settled(BENCHMARK, then)
        await job_queue.reclaim(stale_after=-60, error="nobody answered")

    assert scans == [("root-1", "admin-1")]


async def test_a_folder_added_without_a_scan_gets_none_after_the_run(
    job_queue: JobQueue,
) -> None:
    """The setup steps add a folder without reading it yet; the benchmark does not read it either."""
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    job_id = await job_queue.enqueue(
        BENCHMARK, {"root_id": "root-1", "scan": False}, requested_by="admin-1"
    )
    scans: list[tuple[str, str | None]] = []

    async def scan(root_id: str, by: str | None) -> None:
        scans.append((root_id, by))

    await ThenScan(queue=job_queue, first=FirstBenchmark(), scan=scan)(job_id)

    assert scans == []


@pytest.mark.parametrize("everything", [False, True], ids=["skipped", "cancel all"])
async def test_a_folder_is_read_after_a_skipped_run_and_not_after_everything_was_canceled(
    job_queue: JobQueue, everything: bool
) -> None:
    """Cancel all takes a waiting scan, so it takes the one the run was holding too."""
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    job_id = await job_queue.enqueue(BENCHMARK, {"root_id": "root-1", "scan": True})
    scans: list[str] = []

    async def scan(root_id: str, _by: str | None) -> None:
        scans.append(root_id)

    first = FirstBenchmark()
    first.now(benchmark.AutomaticRun(job_id=job_id, state="waiting", said="Waiting."))
    then = ThenScan(
        queue=job_queue,
        first=first,
        scan=scan,
        called_off=lambda: job_queue.called_off("scan"),
    )
    job_queue.listen_for_settled(BENCHMARK, then)

    if everything:
        await job_queue.cancel_everything()
    else:
        await job_queue.cancel(job_id)

    assert scans == ([] if everything else ["root-1"])
    assert first.run is not None and not first.run.going
    said = benchmark.failed_sentence(benchmark.STOPPED) if everything else benchmark.SKIPPED
    assert first.run.said == said


# --- the queue to itself, and a real first folder with files -------------------------------------


async def test_an_ordinary_job_queued_beside_a_running_benchmark_stays_queued(
    job_queue: JobQueue,
) -> None:
    """The benchmark measures the machine, so nothing runs beside it: a job queued ahead of it
    waits, and so does one queued while it runs, until it has settled."""
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    register_handler("ordinary", _nothing, name="Doing something ordinary")
    ahead = await job_queue.enqueue("ordinary", {})
    bench = await job_queue.enqueue(BENCHMARK, {})

    first = await job_queue.claim("worker-one")
    assert first is not None and first.id == bench, "it goes first, ahead of older work"
    assert await job_queue.claim("worker-two") is None, "nothing beside it while it runs"
    await job_queue.enqueue("ordinary", {"later": True})
    assert await job_queue.claim("worker-two") is None

    await job_queue.complete(bench, "worker-one")
    after = await job_queue.claim("worker-two")
    assert after is not None and after.id == ahead


def _files(client: TestClient) -> int:
    db = client.app.state.database.path  # type: ignore[attr-defined]
    with sqlite3.connect(db) as connection:  # nosemgrep: sift-no-database-driver-outside-kernel
        return int(connection.execute("SELECT COUNT(*) FROM assets").fetchone()[0])


def _worked(client: TestClient) -> dict[str, str]:
    """Every job other than the benchmark that a worker has taken (running, done or failed), by id."""
    db = client.app.state.database.path  # type: ignore[attr-defined]
    with sqlite3.connect(db) as connection:  # nosemgrep: sift-no-database-driver-outside-kernel
        return {
            str(job_id): f"{kind}:{state}"
            for job_id, kind, state in connection.execute(
                "SELECT id, type, state FROM jobs"
                " WHERE type != ? AND state NOT IN ('queued', 'paused')",
                (BENCHMARK,),
            )
        }


@pytest.fixture
def booted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first_folder_benchmarks: None
) -> Iterator[tuple[TestClient, threading.Event]]:
    """The application with its workers, and a planted measurement the test lets end."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    release = threading.Event()

    async def measuring(**_kwargs: object) -> Measurement:
        await asyncio.to_thread(release.wait, 60)
        return a_measurement()

    async def no_clip(*_args: object) -> Path:
        raise OSError("no clip here")

    async def apart(*_args: object, **_kwargs: object) -> measure_together.Together:
        return measure_together.Together()

    monkeypatch.setattr(selftest, "measure", measuring)
    monkeypatch.setattr(measure_encoder, "build_source", no_clip)
    monkeypatch.setattr(measure_together, "run", apart)
    with TestClient(create_app()) as client:
        try:
            yield client, release
        finally:
            # Let the planted run end before the application stops, or a failing test waits on it.
            release.set()
    get_settings.cache_clear()


def _until(check: Callable[[], bool], seconds: float = 30) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.1)
    return False


def test_nothing_of_the_first_folder_is_read_until_the_benchmark_settles(
    booted: tuple[TestClient, threading.Event], tmp_path: Path
) -> None:
    """The add also queues `library_reconcile`, which beside the benchmark would import the folder
    under it and measure the device busy."""
    client, release = booted
    _sign_in(client, "admin")
    folder = tmp_path / "first"
    folder.mkdir()
    for index in range(3):
        (folder / f"still-{index}.png").write_bytes(png_bytes(bytes([0, index, 7, 9])))

    before = set(_worked(client))  # the boot's own upkeep, taken before the folder was added
    added = client.post(ROOTS, json={"abs_path": str(folder)})
    assert added.status_code == 201, added.text
    assert _until(lambda: client.get("/api/performance/benchmark").json()["state"] == "running")

    held = client.get("/api/performance/benchmark").json()
    assert held["held"] == benchmark.HELD
    time.sleep(2)  # long enough for a free worker to have taken the reconcile, were it allowed
    assert _files(client) == 0, "nothing of the folder is read while the device is measured"
    beside = {key: one for key, one in _worked(client).items() if key not in before}
    assert beside == {}, "no job is taken beside the benchmark"

    release.set()
    assert _until(lambda: client.get("/api/performance/benchmark").json()["state"] == "set")
    assert _until(lambda: _files(client) == 3), "the files arrive once the run has settled"
    assert client.get("/api/performance/benchmark").json()["held"] is None


# --- the queue drained ---------------------------------------------------------------------------


async def test_a_run_pauses_what_is_running_and_starts_it_again_after(
    job_queue: JobQueue,
) -> None:
    """A job that hears the pause stops and is started again after; one that does not is named,
    and the seconds the run waited are kept."""
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    register_handler("listens", _nothing, name="Listening for a pause")
    register_handler("ignores", _nothing, name="Ignoring a pause")
    listens = await job_queue.enqueue("listens", {})
    ignores = await job_queue.enqueue("ignores", {})
    for worker in ("worker-a", "worker-b"):
        assert await job_queue.claim(worker) is not None
    bench_id = await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    bench = await job_queue.claim("worker-c")
    assert bench is not None and bench.id == bench_id
    context = JobContext(job=bench, worker_id="worker-c", queue=job_queue)
    listener = await job_queue.get(listens)
    assert listener is not None and listener.claimed_by is not None

    async def hears_it() -> None:
        await asyncio.sleep(0.3)
        await job_queue.pause_running(listens, str(listener.claimed_by), "asked")

    heard = asyncio.create_task(hears_it())
    drained = await drain(context, wait=1.0)
    await heard

    assert sorted(drained.asked) == sorted([listens, ignores])
    assert drained.paused == 1 and drained.kept_running == ["Ignoring a pause"]
    assert 0.3 <= drained.waited < EVENTUALLY_SECONDS
    assert drained.said() == [
        f"Sift paused 1 task while it measured, waited {round(drained.waited)} s for the ones "
        "running to stop, and started it again after.",
        "1 task couldn't be paused and ran beside the benchmark: Ignoring a pause.",
    ]

    await undrain(job_queue, drained)

    started_again = await job_queue.get(listens)
    still = await job_queue.get(ignores)
    assert started_again is not None and started_again.state is JobState.QUEUED
    assert still is not None and still.state is JobState.RUNNING, "its pause is withdrawn"


async def test_what_a_run_paused_is_started_by_the_boot_after_a_run_cut_short(
    job_queue: JobQueue,
) -> None:
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    register_handler("listens", _nothing, name="Listening for a pause")
    listens = await job_queue.enqueue("listens", {})
    assert await job_queue.claim("worker-a") is not None
    await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    bench = await job_queue.claim("worker-c")
    assert bench is not None

    await drain(JobContext(job=bench, worker_id="worker-c", queue=job_queue), wait=0)
    await job_queue.pause_running(listens, "worker-a", "asked")

    assert await job_queue.resume_after_benchmark() == [listens]


async def test_a_run_pauses_the_waiting_work_it_holds_back_and_its_end_starts_it_again(
    job_queue: JobQueue,
) -> None:
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    register_handler("ordinary", _nothing, name="Doing something ordinary")
    waiting = await job_queue.enqueue("ordinary", {"n": 1})
    later = await job_queue.enqueue("ordinary", {"n": 2}, run_after=int(time.time()) + 3600)
    theirs = await job_queue.enqueue("ordinary", {"n": 3})
    assert await job_queue.pause(theirs)
    await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    bench = await job_queue.claim("worker-c")
    assert bench is not None

    drained = await drain(JobContext(job=bench, worker_id="worker-c", queue=job_queue), wait=0)

    async def state(job_id: str) -> JobState | None:
        row = await job_queue.get(job_id)
        return None if row is None else row.state

    assert drained.paused == 1 and await state(waiting) is JobState.PAUSED
    assert drained.said() == ["Sift paused 1 task while it measured and started it again after."]
    assert drained.holding() == "Sift paused 1 task until the benchmark is done."
    assert tasks_said(2779) == "2,779 tasks"
    assert await state(later) is JobState.QUEUED
    await undrain(job_queue, drained)
    assert await state(waiting) is JobState.QUEUED
    assert await state(theirs) is JobState.PAUSED, "a person's pause is theirs"


def test_the_note_says_how_long_the_last_run_of_its_kind_took_here() -> None:
    assert benchmark.running_said(last=724.0) == (
        "Benchmarking the computer running Sift so Sift can make the best use of it. "
        "The last benchmark here took about 12 minutes."
    )
    assert benchmark.running_said(last=1.2).endswith("took under a minute.")
    assert benchmark.running_said(last=None) == benchmark.RUNNING
    assert "One to three minutes" not in benchmark.RUNNING


@pytest.mark.parametrize("finished", [True, False], ids=["finished", "failed"])
async def test_a_finished_run_keeps_its_length_and_one_that_failed_does_not(
    temp_db: Database, job_queue: JobQueue, finished: bool
) -> None:
    failed = None if finished else "the video encoder couldn't be run"
    runner = Measures(a_measurement() if finished else Measurement(cores=8, failed=failed))
    _first, _hub, go = await a_run(temp_db, job_queue, None, runner=runner)
    try:
        await go()
    except JobFailedPermanently:
        assert not finished
    assert (benchmark.WHOLE_RUN in runner.lengths) is finished


async def test_a_run_with_nothing_running_waits_for_nothing(
    job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = RecordedAsyncio()
    monkeypatch.setattr(benchmark, "asyncio", recorded)
    register_handler(
        BENCHMARK, _nothing, name="Benchmarking the computer running Sift", exclusive=True
    )
    await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    bench = await job_queue.claim("worker-c")
    assert bench is not None

    drained = await drain(JobContext(job=bench, worker_id="worker-c", queue=job_queue))

    assert drained.asked == [] and drained.said() == [] and recorded.slept == []


# --- a first folder's first part, and the full run once nothing waits ----------------------------

WORK = "stand_in_task"


class Watches(Measures):
    def __init__(self, measurement: Measurement | None, queue: JobQueue) -> None:
        super().__init__(measurement)
        self.queue = queue
        self.seen: list[str | None] = []

    async def run(self, *, since: float | None = None) -> None:
        self.seen += [job.note for job in await self.queue.newest_of(BENCHMARK, limit=1)]
        await super().run(since=since)


async def test_a_press_while_a_first_part_waits_queues_the_whole_run(job_queue: JobQueue) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    await job_queue.enqueue(BENCHMARK, {"root_id": "r", "scan": True, benchmark.FIRST_PART: True})

    assert await ask_for_run(job_queue, requested_by="admin-1") is not None
    assert await _waiting(job_queue, BENCHMARK) == 2


@pytest.mark.parametrize("suited", [False, True], ids=["set", "already suited"])
async def test_a_first_folder_s_run_is_the_whole_one_and_nothing_is_left_for_later(
    temp_db: Database, job_queue: JobQueue, suited: bool
) -> None:
    runner = Watches(a_measurement(), job_queue)
    payload = {"root_id": "root-1", "scan": True}
    first, hub, go = await a_run(temp_db, job_queue, None, runner=runner, payload=payload)
    advice = selftest.recommend(a_measurement(), current={})
    if suited:
        admin = await create_user(temp_db, Role.ADMIN)
        await hub.apply(admin, {one.key: one.suggested for one in advice})

    await go()

    assert runner.parts == [False] and benchmark.WHOLE_RUN in runner.lengths
    assert runner.seen == [f"{benchmark.MEASURING_FIRST} {benchmark.HELD}"]
    for one in advice:
        assert (measured.number(one.key) or 0) == one.suggested, "previews too: it measured them"
    assert first.run is not None
    ended = benchmark.AGREED if suited else benchmark.moved_sentence(first.run.changes)
    assert first.run.said == ended, "no run is said to come later"
    job = await job_queue.get(first.run.job_id)
    assert job is not None and job.note == first.run.said


@pytest.mark.parametrize("payload", [{benchmark.PRESSED: True}, {benchmark.QUIET: True}])
async def test_a_run_begun_while_other_programs_are_busy_says_it_may_not_count(
    temp_db: Database,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
    payload: dict[str, object],
) -> None:
    monkeypatch.setattr(device_load.READER, "busy", True)
    runner = Watches(a_measurement(), job_queue)
    runner.is_measured = runner.to_come = True
    _first, _hub, go = await a_run(temp_db, job_queue, None, runner=runner, payload=payload)

    await go()

    assert runner.seen == [f"{benchmark.RUNNING} {benchmark.MAY_NOT_COUNT}"]


async def test_the_full_run_moves_automatic_only_and_holds_no_folder(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = Watches(a_measurement(), job_queue)
    runner.is_measured = runner.to_come = True
    payload = {benchmark.QUIET: True}
    first, hub, go = await a_run(temp_db, job_queue, None, runner=runner, payload=payload)
    admin = await create_user(temp_db, Role.ADMIN)
    await hub.apply(admin, {selftest.WORKER_COUNT_KEY: 5})

    await go()

    assert runner.parts == [False]
    assert runner.seen == [benchmark.RUNNING], "no folder waits for it"
    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 5, "a person's value is theirs"
    previews = next(
        one
        for one in selftest.recommend(a_measurement(), current={})
        if one.key == selftest.GENERATION_LIMIT_KEY
    )
    assert measured.number(selftest.GENERATION_LIMIT_KEY) == previews.suggested
    assert first.run is not None and first.run.state == "set" and not first.run.holds
    moved = {one.key for one in first.run.changes}
    assert selftest.GENERATION_LIMIT_KEY in moved and selftest.WORKER_COUNT_KEY not in moved


async def test_a_full_run_after_a_press_measured_it_runs_nothing(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = Measures(a_measurement())
    runner.is_measured = True
    first, _hub, go = await a_run(
        temp_db, job_queue, None, runner=runner, payload={benchmark.QUIET: True}
    )

    await go()

    assert runner.parts == []
    assert first.run is not None and first.run.state == "already" and not first.run.holds


async def test_a_folder_added_while_the_full_run_waits_stops_it_and_asks_again_later(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    trigger, first = await a_trigger(
        tmp_path, job_queue, folders=2, measured=True, on=KNOWN_SHARE, remote=True
    )
    runner = trigger._runner
    stopped = await job_queue.enqueue(BENCHMARK, {benchmark.QUIET: True})
    await job_queue.cancel(stopped)
    pressed = await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    waiting = await job_queue.enqueue(BENCHMARK, {benchmark.QUIET: True})

    await trigger("root-2", "admin-1", True)

    states = {}
    for one in (stopped, pressed, waiting):
        job = await job_queue.get(one)
        assert job is not None
        states[one] = job.state
    assert states == {
        stopped: JobState.CANCELED,
        pressed: JobState.QUEUED,
        waiting: JobState.CANCELED,
    }
    said = f"{benchmark.FOLDER_ADDED} {benchmark.AGAIN}"
    assert first.run is not None
    assert (first.run.state, first.run.said, first.run.holds) == ("gave_way", said, False)
    kept = await runner.rates()
    assert kept is not None and not kept.whole_stopped, "asked again the next time nothing waits"


async def _finish(queue: JobQueue, worker: str) -> None:
    claimed = await queue.claim(worker)
    assert claimed is not None
    await queue.complete(claimed.id, worker)


async def test_the_full_run_is_asked_for_once_the_first_time_nothing_waits(
    tmp_path: Path, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    register_handler(WORK, _nothing, name="A stand-in task")
    store = await a_store(tmp_path)
    runner = a_runner(tmp_path, store)
    first = FirstBenchmark()
    quiet = WhenQuiet(
        runner=runner,
        queue=job_queue,
        first=first,
        kinds=lambda: [WORK, BENCHMARK],
        since_input=_nobody,
    )
    quiet.listen()
    job_queue.listen_for_settled(BENCHMARK, quiet.ended)

    await job_queue.enqueue(WORK)
    await _finish(job_queue, "w1")
    assert await _waiting(job_queue, BENCHMARK) == 0, "a device never measured has no rest to run"

    quick = MachineRates.from_measurement(a_machine().profile, a_measurement(), now=0)
    await store.save(dataclasses.replace(quick, first_part=True))
    await job_queue.enqueue(WORK)
    await job_queue.enqueue(WORK)
    one = await job_queue.claim("w1")
    two = await job_queue.claim("w2")
    assert one is not None and two is not None
    due = job_queue.due_by_type
    counted: list[bool] = []

    async def counting() -> dict[str, int]:
        counted.append(True)
        return await due()

    monkeypatch.setattr(job_queue, "due_by_type", counting)
    await job_queue.complete(one.id, "w1")
    assert counted == [], "while a task runs, the queue's tally is never read"
    monkeypatch.setattr(job_queue, "due_by_type", due)
    assert await _waiting(job_queue, BENCHMARK) == 0, "a task still running"
    await job_queue.enqueue(WORK)
    await job_queue.complete(two.id, "w2")
    assert await _waiting(job_queue, BENCHMARK) == 0, "a task still waiting"
    await _finish(job_queue, "w3")

    assert await _waiting(job_queue, BENCHMARK) == 1
    assert first.run is not None
    assert (first.run.state, first.run.said, first.run.holds) == (
        "waiting",
        benchmark.RUNNING,
        False,
    )
    job = await job_queue.get(first.run.job_id)
    assert job is not None and job.payload == {benchmark.QUIET: True} and job.requested_by is None
    await job_queue.cancel(first.run.job_id)
    kept = await runner.rates()
    assert kept is not None and kept.whole_stopped, "a person's Cancel"
    await job_queue.enqueue(WORK)
    await _finish(job_queue, "w5")
    assert await _waiting(job_queue, BENCHMARK) == 0, "never again by itself"


async def test_two_tasks_ending_together_ask_for_one_full_run(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    store = await a_store(tmp_path)
    quick = MachineRates.from_measurement(a_machine().profile, a_measurement(), now=0)
    await store.save(dataclasses.replace(quick, first_part=True))
    quiet = WhenQuiet(
        runner=a_runner(tmp_path, store),
        queue=job_queue,
        first=FirstBenchmark(),
        kinds=list,
        since_input=_nobody,
    )

    await asyncio.gather(quiet("a"), quiet("b"))

    assert await _waiting(job_queue, BENCHMARK) == 1


async def _quick(tmp_path: Path) -> SelfTestRunner:
    store = await a_store(tmp_path)
    quick = MachineRates.from_measurement(a_machine().profile, a_measurement(), now=0)
    await store.save(dataclasses.replace(quick, first_part=True))
    return a_runner(tmp_path, store)


class Input:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

    def __call__(self) -> float:
        return self.seconds


async def _state(queue: JobQueue, job_id: str) -> JobState:
    job = await queue.get(job_id)
    assert job is not None
    return job.state


async def test_the_full_run_waits_for_nobody_at_the_device_and_stops_when_somebody_comes_back(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    runner = await _quick(tmp_path)
    first = FirstBenchmark()
    here = Input(30.0)
    quiet = WhenQuiet(runner=runner, queue=job_queue, first=first, kinds=list, since_input=here)
    job_queue.listen_for_settled(BENCHMARK, quiet.ended)

    await quiet.look()
    assert await _waiting(job_queue, BENCHMARK) == 0, "used half a minute ago"
    here.seconds = benchmark.AWAY_SECONDS
    await quiet.look()
    assert first.run is not None
    asked = first.run.job_id
    await quiet.look()
    assert await _state(job_queue, asked) is JobState.QUEUED, "left alone while nobody's there"

    here.seconds = 5.0
    await quiet.look()
    assert await _state(job_queue, asked) is JobState.CANCELED
    assert (first.run.state, first.run.said) == (
        "gave_way",
        f"{benchmark.IN_USE} {benchmark.AGAIN}",
    )
    stopped = await job_queue.get(asked)
    assert stopped is not None and stopped.error == first.run.said, "Activity's row says why"
    here.seconds = benchmark.AWAY_SECONDS
    await quiet.look()
    assert await _waiting(job_queue, BENCHMARK) == 1, "asked again at the next quiet moment"


@pytest.mark.parametrize(
    ("since_clip", "asks"),
    [(0.0, False), (599.0, False), (benchmark.AWAY_SECONDS, True), (None, True)],
    ids=["playing", "paused under ten minutes", "unread ten minutes", "never played"],
)
async def test_the_full_run_waits_while_a_clip_plays_from_this_sift(
    tmp_path: Path, job_queue: JobQueue, since_clip: float | None, asks: bool
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    quiet = WhenQuiet(
        runner=await _quick(tmp_path),
        queue=job_queue,
        first=FirstBenchmark(),
        kinds=list,
        since_input=Input(benchmark.AWAY_SECONDS),
        since_played=lambda: since_clip,
    )
    await quiet.look()
    assert await _waiting(job_queue, BENCHMARK) == (1 if asks else 0)


async def test_a_clip_played_during_the_full_run_stops_it_and_one_before_it_does_not(
    tmp_path: Path, job_queue: JobQueue
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    first = FirstBenchmark()
    clip = Input(benchmark.AWAY_SECONDS)
    quiet = WhenQuiet(
        runner=await _quick(tmp_path),
        queue=job_queue,
        first=first,
        kinds=list,
        since_input=Input(benchmark.AWAY_SECONDS),
        since_played=clip,
    )
    await quiet.look()
    assert first.run is not None
    asked = first.run.job_id
    clip.seconds = benchmark.AWAY_SECONDS + benchmark.LOOK_SECONDS
    await quiet.look()
    assert await _state(job_queue, asked) is JobState.QUEUED, "read before it was asked"

    clip.seconds = 2.0
    await quiet.look()
    assert await _state(job_queue, asked) is JobState.CANCELED
    assert first.run.said == f"{benchmark.PLAYING} {benchmark.AGAIN}"


def test_the_quiet_check_is_wired_to_the_players_clock(idle_app: TestClient) -> None:
    quiet = part_of_app(idle_app.app, benchmark.WHEN_QUIET)  # type: ignore[arg-type]
    player.PLAYED.now()
    since = quiet._since_played()
    assert since is not None and since < benchmark.AWAY_SECONDS


@pytest.mark.parametrize(
    ("asked", "stops"),
    [
        ({"requested_by": "admin-1"}, True),
        ({"priority": WAITED_ON_PRIORITY}, True),
        ({"priority": JUST_CHANGED_PRIORITY}, False),
        ({"priority": JUST_CHANGED_PRIORITY, "requested_by": "admin-1"}, True),
        ({"requested_by": "admin-1", "at": AT_QUIET}, False),
        ({"requested_by": "admin-1", "run_after": 4_000_000_000}, False),
        ({}, False),
    ],
    ids=[
        "a press",
        "waited on",
        "a change",
        "a change pressed",
        "for quiet hours",
        "for later",
        "Sift's own",
    ],
)
async def test_work_a_person_asks_for_stops_the_full_run_and_sifts_own_does_not(
    tmp_path: Path, job_queue: JobQueue, asked: dict[str, Any], stops: bool
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    register_handler(WORK, _nothing, name="A stand-in task")
    first = FirstBenchmark()
    quiet = WhenQuiet(
        runner=await _quick(tmp_path),
        queue=job_queue,
        first=first,
        kinds=list,
        since_input=_nobody,
    )
    await quiet.look()
    assert first.run is not None
    run = first.run.job_id

    await job_queue.enqueue(WORK, **asked)
    await quiet.look()

    assert (await _state(job_queue, run) is JobState.CANCELED) is stops
    if stops:
        assert first.run.said == f"{benchmark.ASKED_FOR} {benchmark.AGAIN}"


async def test_a_full_run_cut_off_by_a_restart_or_a_shutdown_is_asked_for_again(
    tmp_path: Path, temp_db: Database, job_queue: JobQueue
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    runner = await _quick(tmp_path)

    def booted() -> tuple[JobQueue, WhenQuiet]:
        queue = JobQueue(temp_db)
        quiet = WhenQuiet(
            runner=runner, queue=queue, first=FirstBenchmark(), kinds=list, since_input=_nobody
        )
        queue.listen_for_settled(BENCHMARK, quiet.ended)
        return queue, quiet

    queue, quiet = booted()
    await quiet.look()
    assert await queue.claim("before-the-crash") is not None
    queue, quiet = booted()
    await recover(queue)
    await quiet.look()
    assert await _waiting(queue, BENCHMARK) == 1, "asked again after the crash"

    assert await queue.claim("before-the-shutdown") is not None
    await queue.release_running()
    queue, quiet = booted()
    await quiet.look()
    assert await _waiting(queue, BENCHMARK) == 1 and await runner.whole_due()


@pytest.mark.parametrize("here", [True, False], ids=["failed here", "failed by a restart"])
async def test_a_full_run_that_failed_by_itself_is_not_started_again(
    tmp_path: Path, job_queue: JobQueue, here: bool
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    register_handler(WORK, _nothing, name="A stand-in task")
    runner = await _quick(tmp_path)
    first = FirstBenchmark()
    quiet = WhenQuiet(runner=runner, queue=job_queue, first=first, kinds=list, since_input=_nobody)
    await quiet.look()
    claimed = await job_queue.claim("worker-one")
    assert claimed is not None
    said = benchmark.failed_sentence(benchmark.TOO_BUSY)
    if here:
        first.now(benchmark.AutomaticRun(job_id=claimed.id, state="failed", said=said))
    else:
        first.run = None
    await job_queue.fail(claimed.id, "worker-one", said, permanent=True)
    await quiet.ended("not-a-job")
    await quiet.ended(await job_queue.enqueue(WORK))

    await quiet.ended(claimed.id)

    assert await runner.whole_due() is not here


async def test_the_quiet_moment_is_looked_for_on_a_clock_and_a_failed_look_is_not_the_end(
    tmp_path: Path, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    quiet = WhenQuiet(
        runner=await _quick(tmp_path),
        queue=job_queue,
        first=FirstBenchmark(),
        kinds=list,
        since_input=_nobody,
    )
    stop = asyncio.Event()
    looks: list[int] = []
    look = quiet.look

    async def looking() -> None:
        looks.append(1)
        if len(looks) == 1:
            raise sqlite3.OperationalError("the database isn't open")
        await look()
        stop.set()

    monkeypatch.setattr(quiet, "look", looking)
    await asyncio.wait_for(quiet.keep_looking(stop, every=0.01), EVENTUALLY_SECONDS)

    assert len(looks) == 2 and await _waiting(job_queue, BENCHMARK) == 1


async def test_a_setting_from_a_stage_cut_short_is_only_suggested(
    temp_db: Database, job_queue: JobQueue
) -> None:
    runner = Measures(a_measurement())
    runner.unsure = frozenset({selftest.WORKER_COUNT_KEY})
    first, hub, go = await a_run(temp_db, job_queue, None, runner=runner)

    await go()

    assert await hub.get_app(selftest.WORKER_COUNT_KEY) == 0
    assert first.run is not None
    assert selftest.WORKER_COUNT_KEY not in {one.key for one in first.run.changes}
    assert first.run.changes, "the rest is set"
