# SPDX-License-Identifier: AGPL-3.0-or-later
"""Other programs' load, read with Sift's own work taken out, and the rule that judges it."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import device_load
from sift.kernel import subprocess as tools
from sift.kernel.device_load import (
    BUSY_ENGINE,
    BUSY_PROCESSOR,
    LEAST_SECONDS,
    LOW_MEMORY,
    QUIET_SECONDS,
    DeviceLoad,
    Load,
    Program,
    Programs,
    SystemSide,
    busiest_other,
    is_virtual_machine,
    others_engines,
    used_since,
)
from sift.testing.logs import uncached_log
from sift.testing.tools import ON_WINDOWS, REAL_PYTHON

WINDOWS_ONLY = pytest.mark.skipif(not ON_WINDOWS, reason="the readings are Windows' own")


def _engine(pid: int, eng: int, kind: str, luid: str = "0x0_0x1") -> str:
    return f"pid_{pid}_luid_{luid}_phys_0_eng_{eng}_engtype_{kind}"


def test_each_engine_adds_up_other_programs_and_leaves_sifts_out() -> None:
    found = others_engines(
        [
            (_engine(10, 0, "3D"), 20.0),
            (_engine(11, 0, "3D"), 15.0),
            (_engine(99, 0, "3D"), 60.0),
            (_engine(10, 1, "3D"), 5.0),
            (_engine(12, 3, "VideoEncode"), 70.0),
            (_engine(13, 3, "VideoEncode"), 50.0),
            ("not an engine", 90.0),
        ],
        {99},
    )
    assert found == {"3D": 35.0, "VideoEncode": 100.0}


def test_a_reading_is_busy_over_any_line_and_quiet_only_under_half_of_every_one() -> None:
    assert Load(processor=BUSY_PROCESSOR, own=0).busy() == ["processor"]
    assert Load(processor=0, own=90, engines={"3D": BUSY_ENGINE}).busy() == ["graphics"]
    assert Load(processor=0, own=0, memory_free=LOW_MEMORY - 1).busy() == ["memory"]
    assert Load(processor=BUSY_PROCESSOR / 2 - 1, own=80).quiet() is True
    assert Load(processor=BUSY_PROCESSOR / 2, own=0).quiet() is False
    assert Load(processor=0, own=0, memory_free=LOW_MEMORY * 1.2).quiet() is False
    # What Sift holds is no other program's: it is counted with what is free.
    held = LOW_MEMORY - 1
    assert Load(processor=0, own=0, memory_free=1, memory_own=held).busy() == []
    assert Load(processor=0, own=0, memory_free=1, memory_own=held).quiet() is False
    assert Load(processor=0, own=0, memory_free=1, memory_own=LOW_MEMORY * 1.5).quiet() is True


class _Api:
    """Cumulative processor times and the other readings, as a test moves them."""

    def __init__(self) -> None:
        self.busy, self.total, self.own, self.memory = 0, 0, 0, 50.0
        self.held: dict[int, float] = {}
        self.instances: list[tuple[str, float]] | None = []
        self.interrupts = 0
        self.services: dict[tuple[int, int], int] = {}
        self.machines: dict[tuple[int, int], int] = {}
        self.refuses = 0
        self.engine_reads = 0
        self.slow = 0.0
        self.session: Programs = {}
        self.listings = 0
        self.front = 0

    def programs(self) -> Programs:
        self.listings += 1
        return dict(self.session)

    def in_front(self) -> int:
        return self.front

    def uses(self, pid: int, used: int, parent: int = 1) -> None:
        """A program of the session works on."""
        was = self.session.get((pid, pid), Program(0, parent))
        self.session[pid, pid] = Program(was.used + used, parent)

    def own_time(self) -> int:
        return self.own

    def process_time(self, handle: int) -> int:
        return 0

    def system_times(self) -> tuple[int, int]:
        return self.busy, self.total

    def system_side(self) -> SystemSide | int:
        if self.refuses:
            return self.refuses
        return SystemSide(self.interrupts, dict(self.services), dict(self.machines))

    def memory_free(self) -> float:
        return self.memory

    def memory_held(self, ids: Iterable[int]) -> float:
        return sum(self.held.get(one, 0.0) for one in ids)

    def engines(self) -> list[tuple[str, float]] | None:
        self.engine_reads += 1
        if self.slow:
            time.sleep(self.slow)
        return self.instances

    def advance(self, *, busy: int, own: int, total: int = 1000) -> None:
        self.busy += busy
        self.own += own
        self.total += total


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _reader(api: _Api, clock: Callable[[], float] = time.monotonic) -> DeviceLoad:
    """A reader whose readings a test takes one after another, with no wait between them."""
    return DeviceLoad(lambda: api, clock, least=0.0)


@pytest.fixture
def no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools, "tools_time", lambda: (0, frozenset()))


def test_sifts_own_processor_time_is_taken_out_of_the_whole(no_tools: None) -> None:
    api = _Api()
    reader = _reader(api)
    assert reader.read() is None, "the first reading has nothing to measure from"
    api.advance(busy=700, own=400)
    load = reader.read()
    assert load is not None
    assert (load.processor, load.own) == (30.0, 40.0)
    # Sift's count running ahead of the device's never makes others negative.
    api.advance(busy=100, own=300)
    load = reader.read()
    assert load is not None and load.processor == 0.0
    # A clock that did not move measures nothing.
    api.advance(busy=0, own=0, total=0)
    assert reader.read() is None


#: A window with only Sift working, in tenths of a percent of the device: Sift's own, the kernel,
#: interrupts, two services that work when Sift's tools start, and every other program.
_SIFT, _KERNEL, _INTERRUPTS, _SERVICES, _REST = 787, 38, 13, (65, 46), 37


def _only_sift_works(api: _Api, *, kernel: int = _KERNEL, person: int = 0) -> None:
    """One reading of that window, with `person` taken by another program from Sift's share."""
    api.interrupts += _INTERRUPTS
    for pid, used in ((4, kernel), (100, _SERVICES[0]), (101, _SERVICES[1])):
        api.services[pid, 1] = api.services.get((pid, 1), 0) + used
    system = _INTERRUPTS + kernel + sum(_SERVICES)
    own = min(_SIFT, 1000 - system - _REST - person)
    api.advance(busy=own + system + _REST + person, own=own)


