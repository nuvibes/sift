# SPDX-License-Identifier: AGPL-3.0-or-later
"""What waits for ready: the catch-up, then the workers, held for the first screen, then the
hardware asked again; and the line that tells a desktop shell the server is listening."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from sift import main as sift_main
from sift.kernel import wiring
from sift.kernel.db_damage import CheckProgress
from sift.kernel.wiring import provide
from sift.slices import importing, photo_sets, player, semantic
from sift.wiring import lifespan


class _Bus:
    def __init__(self, opens_after: int | None) -> None:
        self.asked = 0
        self.opens_after = opens_after

    def open_connections(self) -> int:
        self.asked += 1
        return int(self.opens_after is not None and self.asked > self.opens_after)


class _Pool:
    def __init__(self, said: list[str]) -> None:
        self.said = said

    async def start(self) -> None:
        self.said.append("pool.start")


class _Queue:
    def __init__(self, said: list[str]) -> None:
        self.said = said

    async def tell_settled_at_start(self) -> None:
        self.said.append("tell_settled")


class _Checked:
    """A library whose start-up check has found it sound."""

    damage = SimpleNamespace(writing_stopped=False)

    def __init__(self) -> None:
        self.held: set[asyncio.Task[None]] = set()

    async def checked(self) -> None:
        return None

    def stop_on_close(self, task: asyncio.Task[None]) -> None:
        self.held.add(task)
        task.add_done_callback(self.held.discard)


def _ready(bus: _Bus) -> FastAPI:
    app = FastAPI()
    for part in (
        player.SEGMENT_CACHE,
        photo_sets.SERVICE,
        photo_sets.FILLING,
        semantic.WHOLE_PICTURE,
        importing.PRODUCTS,
        importing.SERVICE,
    ):
        provide(app, part, object())
    provide(app, wiring.CHANGES, bus)
    return app


def _parts(said: list[str]) -> dict[str, Any]:
    built = SimpleNamespace(
        queue=_Queue(said),
        marks=None,
        downloads=SimpleNamespace(service=None),
        hub=None,
        understanding=SimpleNamespace(faces=None, semantic=None),
    )
    return {
        "settings": SimpleNamespace(data_dir=Path(".")),
        "hardware": SimpleNamespace(answers_kept=False),
        "store": SimpleNamespace(content=None, database=_Checked()),
        "built": built,
        "pool": _Pool(said),
    }


@pytest.fixture(autouse=True)
def _no_stop_asked() -> Any:
    """A stop asked by another test in this process would hold every worker here."""
    lifespan.STOP_ASKED.clear()
    yield
    lifespan.STOP_ASKED.clear()


@pytest.fixture
def said(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    heard: list[str] = []

    async def catch_up(*_: object, older_files: bool) -> None:
        assert older_files, "a start has the older files looked for"
        heard.append("catch_up")

    async def probe_again(*_: object) -> None:
        heard.append("probe_again")

    monkeypatch.setattr(lifespan, "catch_up", catch_up)
    monkeypatch.setattr(lifespan, "probe_again", probe_again)
    monkeypatch.setattr(lifespan, "_FIRST_SCREEN_BEAT", 0.001)
    return heard


@pytest.mark.unit
async def test_the_workers_start_after_the_catch_up_and_before_the_hardware_is_asked_again(
    said: list[str],
) -> None:
    await lifespan._after_ready(_ready(_Bus(None)), **_parts(said), hold=0.0)

    assert said == ["tell_settled", "catch_up", "pool.start", "probe_again"]


@pytest.mark.unit
async def test_a_catch_up_that_fails_still_starts_the_workers(
    said: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object, **_how: object) -> None:
        raise RuntimeError("a count could not be read")

    monkeypatch.setattr(lifespan, "catch_up", broken)
    await lifespan._after_ready(_ready(_Bus(None)), **_parts(said), hold=0.0)

    assert said == ["tell_settled", "pool.start", "probe_again"]


@pytest.mark.unit
async def test_the_workers_wait_for_the_first_screen_and_no_longer(said: list[str]) -> None:
    bus = _Bus(opens_after=3)
    await lifespan._after_ready(_ready(bus), **_parts(said), hold=5.0)

    assert said == ["tell_settled", "catch_up", "pool.start", "probe_again"]
    assert bus.asked == 4


@pytest.mark.unit
async def test_with_no_screen_the_workers_start_when_the_hold_runs_out(said: list[str]) -> None:
    bus = _Bus(opens_after=None)
    began = asyncio.get_running_loop().time()
    await lifespan._after_ready(_ready(bus), **_parts(said), hold=0.05)

    assert said[-2:] == ["pool.start", "probe_again"]
    assert asyncio.get_running_loop().time() - began >= 0.04


@pytest.mark.unit
async def test_a_server_no_shell_started_holds_nothing(said: list[str]) -> None:
    bus = _Bus(opens_after=None)
    await lifespan._after_ready(_ready(bus), **_parts(said), hold=0.0)

    assert bus.asked == 0


@pytest.mark.unit
async def test_the_first_screen_is_a_connection_to_the_change_stream() -> None:
    assert await lifespan.first_screen_or(_Bus(opens_after=0), 1.0, beat=0.001) is True  # type: ignore[arg-type]
    assert await lifespan.first_screen_or(_Bus(opens_after=None), 0.01, beat=0.001) is False  # type: ignore[arg-type]


class _Server:
    def __init__(self, *, starts: bool) -> None:
        self.started = False
        self.starts = starts

    async def startup(self, sockets: Any = None) -> None:
        self.started = self.starts


@pytest.mark.unit
async def test_the_shell_is_told_once_the_socket_listens_and_not_before() -> None:
    told: list[str] = []
    server = _Server(starts=True)
    sift_main.say_when_listening(server, told.append)

    assert told == []
    await server.startup()
    assert told == [sift_main.READY_LINE]


@pytest.mark.unit
async def test_a_long_start_says_it_is_still_starting_and_stops_once_it_listens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sift_main, "STARTING_BEAT_SECONDS", 0.001)
    told: list[str] = []
    heard = asyncio.Event()

    def tell(line: str) -> None:
        told.append(line)
        if len(told) == 3:
            heard.set()

    class Slow(_Server):
        async def startup(self, sockets: Any = None) -> None:
            await heard.wait()
            await super().startup(sockets)

    server = Slow(starts=True)
    sift_main.say_when_listening(server, tell)
    await server.startup()
    await asyncio.sleep(0.01)

    assert told == [sift_main.STARTING_LINE] * 3 + [sift_main.READY_LINE]


@pytest.mark.unit
async def test_a_start_checking_after_an_update_says_so_beside_the_beat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sift_main, "STARTING_BEAT_SECONDS", 0.001)
    monkeypatch.setattr(sift_main, "checking_after_update", lambda: True)
    far = [None, CheckProgress(4096, 8192, None), CheckProgress(6144, 8192, 74.6)]
    monkeypatch.setattr(
        sift_main, "check_after_update_progress", lambda: far.pop(0) if far else None
    )
    told: list[str] = []
    heard = asyncio.Event()

    def tell(line: str) -> None:
        told.append(line)
        if len(told) == 6:
            heard.set()

    class Slow(_Server):
        async def startup(self, sockets: Any = None) -> None:
            await heard.wait()
            await super().startup(sockets)

    server = Slow(starts=True)
    sift_main.say_when_listening(server, tell)
    await server.startup()

    assert told[1:6:2] == ["sift.checking", "sift.checking 4096 8192", "sift.checking 6144 8192 75"]
    assert set(told[0:6:2]) == {sift_main.STARTING_LINE}
    assert told[-1] == sift_main.READY_LINE


@pytest.mark.unit
async def test_a_start_that_failed_tells_the_shell_nothing() -> None:
    told: list[str] = []
    server = _Server(starts=False)
    sift_main.say_when_listening(server, told.append)

    await server.startup()
    assert told == []


@pytest.mark.unit
def test_the_process_age_is_read_where_the_operating_system_says_it() -> None:
    age = sift_main.since_the_process_began_ms()
    if sys.platform in ("win32", "linux"):
        assert age is not None and 0 <= age < 3_600_000


@pytest.mark.unit
async def test_a_hardware_probe_that_fails_after_ready_is_logged_and_nothing_else(
    said: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: object) -> None:
        raise OSError("a program would not start")

    monkeypatch.setattr(lifespan, "probe_again", broken)
    await lifespan._after_ready(_ready(_Bus(None)), **_parts(said), hold=0.0)

    assert said == ["tell_settled", "catch_up", "pool.start"]


@pytest.mark.unit
async def test_the_hardware_is_asked_again_only_after_a_start_that_used_kept_answers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from sift.wiring import machine

    asked: list[Path] = []

    async def reprobe(_settings: object, _report: object, *, kept: Path) -> bool:
        asked.append(kept)
        return False

    monkeypatch.setattr(machine, "reprobe", reprobe)
    settings = SimpleNamespace(cache_dir=tmp_path)
    await machine.probe_again(settings, SimpleNamespace(answers_kept=False))  # type: ignore[arg-type]
    await machine.probe_again(settings, SimpleNamespace(answers_kept=True))  # type: ignore[arg-type]

    assert asked == [tmp_path / "hardware-probe.json"]


@pytest.mark.unit
def test_the_process_age_is_none_where_the_operating_system_will_not_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unreadable(*_: object, **__: object) -> str:
        raise OSError("no such file")

    monkeypatch.setattr(sift_main, "_WINDOWS", False)
    monkeypatch.setattr(Path, "read_text", unreadable)
    assert sift_main.since_the_process_began_ms() is None


#: What the start-up never waits for before the socket listens: the file's check, the owed work,
#: the workers, the first-screen hold, the second hardware probe and the statistics refresh all
#: run after ready.
_AFTER_READY_ONLY = {
    "checked",
    "refresh_owed_statistics",
    "catch_up",
    "start",
    "first_screen_or",
    "probe_again",
    "_after_ready",
}


def _awaited_before_ready() -> dict[str, set[str]]:
    """Every name `start_up` awaits, through the lifespan's own functions it awaits, by caller."""
    import ast

    tree = ast.parse(Path(lifespan.__file__).read_text(encoding="utf-8"))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef)
    }
    found: dict[str, set[str]] = {}
    todo = ["start_up"]
    while todo:
        name = todo.pop()
        if name in found:
            continue
        found[name] = set()
        for node in ast.walk(functions[name]):
            if not isinstance(node, ast.Await) or not isinstance(node.value, ast.Call):
                continue
            target = node.value.func
            callee = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            found[name].add(callee)
            if callee in functions:
                todo.append(callee)
    return found


