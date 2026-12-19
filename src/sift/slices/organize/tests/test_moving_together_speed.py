# SPDX-License-Identifier: AGPL-3.0-or-later
"""How fast a rule's task moves many small files, and one large one, to fake slow targets.

Four targets, each a fixed wait for every file made, flushed, closed, opened again and named, and
nothing else slowed: a share, where files in flight together wait side by side; a serial disk,
where each of those steps holds one lock, though Sift's own work for a file still overlaps it; a
thrashing disk, serial and paying a seek whenever it turns to another file; and a share that starts
thrashing half way through a move. Each is moved to one file at a time, four at a time, and at the
pace a move finds, first on a storage new to moves and then again once it has settled.

Run only when asked, as it measures time: `MOVES_BENCH_FILES=400` moves that many small files and
adds each line to the file named in `MOVES_BENCH_OUT`.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import JobQueue
from sift.slices.organize import flight, moving, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.flight import Pace
from sift.slices.organize.moving import Mover
from sift.slices.organize.service import Organizer

from .conftest import CORPUS, Library
from .test_moving import _mover, _Owed, _rule, _Task

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not os.environ.get("MOVES_BENCH_FILES"), reason="measures time; run on ask"),
]

#: The target's wait for each file made, flushed, closed, opened again and named, in seconds.
LATENCY = 0.01

#: A small file, and the large one.
SMALL = 256 * 1024
LARGE = 96 * 1024 * 1024


class _Target:
    """The fake target: its waits side by side; or one at a time once `serial`; or, once
    `thrashing`, one at a time and a seek of three waits whenever it turns to another file, as a
    spinning disk does."""

    def __init__(
        self, *, serial: bool = False, thrashing: bool = False, thrashes_after: int | None = None
    ) -> None:
        self.serial, self.thrashing = serial, thrashing
        self._after = thrashes_after
        self._lock = threading.Lock()
        self._last = ""
        self.placed = 0

    @contextlib.contextmanager
    def _turn(self, name: str) -> Iterator[None]:
        if not (self.serial or self.thrashing):
            yield
            return
        with self._lock:
            if self.thrashing and name != self._last:
                time.sleep(LATENCY * 3)
            self._last = name
            yield

    def slowed(self, real: Callable[..., Any], waits: int, *, places: bool = False) -> Any:
        def slow(*args: Any, **kwargs: Any) -> Any:
            staging = next(str(one) for one in args if str(one).endswith(transfer.WORKING_SUFFIX))
            with self._turn(staging):
                time.sleep(LATENCY * waits)
                done = real(*args, **kwargs)
            if places:
                self.placed += 1
                if self._after is not None and self.placed >= self._after:
                    self.thrashing = True
            return done

        return slow


class _Widths:
    """The widths a move stepped to, as it logs them."""

    def __init__(self) -> None:
        self.seen: list[int] = []

    def info(self, event: str, **fields: Any) -> None:
        if event == "organize.move_width":
            self.seen.append(int(fields["width"]))

    def warning(self, event: str, **fields: Any) -> None:
        return None


def _use(monkeypatch: pytest.MonkeyPatch, target: _Target) -> _Widths:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)
    # Made, flushed and closed; opened again to read back; named.
    monkeypatch.setattr(transfer, "copy_checked", target.slowed(transfer.copy_checked, 3))
    monkeypatch.setattr(transfer, "read_back", target.slowed(transfer.read_back, 2))
    monkeypatch.setattr(transfer, "place", target.slowed(transfer.place, 1, places=True))
    monkeypatch.setattr(flight, "_SETTLED", {})
    widths = _Widths()
    monkeypatch.setattr(flight, "log", widths)
    return widths


@pytest.fixture
async def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
) -> Mover:
    await temp_db.initialize_schema()
    queue = JobQueue(temp_db)
    return _mover(organizer, temp_db, content_store, library_store, queue, access, _Owed(), [])


async def _files(
    content_store: ContentStore,
    settings: Settings,
    library: Library,
    count: int,
    size: int,
    *,
    first: int = 0,
) -> None:
    head = (CORPUS / "accepted.mp4").read_bytes()
    for number in range(first, first + count):
        target = library.path / f"clip{number:05}.mp4"
        target.write_bytes(head + number.to_bytes(4, "big") + bytes(size - len(head) - 4))
        checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
        await content_store.ingest(checked, root_id=library.root.id, rel_path=target.name)


async def _timed(mover: Mover, library_store: LibraryStore, managed: Library, to: Library) -> float:
    rule = await _rule(mover, library_store, managed, to)
    started = time.perf_counter()
    await mover.run(_Task({"rule_id": rule.id}))  # type: ignore[arg-type]
    return time.perf_counter() - started


TARGETS = {
    "share": lambda count: _Target(),
    "serial": lambda count: _Target(serial=True),
    "thrashing": lambda count: _Target(thrashing=True),
    "turns thrashing": lambda count: _Target(thrashes_after=count // 2),
}


@pytest.mark.parametrize("pace", ["one", "four", "found", "found again"])
@pytest.mark.parametrize("kind", list(TARGETS))
async def test_small_files(
    kind: str,
    pace: str,
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    count = int(os.environ.get("MOVES_BENCH_FILES", "0"))
    target = TARGETS[kind](count)
    widths = _use(monkeypatch, target)
    if pace in ("one", "four"):
        held = 1 if pace == "one" else 4
        monkeypatch.setattr(moving, "pace_for", lambda inside: Pace(cap=held, width=held))
    if pace == "found again":
        await _files(content_store, settings, managed, count, SMALL, first=count)
        await _timed(mover, library_store, managed, second_managed)
        target.thrashing, target.placed, widths.seen = kind == "thrashing", 0, []
    await _files(content_store, settings, managed, count, SMALL)

    seconds = await _timed(mover, library_store, managed, second_managed)

    moved = len(list(second_managed.path.iterdir()))
    assert moved == count * (2 if pace == "found again" else 1)
    steps = " -> ".join(str(one) for one in widths.seen) or "none"
    _said(
        f"{kind}, {pace}: {count} files in {seconds:.2f} s, {count / seconds:.1f} files/s,"
        f" widths {steps}"
    )


@pytest.mark.parametrize("pace", ["one", "found"])
async def test_one_large_file(
    pace: str,
    mover: Mover,
    content_store: ContentStore,
    library_store: LibraryStore,
    settings: Settings,
    managed: Library,
    second_managed: Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use(monkeypatch, _Target())
    if pace == "one":
        monkeypatch.setattr(moving, "pace_for", lambda inside: Pace(cap=1, width=1))
    await _files(content_store, settings, managed, 1, LARGE)

    seconds = await _timed(mover, library_store, managed, second_managed)

    megabytes = LARGE / 1_000_000
    _said(f"large, {pace}: {megabytes:.0f} MB in {seconds:.2f} s, {megabytes / seconds:.0f} MB/s")


def _said(line: str) -> None:
    out = os.environ.get("MOVES_BENCH_OUT")
    if out:
        with Path(out).open("a", encoding="utf-8") as said:
            said.write(line + "\n")