def test_the_systems_work_for_sift_is_never_another_program(no_tools: None) -> None:
    api = _Api()
    reader = _reader(api, _Clock())
    reader.read()
    _only_sift_works(api)
    load = reader.read()
    assert load is not None
    assert (load.own, round(load.system, 1), round(load.processor, 1)) == (78.7, 16.2, 3.7)
    assert load.said()["processor_system"] == 16.2
    assert "processor_machines" not in load.said()
    # The kernel far over the line, for ten minutes of readings: still nobody else's work.
    for _ in range(200):
        _only_sift_works(api, kernel=300)
        assert reader.tick(acting=True) is False


def test_a_persons_heavy_program_is_caught_in_two_readings_while_sift_works(
    no_tools: None,
) -> None:
    api = _Api()
    reader = _reader(api, _Clock())
    reader.read()
    for _ in range(5):
        _only_sift_works(api)
        assert reader.tick(acting=True) is False
    # Six threads of sixteen. No reading names the program: one that starts and ends between two
    # readings, as a compiler's do, is caught the same way.
    _only_sift_works(api, person=375)
    assert reader.tick(acting=True) is False
    _only_sift_works(api, person=375)
    assert reader.tick(acting=True) is True
    assert reader.over == ["processor"]


def test_a_virtual_machine_is_caught_and_said_as_its_own_number(
    no_tools: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, device_load)
    api = _Api()
    reader = _reader(api, _Clock())
    reader.read()
    with capture_logs() as logs:
        for _ in range(2):
            api.machines[200, 1] = api.machines.get((200, 1), 0) + 400
            _only_sift_works(api, person=400)
            reader.tick(acting=True)
    (line,) = logs
    assert line["event"] == "device_load.others_busy"
    said = (line["processor_others"], line["processor_machines"], line["processor_system"])
    assert said == (43.7, 40.0, 16.2)