@pytest.mark.unit
def test_sign_in_answers_before_the_heavy_start_up_work() -> None:
    """The socket listens once `start_up` returns; nothing it awaits is the after-ready work."""
    awaited = _awaited_before_ready()
    assert {"_ground", "_build_features", "_before_the_workers"} <= set(awaited)
    waited = {(caller, name) for caller, names in awaited.items() for name in names}
    assert {pair for pair in waited if pair[1] in _AFTER_READY_ONLY} == set()


@pytest.mark.unit
def test_the_after_ready_work_is_a_task_the_start_up_does_not_wait_for() -> None:
    import ast

    tree = ast.parse(Path(lifespan.__file__).read_text(encoding="utf-8"))
    start_up = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "start_up"
    )
    tasks = [
        call
        for call in ast.walk(start_up)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "create_task"
        and call.args
        and isinstance(call.args[0], ast.Call)
        and getattr(call.args[0].func, "id", "") == "_after_ready"
    ]
    assert len(tasks) == 1


@pytest.mark.unit
def test_the_owed_statistics_refresh_is_a_task_the_start_up_does_not_wait_for() -> None:
    import ast

    tree = ast.parse(Path(lifespan.__file__).read_text(encoding="utf-8"))
    start_up = next(
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "start_up"
    )
    tasks = [
        call
        for call in ast.walk(start_up)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "create_task"
        and call.args
        and isinstance(call.args[0], ast.Call)
        and getattr(call.args[0].func, "attr", "") == "refresh_owed_statistics"
    ]
    assert len(tasks) == 1


