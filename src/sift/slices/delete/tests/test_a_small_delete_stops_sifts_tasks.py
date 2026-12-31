# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete whose press waits for its answer stops Sift's own tasks on its files, as one handed to a
task does, and still says so of a file something else keeps open."""

from __future__ import annotations

import asyncio
import errno
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.content import LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue, WorkerPool, register_handler
from sift.slices.delete import service, unlinking
from sift.slices.delete.refusals import DeleteRefused
from sift.slices.delete.service import Deleter
from sift.testing.eventually import until

from .conftest import Library

pytestmark = [pytest.mark.usefixtures("clean_handlers"), pytest.mark.integration]


class Reading:
    """The files a task or a player has open, by name."""

    def __init__(self) -> None:
        self.by_a_task: set[str] = set()
        self.by_a_player: set[str] = set()
        self.runs = 0
        self.over = asyncio.Event()
        self.refused: Callable[[Path], None] = lambda _path: None

    def unlink(self, path: Path) -> None:
        if path.name in self.by_a_task | self.by_a_player:
            self.refused(path)
            raise OSError(errno.EBUSY, "in use", str(path))
        path.unlink()


@pytest.fixture
async def reading(job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Reading]:
    reading = Reading()

    async def reads(context: JobContext) -> None:
        name = str(context.payload["name"])
        reading.runs += 1
        reading.by_a_task.add(name)
        try:
            await reading.over.wait()
        finally:
            reading.by_a_task.discard(name)

    register_handler("thumbnail", reads, name="Test job")
    monkeypatch.setattr(service, "_unlink", reading.unlink)
    monkeypatch.setattr(unlinking, "PRESS_WAIT_SECONDS", 3.0)
    pool = WorkerPool(job_queue, concurrency=2)
    await pool.start()
    try:
        yield reading
    finally:
        reading.over.set()
        await pool.stop()


async def _one(deleter: Deleter, admin: Viewer, asset_id: str, _folder_id: str) -> None:
    await deleter.remove(asset_id, mode="disk", actor=admin)


async def _several(deleter: Deleter, admin: Viewer, asset_id: str, _folder_id: str) -> None:
    done = await deleter.remove_many([asset_id], mode="disk", actor=admin)
    if done.in_use:
        raise OSError(errno.EBUSY, "in use")


async def _folder(deleter: Deleter, admin: Viewer, _asset_id: str, folder_id: str) -> None:
    await deleter.remove_folder(folder_id, actor=admin)


Press = Callable[[Deleter, Viewer, str, str], Awaitable[None]]


@pytest.fixture
async def filed(
    library_store: LibraryStore,
    managed: Library,
    add_file: Any,
    job_queue: JobQueue,
    reading: Reading,
) -> tuple[str, str]:
    """A file in a folder, with a task of Sift's to run on it."""
    assert not reading.runs
    folder = await library_store.upsert_folder(managed.root.id, "harbor")
    stored = await add_file(managed, "harbor/clip.mp4", folder_id=folder.id)
    await job_queue.enqueue("thumbnail", {"asset_id": stored.asset.id, "name": "clip.mp4"})
    return stored.asset.id, folder.id


@pytest.mark.parametrize("press", [_one, _several, _folder])
async def test_a_file_sift_is_working_on_goes(
    press: Press,
    deleter: Deleter,
    admin: Viewer,
    managed: Library,
    filed: tuple[str, str],
    reading: Reading,
) -> None:
    await until(lambda: "clip.mp4" in reading.by_a_task)

    await press(deleter, admin, *filed)

    assert not (managed.path / "harbor" / "clip.mp4").exists()


@pytest.mark.parametrize("press", [_one, _several, _folder])
async def test_a_file_a_player_has_open_stays_and_its_task_runs_again(
    press: Press,
    deleter: Deleter,
    admin: Viewer,
    managed: Library,
    filed: tuple[str, str],
    reading: Reading,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await until(lambda: "clip.mp4" in reading.by_a_task)
    reading.by_a_player.add("clip.mp4")
    monkeypatch.setattr(unlinking, "PRESS_WAIT_SECONDS", 0.5)

    with pytest.raises((OSError, DeleteRefused)):
        await press(deleter, admin, *filed)

    assert (managed.path / "harbor" / "clip.mp4").exists()
    await until(lambda: reading.runs == 2 and "clip.mp4" in reading.by_a_task)


async def _yes(_asset_id: str) -> bool:
    return True


async def test_several_open_files_share_one_wait(
    deleter: Deleter,
    admin: Viewer,
    managed: Library,
    add_file: Any,
    filed: tuple[str, str],
    reading: Reading,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sift's own task on one lets go; the four a player has open are given up on together."""
    monkeypatch.setattr(unlinking, "PRESS_WAIT_SECONDS", 1.0)
    held = []
    for name in ("accepted.jpg", "accepted.png", "accepted.webp", "accepted.gif"):
        held.append((await add_file(managed, name, name)).asset.id)
        reading.by_a_player.add(name)

    ours, _folder = filed
    await until(lambda: "clip.mp4" in reading.by_a_task)
    began = time.monotonic()
    for one in (*held, ours):
        with pytest.raises(OSError, match="in use"):
            await deleter.remove(one, mode="disk", actor=admin, waits=False)
    refused_after = time.monotonic() - began

    stayed = await deleter.remove_held([*held, ours], actor=admin, may_go=_yes)

    assert refused_after < 1, "none waited"
    assert stayed == held
    assert time.monotonic() - began < 3
    assert not (managed.path / "harbor" / "clip.mp4").exists()


@pytest.mark.parametrize("why", ["written to", "not to go"])
async def test_an_open_file_that_may_not_go_any_more_stays(
    deleter: Deleter,
    admin: Viewer,
    managed: Library,
    filed: tuple[str, str],
    reading: Reading,
    why: str,
) -> None:
    await until(lambda: "clip.mp4" in reading.by_a_task)
    clip = managed.path / "harbor" / "clip.mp4"
    if why == "written to":
        clip.write_bytes(b"another film altogether")

    async def may_go(_asset_id: str) -> bool:
        return why != "not to go"

    assert await deleter.remove_held([filed[0]], actor=admin, may_go=may_go) == [filed[0]]

    assert clip.exists()
    await until(lambda: reading.runs == 2 and "clip.mp4" in reading.by_a_task)


@pytest.mark.parametrize("press", [_one, _several])
async def test_a_file_written_to_while_the_delete_waits_stays(
    press: Press,
    deleter: Deleter,
    admin: Viewer,
    managed: Library,
    filed: tuple[str, str],
    reading: Reading,
    temp_db: Database,
) -> None:
    await until(lambda: "clip.mp4" in reading.by_a_task)

    def written_to(path: Path) -> None:
        path.write_bytes(b"another film altogether")

    reading.refused = written_to

    if press is _one:
        with pytest.raises(
            DeleteRefused,
            match=r"Sift didn't delete the file because it changed after the last scan.",
        ):
            await press(deleter, admin, *filed)
    else:
        await press(deleter, admin, *filed)

    kept = managed.path / "harbor" / "clip.mp4"
    assert kept.read_bytes() == b"another film altogether"
    assert await temp_db.fetch_one("SELECT 1 FROM asset_locations", ()) is not None
