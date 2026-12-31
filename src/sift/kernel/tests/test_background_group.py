# SPDX-License-Identifier: AGPL-3.0-or-later
"""Background children held together to one share of the processor, and what that never changes:
each child's own job, the end of all of them with Sift, and an ask a person waits on."""

from __future__ import annotations

import asyncio
import ctypes
import gc
import os
import subprocess
import sys
import textwrap
import weakref
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import background_group, budget, foreground, subprocess_jobs, threads
from sift.kernel import subprocess as sp
from sift.kernel.background_group import BackgroundGroup, OwnUse, Patience
from sift.kernel.ml import steps
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.testing.eventually import until
from sift.testing.tools import ON_WINDOWS, REAL_PYTHON

windows_only = pytest.mark.skipif(not ON_WINDOWS, reason="a group is a Windows job")
CORES = os.cpu_count() or 1
ON = subprocess_jobs._CPU_RATE_ON | subprocess_jobs._CPU_RATE_HARD_CAP


@pytest.fixture
def group(monkeypatch: pytest.MonkeyPatch) -> BackgroundGroup:
    """A group of the test's own, used by everything that starts or waits on a child."""
    made = BackgroundGroup()
    for module in (background_group, sp, steps):
        monkeypatch.setattr(module, "GROUP", made)
    return made


class _Jobs:
    """The job calls, counting; `refuses` is the job no process may join."""

    def __init__(self, refuses: int | None = None) -> None:
        self.refuses = refuses
        self.rates: list[tuple[int, int, int]] = []
        self.joined: list[int] = []
        self._next = 40

    def CreateJobObjectW(self, *_args: object) -> int:
        self._next += 1
        return self._next

    def AssignProcessToJobObject(self, job: int, _process: int) -> bool:
        if job != self.refuses:
            self.joined.append(job)
        return job != self.refuses

    def SetInformationJobObject(self, job: int, kind: int, info: Any, _size: int) -> bool:
        if kind == subprocess_jobs._CPU_RATE_INFORMATION:
            self.rates.append((job, info._obj.ControlFlags, info._obj.CpuRate))
        return True

    def QueryInformationJobObject(self, *_args: object) -> bool:
        return False

    def CloseHandle(self, _handle: int) -> bool:
        return True


class _Child:
    _handle = 12


@pytest.fixture
def jobs(group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch) -> _Jobs:
    api = _Jobs()
    for module in (background_group, sp):
        monkeypatch.setattr(module, "_job_api", lambda: api)
    monkeypatch.setattr(sp, "_memory_watch", lambda: None)
    monkeypatch.setattr(sp, "_JOBS", weakref.WeakKeyDictionary())
    monkeypatch.setattr(sp, "_LIVE_JOBS", set())
    monkeypatch.setattr(sp, "_BACKGROUND", weakref.WeakSet())
    monkeypatch.setattr(sp, "_background_rate", None)
    return api


# --- where there is no group ---------------------------------------------------------------


