# SPDX-License-Identifier: AGPL-3.0-or-later
"""An ordinary test's application starts on a library this process made with this code's own steps,
and a test marked `starts_empty` gets a real first start: every step run, at this machine's costs."""

from __future__ import annotations

import gc
import os
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import subprocess
import sys
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import hardware
from sift.kernel.config import get_settings
from sift.kernel.content import ContentStore
from sift.kernel.db import DATABASE_FILENAME, Connection, Database, register_schema_initializer
from sift.kernel.jobs import WorkerPool
from sift.kernel.subprocess import run as run_tool
from sift.kernel.wiring import HARDWARE, part_of_app
from sift.main import create_app
from sift.slices import auth
from sift.slices.auth.crypto import resolve_argon2_params
from sift.testing import once_a_process, prepared_library
from sift.testing.prepared_library import STARTS_EMPTY, make_library, registered_now
from sift.wiring import lifespan

pytestmark = pytest.mark.integration

_SCHEMA = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY type, name"
_VERSIONS = "SELECT component, version FROM schema_version ORDER BY component"


@dataclass
class _Start:
    app: FastAPI
    #: The library's file as the application was about to open it; None where there was none.
    found: list[bytes | None] = field(default_factory=list)
    #: Whether the start listed this machine's own graphics cards, as only Windows is asked to.
    listed_cards: bool = False


@contextmanager
def _started(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Start]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    start = _Start(create_app())
    opened = Database.for_data_dir
    cards_of = hardware._cards_of

    def looked_at(data_dir: Path, **rest: Any) -> Database:
        path = data_dir / DATABASE_FILENAME
        start.found.append(path.read_bytes() if path.exists() else None)
        return opened(data_dir, **rest)

    async def heard(argv: list[str], **rest: Any) -> Any:
        # Asked for the cards only where Windows lists no adapter to this process.
        start.listed_cards |= argv[0] == "powershell.exe"
        return await run_tool(argv, **rest)

    def read(adapters: Sequence[hardware.Adapter]) -> list[hardware.Card]:
        start.listed_cards = True
        return cards_of(adapters)

    monkeypatch.setattr(Database, "for_data_dir", looked_at)
    monkeypatch.setattr(hardware, "run_tool", heard)
    monkeypatch.setattr(hardware, "_cards_of", read)
    try:
        with TestClient(start.app):
            yield start
    finally:
        get_settings.cache_clear()


def _read(path: Path, statement: str) -> list[tuple[object, ...]]:
    connection = sqlite3.connect(path)
    try:
        return connection.execute(statement).fetchall()
    finally:
        connection.close()


def _hashing_cost(start: _Start) -> auth.Argon2Params:
    return part_of_app(start.app, auth.SERVICE)._hasher.params


def test_an_ordinary_start_opens_the_library_this_process_made_from_this_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = prepared_library.prepared_library()
    assert library is not None
    assert library.process == os.getpid()
    assert library.made_of == registered_now()
    with _started(tmp_path, monkeypatch) as start:
        assert start.found == [library.file]
        assert _hashing_cost(start) == resolve_argon2_params(None)
        assert not start.listed_cards


async def test_an_ordinary_process_asks_the_programs_once_and_a_real_start_every_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    async def heard(argv: list[str], **rest: Any) -> Any:
        asked.append(Path(argv[0]).stem)
        return await run_tool(argv, **rest)

    monkeypatch.setattr(hardware, "run_tool", heard)
    settings = get_settings()
    first = await hardware._ask_the_programs(settings, (), cuda=False)
    assert asked == ["ffmpeg"]
    assert await hardware._ask_the_programs(settings, (), cuda=False) == first
    assert asked == ["ffmpeg"]
    monkeypatch.setattr(prepared_library._STATE, "ordinary", False)
    await hardware._ask_the_programs(settings, (), cuda=False)
    assert asked.count("ffmpeg") == 2


def test_only_a_first_ordinary_start_collects_everything_and_a_real_one_always_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    whole: list[str] = []
    collect = gc.collect

    def counted(generation: int = 2) -> int:
        if generation == 2:
            whole.append("collected")
        return collect(generation)

    def start(*, ordinary: bool) -> int:
        monkeypatch.setattr(prepared_library._STATE, "ordinary", ordinary)
        before = len(whole)
        with lifespan.boot_set_aside():
            return len(whole) - before

    monkeypatch.setattr(gc, "collect", counted)
    monkeypatch.setattr(once_a_process.STATE, "set_aside", False)
    asked = [
        start(ordinary=True),
        start(ordinary=True),
        start(ordinary=False),
        start(ordinary=True),
    ]
    # The real start's end lets go of what the first set aside, so the next one sets it aside again.
    assert asked == [1, 0, 1, 1]