def test_the_line_says_the_busiest_other_program_and_the_tasks_running(
    no_tools: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, device_load)
    api, clock = _Api(), _Clock()
    reader = _reader(api, clock)
    reader.tasks_running = lambda: 3
    api.front = 70
    reader.tick(acting=True)
    api.advance(busy=100, own=0)
    reader.tick(acting=True)
    assert api.listings == 0, "nothing is listed while the device is quiet"
    with capture_logs() as logs:
        for _ in range(2):
            api.uses(70, 300)
            api.uses(71, 100)
            api.advance(busy=500, own=100)
            reader.tick(acting=True)
        for _ in range(4):
            clock.now += device_load.SHADOW_EVERY / 4
            api.uses(71, 200)
            api.advance(busy=500, own=100)
            reader.tick(acting=True)
    said = [
        (one["event"].removeprefix("device_load."), one["busiest_other"], one["busiest_other_kind"])
        for one in logs
    ]
    assert said == [
        ("others_busy", 30.0, "in_front"),
        ("others_still_busy", 20.0, "in_background"),
    ]
    assert {one["tasks_running"] for one in logs} == {3}
    assert api.listings == 3, "one a line, and the one the first is measured from"
    assert "70" not in str(logs) and "71" not in str(logs), "no program is named"


def test_a_programs_kind_is_read_from_what_started_it() -> None:
    sift, tool, helper, browser, page = 10, 11, 12, 20, 21
    before = {
        (sift, 1): Program(0, 1),
        (tool, 2): Program(0, sift),
        (helper, 3): Program(0, tool),
        (browser, 1): Program(0, 1),
        (page, 2): Program(0, browser),
    }

    def of(pid: int, created: int, *, front: int = 0) -> object:
        now = dict(before)
        now[pid, created] = Program(50, before.get((pid, created), Program(0, sift)).parent)
        return busiest_other(before, now, {sift, tool}, front)

    assert of(helper, 3) == (50, "started_by_sift")
    assert of(page, 2, front=browser) == (50, "in_front"), "a part of the program in front"
    assert of(browser, 1, front=page) == (50, "in_front")
    assert of(browser, 1) == (50, "in_background")
    assert of(tool, 2) is None, "Sift's own is not looked at"
    # Its parent's id now belongs to a process younger than it: Sift did not start it.
    assert of(30, 0) == (50, "in_background")
    assert busiest_other(before, before, set(), 0) is None


def test_a_new_process_counts_whole_and_sifts_own_never() -> None:
    last = {(4, 1): 100, (7, 1): 500, (9, 1): 50}
    now = {(4, 1): 130, (7, 2): 20, (9, 1): 90}
    # 30 of the kernel and 20 of an id used again; 9 is Sift's.
    assert used_since(last, now, {9}) == 50


def test_a_refused_reading_is_said_once_and_never_calls_the_processor_busy(
    no_tools: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, device_load)
    api = _Api()
    api.refuses = -0x3FFFFFDE  # STATUS_ACCESS_DENIED, as Windows returns it
    reader = _reader(api, _Clock())
    with capture_logs() as logs:
        reader.read()
        for _ in range(3):
            api.advance(busy=900, own=100)
            assert reader.tick(acting=True) is False
    assert [(one["event"], one["error"]) for one in logs] == [
        ("device_load.processor_unreadable", "0xC0000022")
    ]
    assert reader.latest is not None and reader.latest.processor == 0.0
    # Readable again: the first such reading has nothing to measure the system's side from.
    api.refuses = 0
    for expected in (0.0, 80.0):
        api.advance(busy=900, own=100)
        load = reader.read()
        assert load is not None and load.processor == expected


def test_off_windows_there_is_nothing_to_read() -> None:
    reader = DeviceLoad(lambda: None)
    assert reader.read() is None
    assert reader.tick(acting=True) is False


def test_a_slow_graphics_read_is_taken_only_every_few_readings(no_tools: None) -> None:
    api = _Api()
    api.instances = [(_engine(5, 0, "3D"), 40.0)]
    api.slow = (device_load.SLOW_ENGINE_MS + 5) / 1000
    reader = _reader(api)
    for _ in range(device_load.ENGINE_EVERY + 1):
        api.advance(busy=0, own=0)
        reader.read()
    assert api.engine_reads == 2
    assert reader.latest is not None and reader.latest.engines == {"3D": 40.0}
    api.instances = None
    api.slow = 0
    for _ in range(device_load.ENGINE_EVERY):
        api.advance(busy=0, own=0)
        reader.read()
    assert reader.latest is not None and reader.latest.engines == {}