def test_a_child_is_not_taken_where_there_are_no_jobs(
    group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(background_group, "_job_api", lambda: None)
    assert not group.take(12)


@pytest.mark.parametrize("fails", ["CreateJobObjectW", "SetInformationJobObject"])
def test_a_group_windows_does_not_make_takes_no_child(
    group: BackgroundGroup, jobs: _Jobs, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    """Without its end tied to Sift's a job is let go of, and the next child asks again."""
    closed: list[int] = []
    monkeypatch.setattr(jobs, "CloseHandle", closed.append)
    with monkeypatch.context() as refusing:
        refusing.setattr(jobs, fails, lambda *_args: 0)
        assert not group.take(12)
        assert not group.take(12)
    assert closed == ([] if fails == "CreateJobObjectW" else [41, 42])
    assert jobs.joined == []

    assert group.take(12)


# --- the limit -------------------------------------------------------------------------------


def test_a_moved_share_reaches_the_children_running_and_one_a_person_waits_on_is_free(
    group: BackgroundGroup, jobs: _Jobs
) -> None:
    running, waited_on = _Child(), _Child()
    sp._contain(running, background=True)  # type: ignore[arg-type]
    sp._contain(waited_on)  # type: ignore[arg-type]
    assert jobs.joined == [42, 41, 43], "the group, inside it the child's own, and one alone"
    jobs.rates.clear()

    assert group.hold(2500, among=6)
    assert jobs.rates == [(42, ON, 2500)]
    assert not group.hold(2500 + background_group.STEADY - 1, among=6), "a small move is left"
    with group.let_through(True), group.let_through(True):
        assert jobs.rates[1:] == [(42, 0, 0)]
    assert jobs.rates[2:] == [(42, ON, 2500)]
    with group.let_through(False):
        assert len(jobs.rates) == 3
    assert group.hold(None, among=6)
    assert jobs.rates[3:] == [(42, 0, 0)]


def test_where_windows_refuses_the_group_each_tool_has_its_own_rate_and_the_log_says_so_once(
    group: BackgroundGroup, jobs: _Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    log = SimpleNamespace(warning=lambda event, **_: said.append(event))
    monkeypatch.setattr("sift.kernel.log.get_logger", lambda *_: log)
    jobs.refuses = 42
    group.hold(2500, among=6)
    sp.hold_background(833)
    first, second = _Child(), _Child()
    sp._contain(first, background=True)  # type: ignore[arg-type]
    sp._contain(second, background=True)  # type: ignore[arg-type]
    own = [rate for rate in jobs.rates if rate[0] != 42]
    assert own == [(41, ON, 833), (43, ON, 833)]
    assert said == ["background.group_refused"]


def test_tools_windows_keeps_out_of_the_group_come_off_its_part_of_the_share(
    group: BackgroundGroup, jobs: _Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = _pool(group, monkeypatch)
    cores = 24
    monkeypatch.setattr("os.cpu_count", lambda: cores)
    sp.hold_background(budget.processor_rate(1, cores))
    pool._hold_to(25, 6)
    assert group.rate == 2_500
    jobs.refuses = 42
    apart = [_Child() for _ in range(4)]
    for at in range(4):
        sp._contain(apart[at], background=True)  # type: ignore[arg-type]
    pool._hold_to(25, 6)
    assert group.rate is not None
    together = group.rate + sum(rate for job, _, rate in jobs.rates if job != 42)
    assert 2_400 < together <= 2_500, "a tool held alone takes its part from the group's"
    apart.clear()
    pool._hold_to(25, 6)
    assert group.rate == 2_500


def test_the_limit_is_the_share_less_sifts_own_use_and_never_under_a_core() -> None:
    def cores(own: float) -> float:
        rate = budget.together_rate(24, percent=25, own=own)
        assert rate is not None
        return rate * 24 / 10_000

    assert cores(0) == pytest.approx(6, abs=0.01)
    assert cores(2) == pytest.approx(4, abs=0.01), "a busy screen lowers the background's part"
    assert cores(9) == pytest.approx(1, abs=0.01)
    assert budget.together_rate(24, percent=100, own=9) is None
    assert budget.together_rate(2, percent=25, own=0) == 5_000


def test_one_busy_moment_moves_the_limit_little_and_a_busy_minute_moves_it_whole() -> None:
    now = used = 0.0
    own = OwnUse(clock=lambda: now, used=lambda: used)
    now, used = 3.0, 18.0
    assert own.read() < 1.2, "six cores for three seconds"
    now += 3
    assert own.read() < 1.0
    for _ in range(20):
        now, used = now + 3, used + 18
        own.read()
    assert own.cores == pytest.approx(6, abs=0.2)


def _pool(group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch) -> Any:
    from sift.wiring import workers

    monkeypatch.setattr(workers, "GROUP", group)
    pool = workers._PoolConfig.__new__(workers._PoolConfig)
    pool._own_use = OwnUse(clock=lambda: 0.0, used=lambda: 0.0)
    return pool


def test_stepping_back_holds_the_turns_and_the_children_and_the_whole_device_frees_both(
    group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch
) -> None:
    pool = _pool(group, monkeypatch)

    def held(percent: int) -> tuple[int | None, int | None]:
        pool._hold_to(percent, 6)
        return threads._turns, group.rate

    assert held(25) == (1, budget.together_rate(CORES, percent=25, own=0))
    assert held(100) == (None, None)


# --- time limits -----------------------------------------------------------------------------


def test_a_child_slowed_by_the_limit_is_given_its_processor_time_and_a_stuck_one_is_not(
    group: BackgroundGroup,
) -> None:
    used = 0.0
    slowed = Patience(120, lambda: used)
    used = 8.0
    assert slowed.longer() is None, "with no limit in force the clock counts"

    group.hold(2500, among=6)
    used = 0.0
    slowed = Patience(120, lambda: used)
    used = 8.0
    assert slowed.longer() == 120
    used = 50.0
    group.hold(None, among=6)
    assert slowed.longer() == 120, "it was held for part of its time"
    used = 50.1
    assert slowed.longer() is None, "stuck"

    group.hold(2500, among=6)
    used = 0.0
    slowed = Patience(120, lambda: used)
    used = 121.0
    assert slowed.longer() is None, "it had its processor time"
    assert Patience(1, lambda: None).longer() is None


def test_a_child_that_barely_moves_is_ended_at_its_limit_times_the_workers(
    group: BackgroundGroup,
) -> None:
    now = 0.0
    group.hold(417, among=6)
    slowed = Patience(600, lambda: now / 100, clock=lambda: now)
    given: float | None = 600
    while given is not None:
        now += given
        given = slowed.longer()
    assert now == 6 * 600, "a hundredth of a core would have had its processor time in 60,000 s"


def test_only_a_child_in_the_group_is_given_longer(
    group: BackgroundGroup, jobs: _Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    group.hold(2_500, among=6)
    inside, waited_on = _Child(), _Child()
    sp._contain(inside, background=True)  # type: ignore[arg-type]
    sp._contain(waited_on)  # type: ignore[arg-type]
    used = 0.0
    monkeypatch.setattr(sp, "processor_seconds", lambda _process: used)
    limits = [sp.patience_with(one, 60) for one in (inside, waited_on)]  # type: ignore[arg-type]
    used = 10.0
    assert [one.longer() for one in limits] == [60, None]


@pytest.mark.parametrize("held", [True, False])
def test_an_ask_waits_for_a_worker_as_long_as_the_busy_ones_may_take(
    group: BackgroundGroup, held: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 0.0
    waits: list[float] = []

    def waited(seconds: float) -> None:
        nonlocal now
        waits.append(seconds)
        now += seconds

    monkeypatch.setattr(steps, "time", SimpleNamespace(monotonic=lambda: now))
    pool = steps.StepPool(0)
    monkeypatch.setattr(pool._ready, "wait", waited)
    if held:
        group.hold(2_500, among=6)
    with pytest.raises(DeviceUnavailable, match="busy"):
        pool._take(steps.Step("sift.kernel.tests.steps_probe", "where"))
    assert sum(waits) == steps.STEP_TIMEOUT_SECONDS * (6 if held else 1)


@pytest.mark.integration
async def test_what_a_killed_tools_reader_ends_in_is_taken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Untaken, the log says a task's exception was never retrieved."""
    readers: list[Any] = []

    async def fails(process: Any, *_args: object) -> Any:
        readers.append(asyncio.current_task())
        try:
            await asyncio.to_thread(process.wait)
        except asyncio.CancelledError:
            raise OSError("the pipe went away") from None

    monkeypatch.setattr(sp, "_collect", fails)
    monkeypatch.setattr(sp, "_reaped", lambda _process: asyncio.sleep(0))
    with pytest.raises(sp.TookTooLong):
        await sp.run([REAL_PYTHON, "-c", "import time; time.sleep(60)"], time_limit=1)
    (reader,) = readers
    await until(reader.done, "the reader ended")
    await asyncio.sleep(0)
    assert not reader.cancelled() and not reader._log_traceback


@pytest.mark.integration
async def test_a_tool_killed_while_it_is_fed_leaves_nothing_unread() -> None:
    said: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, context: said.append(context))
    argv = [REAL_PYTHON, "-c", "import time; time.sleep(60)"]
    with pytest.raises(sp.TookTooLong):
        await sp.run(argv, time_limit=1, stdin=bytes(32 << 20))
    await asyncio.sleep(0.2)
    gc.collect()
    assert said == []


class _Stuck:
    """A tool whose output is still being read whatever is asked of the reader, and which no job
    ends."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.process: Any = None
        self.let_go = asyncio.Event()
        self.reading = asyncio.Event()
        monkeypatch.setattr(sp, "_contain", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(sp, "_collect", self._collect)

    async def _collect(self, process: Any, *_args: object) -> Any:
        self.process = process
        self.reading.set()
        while not self.let_go.is_set():
            try:
                await self.let_go.wait()
            except asyncio.CancelledError:
                continue
        return b"", b"", False


@pytest.mark.integration
@pytest.mark.parametrize("cancels", [2, 0])
async def test_a_tool_whose_reader_never_stops_is_killed(
    cancels: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelled twice, or past its limit: the kill waits for nothing."""
    stuck = _Stuck(monkeypatch)
    argv = [REAL_PYTHON, "-c", "import time; time.sleep(60)"]
    running = asyncio.create_task(sp.run(argv, time_limit=60 if cancels else 1))
    try:
        await asyncio.wait_for(stuck.reading.wait(), 30)
        for _ in range(cancels):
            running.cancel()
            await asyncio.sleep(0)
        await until(lambda: stuck.process.poll() is not None, "the tool was killed")
        with pytest.raises(asyncio.CancelledError if cancels else sp.TookTooLong):
            await asyncio.wait_for(running, 30)
    finally:
        stuck.let_go.set()
        stuck.process.kill()
        stuck.process.wait()


SPINS = "import time\nend = time.process_time() + {0}\nwhile time.process_time() < end: pass\n"


@windows_only
@pytest.mark.integration
@pytest.mark.parametrize("way", ["run", "capture", "sized", "stream"])
async def test_a_tool_slowed_past_its_limit_finishes_and_one_that_sleeps_does_not(
    group: BackgroundGroup, way: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Slowed by the group alone: below normal, a machine busy with other programs starves it.
    monkeypatch.setattr(sp, "creation_flags", lambda _priority: 0)
    monkeypatch.setattr(sp, "step_aside", lambda *_args: None)

    async def by(script: str, limit: float) -> bytes:
        argv = [REAL_PYTHON, "-c", script + "print('done', end='')"]
        low = sp.Priority.BACKGROUND
        if way == "run":
            return (await sp.run(argv, time_limit=limit, priority=low)).stdout
        if way == "stream":
            parts = sp.stream(argv, frame_bytes=4, time_limit=limit, priority=low)
            return b"".join([one async for one in parts])
        wanted = 4 if way == "sized" else 0
        return bytes(await sp.capture(argv, time_limit=limit, priority=low, wanted=wanted))

    # A twentieth of a core: well past its limit by the clock, inside it by its processor time.
    group.hold(max(1, 10_000 // CORES // 20), among=20)
    assert await by(SPINS.format(0.3), 4) == b"done"
    group.hold(None, among=6)
    with pytest.raises(sp.TookTooLong):
        await by("import time\ntime.sleep(60)\n", 1.0)


# --- the real system -------------------------------------------------------------------------


@windows_only
@pytest.mark.integration
@pytest.mark.skipif(CORES < 4, reason="four spinning processes need four cores")
async def test_two_tools_that_spin_share_one_processor(group: BackgroundGroup) -> None:
    script = textwrap.dedent("""
        import subprocess, sys
        spin = "import time\\nused, began = time.process_time(), time.monotonic()\\n"
        spin += "while time.monotonic() < began + 1.5: pass\\n"
        spin += "print(began, time.monotonic(), time.process_time() - used)"
        told = [
            subprocess.Popen([sys.executable, "-c", spin], stdout=subprocess.PIPE)
            for _ in range(3)
        ]
        for one in told:
            print(one.communicate()[0].decode().strip())
    """)
    group.hold(10_000 // CORES, among=6)
    argv = [REAL_PYTHON, "-c", script]
    both = await asyncio.gather(
        *(sp.run(argv, time_limit=60, priority=sp.Priority.BACKGROUND) for _ in range(2))
    )
    spins = [[float(n) for n in line.split()] for one in both for line in one.stdout.splitlines()]
    assert len(spins) == 6
    # On a busy computer they do not all spin at the same time: held to the time they span.
    span = max(ended for _, ended, _ in spins) - min(began for began, _, _ in spins)
    spent = sum(used for _, _, used in spins)
    # One processor between them, and a part of a second for the limit to take hold.
    assert spent < 1.3 * span + 0.5, f"{spent:.1f} s of processor in {span:.1f} s"


def _in_group(group: BackgroundGroup, process: subprocess.Popen[bytes]) -> bool:
    inside = ctypes.c_int()
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined, unused-ignore]
    handle = ctypes.c_void_p(int(process._handle))  # type: ignore[attr-defined, unused-ignore]
    assert kernel32.IsProcessInJob(handle, ctypes.c_void_p(group._job), ctypes.byref(inside))
    return bool(inside.value)


def _own_limits(process: subprocess.Popen[bytes]) -> tuple[int, int, int]:
    held = sp._job_of(process)
    assert held is not None
    info = subprocess_jobs._extended_limits()()
    assert held[0].QueryInformationJobObject(
        held[1],
        subprocess_jobs._EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(info),
        ctypes.sizeof(info),
        None,
    )
    basic = info.BasicLimitInformation
    return basic.LimitFlags, basic.ActiveProcessLimit, info.JobMemoryLimit


@windows_only
@pytest.mark.integration
async def test_a_confined_tool_in_the_group_keeps_every_limit_of_its_own(
    group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Its memory, the one process it may be, and the low integrity that keeps it from writing."""
    seen: list[tuple[bool, tuple[int, int, int]]] = []
    let_go = sp._let_go

    def looked(process: subprocess.Popen[bytes]) -> None:
        inside = group._job is not None and _in_group(group, process)
        seen.append((inside, _own_limits(process)))
        let_go(process)

    monkeypatch.setattr(sp, "_let_go", looked)
    monkeypatch.setattr(sp, "memory_limit_for", lambda _priority: 2 << 30)
    allowed, refused = tmp_path / "allowed.txt", tmp_path / "refused.txt"
    script = textwrap.dedent("""
        import subprocess, sys
        open(sys.argv[1], "w").write("ran")
        try:
            open(sys.argv[2], "w").write("ran")
        except PermissionError:
            print("no writing", end=" ")
        try:
            subprocess.run([r"C:\\Windows\\System32\\cmd.exe", "/c", "exit 0"], check=True)
        except (OSError, subprocess.CalledProcessError):
            print("no children", end="")
    """)

    async def confined() -> bytes:
        argv = [sys.executable, "-I", "-c", script, str(allowed), str(refused)]
        done = await sp.run(
            argv, time_limit=60, priority=sp.Priority.BACKGROUND, confined=True, writes=[allowed]
        )
        return done.stdout

    group.hold(5_000, among=6)
    assert await confined() == b"no writing no children"
    with monkeypatch.context() as alone:
        alone.setattr(group, "take", lambda _handle: False)
        assert await confined() == b"no writing no children"
    (inside, held), (outside, without) = seen
    assert inside and not outside
    assert held == without
    flags, processes, memory = held
    assert flags & subprocess_jobs._KILL_ON_JOB_CLOSE and flags & subprocess_jobs._JOB_MEMORY
    assert flags & subprocess_jobs._ACTIVE_PROCESS and processes <= 2 and memory == 2 << 30


@windows_only
@pytest.mark.integration
async def test_a_child_in_the_group_still_ends_with_sift(tmp_path: Path) -> None:
    script = textwrap.dedent("""
        import os, subprocess, sys
        from sift.kernel.background_group import GROUP
        from sift.kernel.long_lived import started_contained
        GROUP.hold(5000, among=6)
        argv = [sys.argv[1], "-c", "import time; time.sleep(120)"]
        child = started_contained(
            lambda paused: subprocess.Popen(argv, creationflags=paused), background=True
        )
        print(GROUP._job is not None, child.pid, flush=True)
        os._exit(1)
    """)
    done = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-c", script, REAL_PYTHON],
        capture_output=True,
        timeout=60,
        check=False,
    )
    grouped, pid = done.stdout.split()
    assert grouped == b"True"

    def ended() -> bool:
        kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined, unused-ignore]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x00100000, False, int(pid))
        if not handle:
            return True
        waited = kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0)
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return bool(waited == 0)

    await until(ended, "the child ended with the program that started it")


# --- the preparation processes ---------------------------------------------------------------


@windows_only
@pytest.mark.integration
async def test_a_preparation_process_is_in_the_group_and_gives_way_while_it_is_held(
    group: BackgroundGroup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(foreground, "answering", lambda: 0)
    monkeypatch.setattr(steps, "WORKER_PRIORITY", sp.Priority.BACKGROUND)
    monkeypatch.setattr(steps, "PACE_SECONDS", 0.01)
    free: list[bool] = []
    applied = group._apply

    def told(api: Any) -> None:
        free.append(group._answering > 0)
        applied(api)

    monkeypatch.setattr(group, "_apply", told)
    where = steps.Step("sift.kernel.tests.steps_probe", "where")
    pool = steps.StepPool(1)
    try:
        pool.run(where, None, {})
        (worker,) = pool._idle
        assert _in_group(group, worker.process)
        await until(lambda: not pool._behind, "normal priority with nobody waiting")
        group.hold(5_000, among=6)
        await until(lambda: pool._behind, "below normal while the background is held")
        free.clear()
        pool.run(where, None, {})
        assert free == [], "background work is held"
        with foreground.for_a_person():
            pool.run(where, None, {})
        assert free == [True, False], "let through while a person waits, then held again"
    finally:
        pool.stop()