@pytest.mark.starts_empty
def test_a_marked_start_makes_the_whole_library_from_an_empty_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _started(tmp_path, monkeypatch) as start:
        assert start.found == [None]
        ram = part_of_app(start.app, HARDWARE).total_ram_bytes
        assert _hashing_cost(start) == resolve_argon2_params(ram)
        assert start.listed_cards is (sys.platform == "win32")
        made = tmp_path / "data" / DATABASE_FILENAME
        prepared = tmp_path / "prepared.sqlite3"
        prepared.write_bytes(make_library().file)
        for statement in (_SCHEMA, _VERSIONS):
            assert _read(made, statement) == _read(prepared, statement)


#: What is by nature a start's own, by table and column. Every other value must be the same.
PER_START: dict[str, set[str]] = {
    # A task's random id, and the times it was queued at and is due.
    "jobs": {"id", "root_id", "created_at", "updated_at", "run_after"},
    "job_family_tallies": {"root_id"},
    # When the start looked for numbers an earlier benchmark had stored.
    "benchmark_numbers_settled": {"settled_at"},
}


def _rows(path: Path) -> dict[str, list[str]]:
    """Every table's rows, each as text and in order, without the columns in `PER_START`."""
    connection = sqlite3.connect(path)
    try:
        tables = [
            name
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name"
            )
        ]
        found = {}
        for table in tables:
            # nosemgrep: sift-no-string-built-sql (a table's name, read from the schema)
            read = connection.execute(f'SELECT * FROM "{table}"')  # noqa: S608
            kept = [
                at
                for at, column in enumerate(read.description)
                if column[0] not in PER_START.get(table, set())
            ]
            found[table] = sorted(repr([row[at] for at in kept]) for row in read)
        return found
    finally:
        connection.close()


#: One start and a clean stop in a process of its own: a process's second start is refused.
_ONE_START = """
import sys
from fastapi.testclient import TestClient
from sift.main import create_app
from sift.testing import prepared_library
if sys.argv[1] == "ordinary":
    prepared_library._STATE.ordinary = True
    prepared_library._STATE.library = prepared_library.make_library()
    prepared_library._install()
with TestClient(create_app()):
    pass
"""


def _started_alone(folder: Path, how: str) -> Path:
    """The library one start leaves, made in a fresh interpreter."""
    env = {**os.environ, "SIFT_DATA_DIR": str(folder / "data"), "SIFT_CACHE_DIR": str(folder / "c")}
    ran = subprocess.run(
        [sys.executable, "-c", _ONE_START, how],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr[-2000:]
    return folder / "data" / DATABASE_FILENAME


def test_a_start_on_the_prepared_library_leaves_the_rows_a_first_start_leaves(
    tmp_path: Path,
) -> None:
    first = _rows(_started_alone(tmp_path / "first", "first"))
    ordinary = _rows(_started_alone(tmp_path / "ordinary", "ordinary"))
    assert first.keys() == ordinary.keys()
    differing = sorted(table for table in first if first[table] != ordinary[table])
    assert not differing, differing
    # What only a start that ran to its end leaves: the tasks it queued and the work it priced.
    assert first["jobs"] and first["work_prices"], "the first start did not run to its end"


@pytest.mark.parametrize("given", [True, False])
def test_a_start_looks_for_what_is_owed_unless_its_library_was_just_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: bool
) -> None:
    about_rows: list[str] = []
    resumed = threading.Event()

    async def workers_wanted(_pool: WorkerPool) -> None:
        resumed.set()

    async def unclassified(_content: ContentStore) -> bool:
        about_rows.append("asked")
        return False

    monkeypatch.setattr(WorkerPool, "start", workers_wanted)
    monkeypatch.setattr(ContentStore, "any_unclassified", unclassified)
    path = tmp_path / "data" / DATABASE_FILENAME
    if not given:
        library = prepared_library.prepared_library()
        assert library is not None
        path.parent.mkdir()
        path.write_bytes(library.file)
    with _started(tmp_path, monkeypatch):
        assert resumed.wait(30)
    looked_for = _read(path, "SELECT COUNT(*) FROM jobs WHERE type = 'older_files'")
    asked = 0 if given else 1
    assert (len(about_rows), looked_for) == (asked, [(asked,)])


def test_a_start_with_other_components_is_never_given_the_prepared_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clean_registry: None
) -> None:
    ran: list[int] = []

    async def step(_connection: Connection, on_disk: int) -> None:
        ran.append(on_disk)

    register_schema_initializer("only_this_test_has_it", 1, step)
    with _started(tmp_path, monkeypatch) as start:
        assert start.found == [None]
        assert ran == [0]


def test_a_library_with_a_log_left_beside_it_is_never_given_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def left_open(path: Path) -> None:
        for suffix in ("", "-wal"):
            path.with_name(path.name + suffix).write_bytes(b"rows")

    monkeypatch.setattr(prepared_library, "_made_at", left_open)
    with pytest.raises(RuntimeError, match="not closed whole"):
        make_library()


def test_the_marker_is_the_one_the_tests_are_told_of(pytestconfig: pytest.Config) -> None:
    assert any(line.startswith(f"{STARTS_EMPTY}:") for line in pytestconfig.getini("markers"))