@pytest.fixture
def stop_asked() -> Any:
    lifespan.STOP_ASKED.set()
    yield lifespan.STOP_ASKED
    lifespan.STOP_ASKED.clear()


@pytest.mark.unit
async def test_a_stop_asked_before_the_workers_start_starts_none(
    said: list[str], stop_asked: Any
) -> None:
    """The stop waits on every worker it finds started, so none is started once it is asked."""
    await lifespan._after_ready(_ready(_Bus(None)), **_parts(said), hold=0.0)

    assert said == ["tell_settled", "catch_up"]


@pytest.mark.unit
def test_running_requests_are_given_a_bounded_grace_at_a_stop() -> None:
    """Unbounded, one slow read or one open stream holds the stop, and the shell kills at last."""
    settings = SimpleNamespace(host="127.0.0.1", port=5171)
    config = sift_main.server_config(settings)  # type: ignore[arg-type]

    assert config.timeout_graceful_shutdown == sift_main.REQUESTS_GRACE_SECONDS
    assert 0 < sift_main.REQUESTS_GRACE_SECONDS <= 5
    assert config.access_log is False and config.log_config is None


@pytest.mark.unit
def test_a_stop_by_signal_is_heard_by_the_work_behind_ready() -> None:
    handled: list[int] = []
    server = SimpleNamespace(handle_exit=lambda sig, frame: handled.append(sig))
    sift_main.note_every_stop(server)
    try:
        server.handle_exit(2, None)
        assert handled == [2]
        assert lifespan.STOP_ASKED.is_set()
    finally:
        lifespan.STOP_ASKED.clear()


