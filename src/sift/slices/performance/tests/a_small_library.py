# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library whose storage is really measured: real files on a real disk, the runner, the storage
watch and the benchmark job on a queue, with the encodes stood in for and the clock moved by hand."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.jobs import JobContext, JobQueue, register_handler, registered_handlers
from sift.slices.performance import runner as running
from sift.slices.performance import selftest
from sift.slices.performance.benchmark import (
    BENCHMARK,
    AutomaticRun,
    FirstBenchmark,
    FirstFolder,
    ask_for_run,
    run_benchmark,
)
from sift.slices.performance.selftest import Decode, StorageCurve, StorageToMeasure
from sift.slices.performance.storage_watch import StorageWatch
from sift.slices.performance.tests.test_runner import a_runner, a_store

ENDED = ("set", "agreed", "failed", "gave_way")


@dataclass(frozen=True)
class Folder:
    name: str
    abs_path: str


class Said(FirstBenchmark):
    """Every start and every end the toasts would be handed, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.starts: list[str] = []
        self.ends: list[str] = []

    def now(self, run: AutomaticRun) -> None:
        super().now(run)
        if run.state in ENDED:
            self.ends.append(run.said)
        elif run.state == "waiting":
            self.starts.append(run.job_id)


class Library:
    """Library folders on this disk, and what Sift's measuring of them came to."""

    def __init__(self, tmp_path: Path, queue: JobQueue) -> None:
        self.tmp_path = tmp_path
        self.queue = queue
        self.folders: list[Folder] = []
        self.first = Said()
        self.measured: list[StorageCurve] = []
        self.pauses = 0
        self.clock = 1000.0

    async def roots(self) -> list[Folder]:
        return self.folders

    async def started(self) -> Library:
        """The runner and the watch as a start of Sift makes them, on the rates kept so far."""
        store = await a_store(self.tmp_path)
        self.runner = a_runner(self.tmp_path, store)
        self.runner._storages = partial(running.storages_to_measure, self)
        self.watch = StorageWatch(
            runner=self.runner,
            queue=self.queue,
            first=self.first,
            clock=lambda: self.clock,
            quiet=lambda _storage: lambda: False,
        )
        self.trigger = FirstFolder(
            runner=self.runner,
            queue=self.queue,
            roots=self._count,
            first=self.first,
            storage=self._storage_of,
        )
        return self

    async def _count(self) -> int:
        return len(self.folders)

    async def _storage_of(self, root_id: str) -> StorageToMeasure | None:
        path = Path(next(one.abs_path for one in self.folders if one.name == root_id))
        return next((one for one in await self.runner.storages() if path in one.roots), None)

    def folder(self, name: str, *, files: int = 3, size: int = 100_000) -> Path:
        """A folder of `files` files on this disk."""
        made = self.tmp_path / name
        made.mkdir()
        for index in range(files):
            (made / f"{index}.jpg").write_bytes(b"x" * size)
        return made

    async def add(self, path: Path) -> None:
        """Add a library folder, and let what that queues run."""
        self.folders.append(Folder(path.name, str(path)))
        await self.trigger(path.name, "admin-1", True)
        await self.run_queued()

    async def press_run(self) -> None:
        await ask_for_run(self.queue, requested_by="admin-1")
        await self.run_queued()

    async def hours_pass(self, hours: int = 3) -> None:
        """The watch looks each minute, and whatever it queues runs."""
        for _ in range(hours * 60):
            self.clock += 60.0
            await self.watch.look()
            await self.run_queued()

    async def run_queued(self) -> None:
        while (job := await self.queue.claim("worker-one", only=(BENCHMARK,))) is not None:
            await run_benchmark(
                JobContext(job=job, worker_id="worker-one", queue=self.queue),
                runner=self.runner,
                first=self.first,
                saves=self,
                current=self._current,
                notify=self._notify,
                storage_of=self._storage_of,
                storages=self.watch,
            )
            await self.queue.complete(job.id, "worker-one")

    async def _current(self) -> dict[str, int]:
        return {}

    async def _notify(self, _changed: set[str]) -> None:
        return None

    async def apply_as_sift(
        self, updates: dict[str, Any], *, via: str, queue: str, title: str, detail: str
    ) -> str | None:
        return None


async def _nothing(_context: object) -> None:
    return None


async def a_library(tmp_path: Path, queue: JobQueue, monkeypatch: pytest.MonkeyPatch) -> Library:
    """An empty library on a device never measured. Only the video tools are stood in for: each
    storage is walked and read by the real `measure_storage`."""
    library = Library(tmp_path, queue)

    async def build(into: Path, _settings: object) -> Path:
        return into / selftest.CLIP_NAME

    async def encode(*_args: object) -> bool:
        return True

    async def decoder(*_args: object, **_kwargs: object) -> Decode:
        return Decode(frames_per_second=300.0, seek_seconds=0.05)

    read, pause = selftest.measure_storage, queue.pause_waiting_for_benchmark

    async def counted(one: StorageToMeasure, **how: Any) -> StorageCurve:
        curve = await read(one, **how)
        library.measured.append(curve)
        return curve

    async def paused() -> int:
        library.pauses += 1
        return await pause()

    monkeypatch.setattr(selftest, "build_clip", build)
    monkeypatch.setattr(selftest, "measure_storage", counted)
    monkeypatch.setattr(
        selftest, "measure", partial(selftest.measure, encode=encode, measure_decoder=decoder)
    )
    monkeypatch.setattr(queue, "pause_waiting_for_benchmark", paused)
    if BENCHMARK not in registered_handlers():
        register_handler(BENCHMARK, _nothing, name="Benchmarking the computer running Sift")
    return await library.started()