def test_two_busy_readings_step_back_and_a_quiet_minute_comes_back(
    no_tools: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, device_load)
    api = _Api()
    clock = _Clock()
    reader = _reader(api, clock)
    reader.tick(acting=False)
    api.advance(busy=500, own=100)
    assert reader.tick(acting=False) is False, "one spike is not busy"
    api.advance(busy=100, own=0)
    assert reader.tick(acting=False) is False, "a quiet reading starts the count again"
    with capture_logs() as logs:
        for _ in range(2):
            api.advance(busy=500, own=100)
            busy = reader.tick(acting=False)
    assert busy is True
    assert [(one["event"], one["processor_others"], one["acting"]) for one in logs] == [
        ("device_load.others_busy", 40.0, False)
    ]
    # Quiet, then busy again before the minute: still stepped back, and the minute starts over.
    api.advance(busy=50, own=0)
    reader.tick(acting=False)
    clock.now += QUIET_SECONDS - 1
    api.advance(busy=500, own=0)
    assert reader.tick(acting=False) is True
    api.advance(busy=50, own=0)
    reader.tick(acting=False)
    clock.now += QUIET_SECONDS - 1
    api.advance(busy=50, own=0)
    assert reader.tick(acting=False) is True
    clock.now += 1
    api.advance(busy=50, own=0)
    with capture_logs() as logs:
        assert reader.tick(acting=True) is False
    assert [(one["event"], one["acting"]) for one in logs] == [("device_load.others_quiet", True)]