@pytest.mark.unit
def test_a_restart_or_a_parent_letting_go_says_so_before_the_server_stops() -> None:
    server = SimpleNamespace(should_exit=False)
    try:
        sift_main.ask_to_stop(server)
        assert server.should_exit is True
        assert lifespan.STOP_ASKED.is_set()
    finally:
        lifespan.STOP_ASKED.clear()


@pytest.mark.unit
async def test_the_starts_reading_of_the_device_is_not_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first reading only begins the series: the start goes on with the standing verdict and
    the reading lands behind it, in time for the pool's next look, which waits for it."""
    from sift.kernel import device_load
    from sift.wiring import workers

    let_go = asyncio.Event()
    readings: list[bool] = []

    class _Reader:
        busy = False

        async def tick_off_loop(self, *, acting: bool) -> bool:
            await let_go.wait()
            readings.append(acting)
            return True

    monkeypatch.setattr(device_load, "READER", _Reader())
    config = workers._PoolConfig.__new__(workers._PoolConfig)

    assert await config._others_busy(acting=True) is False
    assert readings == []
    let_go.set()
    assert await config._others_busy(acting=False) is True
    assert readings == [True, False]


@pytest.mark.unit
def test_the_worker_pool_waits_only_its_short_grace_at_a_stop() -> None:
    import ast

    from sift.wiring import workers

    tree = ast.parse(Path(workers.__file__).read_text(encoding="utf-8"))
    graces = [
        keyword.value
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "WorkerPool"
        for keyword in call.keywords
        if keyword.arg == "shutdown_grace"
    ]
    assert [getattr(one, "id", None) for one in graces] == ["STOP_GRACE_SECONDS"]
    assert 0 < workers.STOP_GRACE_SECONDS <= 3