def test_a_busy_hour_writes_a_line_a_minute_and_quiet_says_how_long_it_lasted(
    no_tools: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    uncached_log(monkeypatch, device_load)
    api = _Api()
    clock = _Clock()
    reader = _reader(api, clock)
    reader.tick(acting=False)
    for _ in range(2):
        api.advance(busy=500, own=100)
        reader.tick(acting=False)
    assert reader.over == ["processor"]
    with capture_logs() as logs:
        for step in range(1200):
            clock.now += 3
            # Over the line, then under it but not quiet: the spell holds and keeps what it was over.
            api.advance(busy=500 if step % 2 else 300, own=100)
            reader.tick(acting=False)
    assert reader.over == ["processor"]
    lines = [one for one in logs if one["event"] == "device_load.others_still_busy"]
    assert len(lines) == 3600 / device_load.SHADOW_EVERY
    first = lines[0]
    assert (first["busy_seconds"], first["readings"], first["acting"]) == (60, 20, False)
    assert first["processor_others"] == 30.0
    assert lines[-1]["busy_seconds"] == 3600
    with capture_logs() as logs:
        for _ in range(21):
            clock.now += 3
            api.advance(busy=50, own=0)
            reader.tick(acting=False)
    assert [one["busy_seconds"] for one in logs if one["event"].endswith("quiet")] == [3663]
    assert reader.over == []


def test_several_readings_sum_to_the_mean_the_peaks_and_the_least_memory() -> None:
    held = device_load.summed([Load(0, 0, memory_free=5, memory_own=60), Load(0, 0, memory_free=9)])
    assert (held.memory_free, held.memory_own) == (9, 0), "where other programs left the least"
    one = Load(processor=10, own=2, engines={"3D": 50.0}, memory_free=40, cost_ms=1)
    two = Load(processor=30, own=4, engines={"3D": 20.0, "VideoEncode": 70.0}, memory_free=30)
    both = device_load.summed([one, two])
    system = device_load.summed([Load(0, 0, system=4, machines=2), Load(0, 0, system=8)])
    assert (system.system, system.machines) == (6, 1)
    assert (both.processor, both.own, both.memory_free, both.cost_ms) == (20.0, 3.0, 30, 1)
    assert both.engines == {"3D": 50.0, "VideoEncode": 70.0}


@pytest.mark.parametrize(
    ("holder", "busy"), [("another program", True), ("Sift", False), ("one of Sift's tools", False)]
)
def test_low_memory_is_busy_only_while_other_programs_hold_it(
    holder: str, busy: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools, "tools_time", lambda: (0, frozenset({77})))
    api = _Api()
    api.memory = LOW_MEMORY - 1
    api.held = {{"another program": 5, "Sift": os.getpid()}.get(holder, 77): 60.0}
    reader = _reader(api)
    for _ in range(3):
        api.advance(busy=0, own=0)
        reader.tick(acting=True)
    assert reader.busy is busy
    assert reader.latest is not None
    assert reader.latest.said()["memory_sift"] == (0.0 if busy else 60.0)


def test_a_reading_too_soon_after_the_last_judges_nothing_and_measures_nothing(
    no_tools: None,
) -> None:
    """A turbo or eco press wakes the pool, and a program starting fills the moment since."""
    api, clock = _Api(), _Clock()
    reader = DeviceLoad(lambda: api, clock)
    reader.tick(acting=True)
    clock.now += 3
    api.advance(busy=500, own=0)
    reader.tick(acting=True)
    collected = api.engine_reads
    clock.now += LEAST_SECONDS / 2
    api.advance(busy=90, own=0, total=100)
    assert reader.tick(acting=True) is False, "one busy reading and a moment is not two"
    assert api.engine_reads == collected, "the graphics are measured from their last reading too"
    clock.now += 3 - LEAST_SECONDS / 2
    api.advance(busy=10, own=0, total=900)
    reader.tick(acting=True)
    assert reader.latest is not None
    assert reader.latest.processor == 10.0, "the whole time since the reading before the press"
    assert reader.busy is False


# --- the real readings ---------------------------------------------------------------------------


@WINDOWS_ONLY
def test_the_real_device_reads_in_range_and_cheaply() -> None:
    reader = DeviceLoad(least=0.0)
    reader.read()
    time.sleep(0.3)
    load = reader.read()
    assert load is not None
    assert 0 <= load.processor <= 100 and 0 <= load.own <= 100
    assert 0 < load.memory_free <= 100
    assert 0 < load.memory_own < 100 - load.memory_free, "this process holds some of it"
    assert all(0 <= value <= 100 for value in load.engines.values())
    assert 0 <= load.system <= 100


@WINDOWS_ONLY
def test_the_real_memory_a_process_holds_is_its_own_until_it_ends() -> None:
    api = device_load._windows()
    assert api is not None
    size = 200 * 1024 * 1024
    code = f"kept = bytearray(b'1') * {size}; print('held', flush=True); input()"
    child = subprocess.Popen(
        [REAL_PYTHON, "-I", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == b"held"
        held = api.memory_held([child.pid])
    finally:
        child.communicate(b"\n", timeout=30)
    status = device_load._structures()[0]()
    status.dwLength = ctypes.sizeof(status)
    assert api._k.GlobalMemoryStatusEx(ctypes.byref(status))
    share = 100.0 * size / status.ullTotalPhys
    assert share <= held < 1.5 * share
    assert api.memory_held([child.pid]) < share / 100


@WINDOWS_ONLY
def test_the_real_system_side_holds_the_kernel_and_the_services() -> None:
    real = device_load._windows()
    assert real is not None
    api = device_load._Windows(real._k, None, real._nt)
    api._processes = ctypes.create_string_buffer(64)
    side = api.system_side()
    assert isinstance(side, SystemSide), "too little room is asked for again with more"
    ids = {pid for pid, _created in side.processes}
    assert 4 in ids and len(ids) > 5
    assert side.interrupts > 0


@WINDOWS_ONLY
def test_the_real_listing_holds_this_sessions_programs_and_what_started_them() -> None:
    api = device_load._windows()
    assert api is not None
    child = subprocess.Popen(
        [REAL_PYTHON, "-I", "-c", "print('up', flush=True); input()"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == b"up"
        listed = {pid: one for (pid, _created), one in api.programs().items()}
    finally:
        child.communicate(b"\n", timeout=30)
    assert os.getpid() in listed and listed[os.getpid()].used > 0
    assert listed[child.pid].parent == os.getpid()
    assert api.in_front() >= 0


@WINDOWS_ONLY
def test_an_ended_model_process_keeps_its_time_once() -> None:
    child = subprocess.Popen([REAL_PYTHON, "-c", "sum(range(3_000_000))"])
    device_load.own_child(child)
    child.wait(timeout=30)
    before = device_load._children_ended
    device_load.child_ended(child)
    after = device_load._children_ended
    assert after > before
    device_load.child_ended(child)
    assert device_load._children_ended == after, "counted twice"


def test_a_model_process_is_known_by_the_id_it_works_under(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A virtual environment's Python on Windows is a launcher: the graphics counters name the
    interpreter it started, which is Sift's own work and never another program's."""

    class Child:
        pid = 40

    class Api:
        def own_time(self) -> int:
            return 0

        def process_time(self, _handle: int) -> int:
            return 0

        def system_times(self) -> tuple[int, int]:
            return 0, 1

        def system_side(self) -> SystemSide:
            return SystemSide(0, {})

        def memory_free(self) -> float:
            return 50.0

        def memory_held(self, ids: set[int]) -> float:
            assert {40, 41} <= ids
            return 0.0

    asked: list[set[int]] = []
    reader = DeviceLoad()
    monkeypatch.setattr(reader, "_api", lambda: Api())

    def engines(_api: object, own: set[int]) -> dict[str, float]:
        asked.append(set(own))
        return {}

    monkeypatch.setattr(reader, "_read_engines", engines)
    child: Any = Child()
    device_load.own_child(child, 41)
    try:
        reader.read()
    finally:
        device_load.child_ended(child)
    assert {40, 41} <= asked[0]
    assert child not in device_load._CHILDREN


# --- the Windows calls refusing ------------------------------------------------------------------


class _Pdh:
    def __init__(self, *, opens: int = 0, adds: int = 0, collects: int = 0, size: int = 0) -> None:
        self.opens, self.adds, self.collects, self.size = opens, adds, collects, size
        self.closed = False
        self.calls = 0

    def PdhOpenQueryW(self, *args: Any) -> int:
        return self.opens

    def PdhAddEnglishCounterW(self, *args: Any) -> int:
        return self.adds

    def PdhCloseQuery(self, *args: Any) -> int:
        self.closed = True
        return 0

    def PdhCollectQueryData(self, *args: Any) -> int:
        self.calls += 1
        return 0 if self.calls == 1 else self.collects

    def PdhGetFormattedCounterArrayW(self, counter: Any, flags: int, size: Any, *rest: Any) -> int:
        size._obj.value = self.size
        return 1


class _Kernel32:
    def GetProcessTimes(self, *args: Any) -> int:
        return 0

    def ProcessIdToSessionId(self, pid: int, session: Any) -> int:
        return 0

    def GlobalMemoryStatusEx(self, status: Any) -> int:
        return 0


#: Processes of the system's session as Windows listed them: threads, handles, user time, parent.
_THE_KERNEL = (591, 7870, 0, 0)
_THE_KERNELS_OWN = (50, 0, 0, 4)
_A_SERVICE = (12, 240, 900, 700)
_A_VIRTUAL_MACHINE = (25, 0, 0, 4200)


@pytest.mark.parametrize(
    ("shape", "counted"),
    [
        (_A_VIRTUAL_MACHINE, True),
        (_THE_KERNEL, False),
        (_THE_KERNELS_OWN, False),
        (_A_SERVICE, False),
        # A service that only ever works in the kernel.
        ((3, 80, 0, 700), False),
        # An ended process somebody still holds, and one that ran code of its own.
        ((0, 0, 0, 700), False),
        ((3, 0, 900, 700), False),
    ],
)
def test_only_a_virtual_machines_shape_is_a_program(
    shape: tuple[int, int, int, int], counted: bool
) -> None:
    threads, handles, user, parent = shape
    found = is_virtual_machine(threads=threads, handles=handles, user_time=user, parent=parent)
    assert found is counted


class _Ntdll:
    """Answers the two questions: the cores' times, then the processes above, ids counted from 1."""

    def __init__(self, *rows: tuple[int, int, int, int], refuses: int | None = None) -> None:
        self.rows, self.refuses = rows, refuses

    def NtQuerySystemInformation(self, kind: int, asked: Any, size: int, needed: Any) -> int:
        if kind == self.refuses:
            return -kind
        if kind == device_load._PROCESSOR_TIMES:
            asked[0].DpcTime, asked[0].InterruptTime = 3, 4
            return 0
        assert asked._obj.SessionId == 0
        process = device_load._structures()[3]
        step = ctypes.sizeof(process)
        for at, (threads, handles, user, parent) in enumerate(self.rows):
            one = process.from_address(asked._obj.Buffer + at * step)
            one.NextEntryOffset = step if at + 1 < len(self.rows) else 0
            one.ProcessId, one.ParentId, one.KernelTime = at + 1, parent, 10
            one.NumberOfThreads, one.HandleCount, one.UserTime = threads, handles, user
        return 0


@pytest.mark.skipif(sys.platform != "win32", reason="the structures are read with Windows' types")
def test_the_systems_side_is_read_apart_from_virtual_machines_or_says_the_error() -> None:
    rows = (_THE_KERNEL, _THE_KERNELS_OWN, _A_SERVICE, _A_VIRTUAL_MACHINE)
    side = device_load._Windows(_Kernel32(), None, _Ntdll(*rows)).system_side()
    assert side == SystemSide(7, {(1, 0): 10, (2, 0): 10, (3, 0): 910}, {(4, 0): 10})
    for kind in (device_load._PROCESSOR_TIMES, device_load._SESSION_PROCESSES):
        refused = _Ntdll(*rows, refuses=kind)
        assert device_load._Windows(_Kernel32(), None, refused).system_side() == -kind


@pytest.mark.skipif(sys.platform != "win32", reason="the structures are read with Windows' types")
def test_each_windows_call_that_refuses_reads_as_nothing_rather_than_failing() -> None:
    assert device_load._Windows(_Kernel32(), _Pdh(opens=1), _Ntdll()).engines() is None
    refused = _Pdh(adds=1)
    assert device_load._Windows(_Kernel32(), refused, _Ntdll()).engines() is None
    assert refused.closed is True
    assert device_load._Windows(_Kernel32(), _Pdh(collects=1), _Ntdll()).engines() is None
    assert device_load._Windows(_Kernel32(), _Pdh(), _Ntdll()).engines() == []
    assert device_load._Windows(_Kernel32(), _Pdh(size=64), _Ntdll()).engines() is None
    api = device_load._Windows(_Kernel32(), None, _Ntdll())
    assert api.process_time(1) == 0
    assert api.memory_free() == 100.0
    assert api.memory_held([1]) == 0.0
    assert api.programs() == {}
    assert ctypes.sizeof(device_load._structures()[1]) == (24 if sys.maxsize > 2**32 else 16)


class _Refusing(_Kernel32):
    """A device of 100 bytes: process 1 may not be opened, 2 says nothing, 3 holds ten."""

    def __init__(self) -> None:
        self.closed: list[int] = []

    def GlobalMemoryStatusEx(self, status: Any) -> int:
        status._obj.ullTotalPhys = 100
        return 1

    def OpenProcess(self, _asked: int, _inherit: bool, pid: int) -> int:
        return 0 if pid == 1 else pid

    def K32GetProcessMemoryInfo(self, handle: int, counters: Any, _size: int) -> int:
        counters._obj.WorkingSetSize, counters._obj.PrivateUsage = 10, 40
        return int(handle != 2)

    def CloseHandle(self, handle: int) -> None:
        self.closed.append(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="the structures are read with Windows' types")
def test_a_process_that_may_not_be_asked_holds_nothing_and_the_rest_are_counted() -> None:
    kernel = _Refusing()
    api = device_load._Windows(kernel, None, _Ntdll())
    assert api.memory_held([1, 2, 3]) == 10.0
    assert kernel.closed == [2, 3], "every one opened is closed"


def test_a_child_never_counted_is_not_ended_twice() -> None:
    child: Any = type("Gone", (), {})()
    before = device_load._children_ended
    device_load.child_ended(child)
    assert device_load._children_ended == before


def test_off_windows_an_ended_child_adds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(device_load, "_windows", lambda: None)
    child: Any = type("Child", (), {})()
    device_load.own_child(child)
    before = device_load._children_ended
    device_load.child_ended(child)
    assert device_load._children_ended == before
    assert child not in device_load._CHILDREN


async def test_a_reading_is_taken_off_the_loop(no_tools: None) -> None:
    """The system's calls block for up to a second while every core is busy: a reading on the
    loop held it for 1,027 ms under a Generate, and every request waited with it."""
    api = _Api()
    threads: list[int] = []

    def system_times() -> tuple[int, int]:
        threads.append(threading.get_ident())
        return api.busy, api.total

    api.system_times = system_times  # type: ignore[method-assign]
    reader = _reader(api)
    await reader.read_off_loop()
    api.advance(busy=700, own=400)
    assert await reader.tick_off_loop(acting=False) is False
    assert threads and all(one != threading.get_ident() for one in threads)


def test_the_pool_supervisor_takes_every_reading_off_the_loop() -> None:
    """The pool's supervisor takes the reading off the loop at each of its calls, read from its
    own code: `tick` on the loop is for a test's clock."""
    import ast

    from sift.wiring import workers

    tree = ast.parse(Path(workers.__file__).read_text(encoding="utf-8"))
    (supervisor,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_others_busy"
    ]
    readings = [
        node.func.attr
        for node in ast.walk(supervisor)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "READER"
    ]
    assert readings and set(readings) == {"tick_off_loop"}, readings
    returned = [node.value for node in ast.walk(supervisor) if isinstance(node, ast.Return)]
    assert any(isinstance(value, ast.Await) for value in returned), "the reading is awaited"
