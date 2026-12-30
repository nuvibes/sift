# SPDX-License-Identifier: AGPL-3.0-or-later
"""What Sift asks a library folder outside a file's read (whether a file is still there, which
folders moved, what a new place lists) is given up as a read is, and concludes nothing."""

from __future__ import annotations

import asyncio
import importlib
import threading
import time
import zipfile
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import FolderRow, LibraryStore, Root, still_there
from sift.kernel.content.mounts import Storage
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.tests.silent_disk import Patience, Released, SilentDisk
from sift.slices.library_roots import (
    catch_up,
    jobs,
    moved_folders,
    relocation_check,
    scan_plan,
    sweeping,
    watcher,
)
from sift.slices.library_roots.relocation_check import FolderCheck
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.testing.library import a_png

pytestmark = pytest.mark.usefixtures("handlers")

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]
Hang = Callable[..., None]


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Released]:
    """The share is its own storage; whatever a test makes block, blocks until this is set. The
    waits are short from the moment a test plants a hang until the share answers again."""
    share = tmp_path / "share"
    monkeypatch.setattr(
        lanes,
        "storage_for",
        lambda path: Storage(key="share" if share in path.parents else "local", remote=False),
    )
    event = Released(Patience(monkeypatch))
    yield event
    event.set()


@pytest.fixture
def hangs(released: Released, monkeypatch: pytest.MonkeyPatch) -> Hang:
    """Make one blocking function wait for the share before it answers."""

    def hang(module: Any, name: str) -> None:
        real = getattr(module, name)

        def waits(*args: Any, **kwargs: Any) -> Any:
            released.wait(EVENTUALLY_SECONDS)
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, waits)
        released.patience.short()

    return hang


async def _answers_again(released: Released) -> None:
    released.set()
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while lanes.stuck():
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)
    released.patience.own()


@pytest.fixture
async def on_share(tmp_path: Path, library_store: LibraryStore) -> Root:
    day = tmp_path / "share" / "day"
    day.mkdir(parents=True)
    for index in range(2):
        (day / f"p{index}.png").write_bytes(a_png(index + 1, 8))
    return await library_store.create_root(name="Share", abs_path=tmp_path / "share")


Scan = Callable[[], Awaitable[None]]


@pytest.fixture
def scan(
    context_for: Context,
    on_share: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> Scan:
    async def run() -> None:
        context = await context_for(jobs.SCAN, {"root_id": on_share.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=reindexer)

    return run


async def test_a_sweep_that_cannot_ask_marks_nothing_missing(
    released: Released, hangs: Hang, scan: Scan, tmp_path: Path, temp_db: Database
) -> None:
    await scan()
    (tmp_path / "share" / "day" / "p0.png").unlink()
    hangs(still_there, "gone")
    with pytest.raises(lanes.StoppedAnswering):
        await scan()
    rows = await temp_db.fetch_all("SELECT status FROM asset_locations", ())
    assert [row["status"] for row in rows] == ["present", "present"]
    await _answers_again(released)
    await scan()
    rows = await temp_db.fetch_all("SELECT status FROM asset_locations", ())
    assert sorted(row["status"] for row in rows) == ["missing", "present"]


@pytest.mark.parametrize("question", ["_folders_that_moved", "_differences"])
async def test_a_catch_up_that_cannot_ask_waits_and_records_nothing(
    released: Released,
    hangs: Hang,
    scan: Scan,
    question: str,
    on_share: Root,
    context_for: Context,
    library_store: LibraryStore,
    service: LibraryService,
    temp_db: Database,
) -> None:
    await scan()
    await temp_db.execute("UPDATE jobs SET state = 'done'")
    await temp_db.execute("UPDATE folders SET seen_mtime = 1")
    hangs(jobs, question)
    catching_up = await context_for(jobs.RECONCILE, {"root_id": on_share.id})
    with pytest.raises(lanes.StoppedAnswering):
        await jobs.reconcile(catching_up, service=service)
    folders = await library_store.folders_in_root(on_share.id)
    assert {one.seen_mtime for one in folders} == {1}, "a folder nobody looked at is not recorded"
    await _answers_again(released)


async def test_a_refusal_and_a_folder_that_cannot_be_asked_about_are_kept(
    released: Released, hangs: Hang, tmp_path: Path, on_share: Root
) -> None:
    hangs(sweeping, "_definitely_gone")
    hangs(moved_folders, "_there_now")
    root_abs = tmp_path / "share"
    with pytest.raises(lanes.StoppedAnswering):
        await sweeping._forget_gone_refusals(
            None,  # type: ignore[arg-type]
            root_id=on_share.id,
            root_abs=root_abs,
            under=".",
            refused={"day/broken.png": (1, 1)},
            walked=set(),
            only=["day/broken.png"],
        )
    await _answers_again(released)
    released.clear()
    walk = sweeping_walk()
    with pytest.raises(lanes.StoppedAnswering):
        await moved_folders._standing_now(walk, "", ["day"], root_abs)
    await _answers_again(released)


def sweeping_walk() -> Any:
    from sift.slices.library_roots.walking import Walk

    return Walk(files=(), directories=(), looked=True)


def test_each_loop_over_a_share_asks_nothing_more_once_given_up(tmp_path: Path) -> None:
    given_up = lanes.Moved(1.0)
    given_up.abandoned = True
    (tmp_path / "day").mkdir()
    folder = FolderRow(
        id="f",
        root_id="r",
        parent_id="top",
        rel_path="day",
        name="day",
        seen_mtime=1.0,
    )
    assert catch_up._folders_that_moved(tmp_path, [folder])[0], "it moved"
    assert catch_up._folders_that_moved(tmp_path, [folder], given_up) == ([], set())
    assert sweeping._definitely_gone(tmp_path, ["gone.png"]) == ["gone.png"]
    assert sweeping._definitely_gone(tmp_path, ["gone.png"], given_up) == []
    assert moved_folders._there_now(["gone"], tmp_path) == set()
    assert moved_folders._there_now(["gone"], tmp_path, given_up) == {"gone"}, "not said to go"


async def test_a_new_place_that_stops_answering_cannot_be_read(
    released: Released,
    hangs: Hang,
    scan: Scan,
    on_share: Root,
    tmp_path: Path,
    temp_db: Database,
    library_store: LibraryStore,
) -> None:
    await scan()

    def the_same_place() -> FolderCheck:
        place = tmp_path / "share"
        return FolderCheck(root_id=on_share.id, name="Share", old_path=place, new_path=place)

    answers = the_same_place()
    await relocation_check._check_folder(temp_db, library_store, answers, threading.Event())
    assert (answers.verdict, answers.sampled) == ("go", 2)
    for question in ("_identity_settled", "_list_place"):
        released.clear()
        hangs(relocation_check, question)
        silent = the_same_place()
        await relocation_check._check_folder(temp_db, library_store, silent, threading.Event())
        assert (silent.verdict, silent.unreadable) == ("refused", True), question
        await _answers_again(released)


async def test_a_plan_that_cannot_open_an_archive_says_the_folder_did_not_answer(
    released: Released,
    hangs: Hang,
    on_share: Root,
    tmp_path: Path,
    context_for: Context,
    service: LibraryService,
) -> None:
    with zipfile.ZipFile(tmp_path / "share" / "set.zip", "w") as writing:
        writing.writestr("one.png", a_png(9, 8))
    rows = await context_for(jobs.SCAN, {"root_id": on_share.id})
    assert (await scan_plan.plan_scan(rows, service, on_share)).archives == 1
    hangs(scan_plan, "_claimed_inside")
    assert not (await scan_plan.plan_scan(rows, service, on_share)).answered
    await _answers_again(released)


async def test_a_burst_that_cannot_be_asked_about_is_kept_and_scanned_once_it_answers(
    released: Released,
    hangs: Hang,
    on_share: Root,
    tmp_path: Path,
    library_store: LibraryStore,
    job_queue: JobQueue,
) -> None:
    clock = [0.0]
    watching = watcher.LibraryWatcher(
        library_store, job_queue, quiet_seconds=5.0, clock=lambda: clock[0]
    )
    watching._bases[on_share.id] = tmp_path / "share"
    watching._notice(on_share.id, tmp_path / "share" / "day" / "p0.png")
    hangs(watcher, "_measure")
    clock[0] = 6.0
    await watching._sweep_pending()
    assert [one.due for one in watching._pending.values()] == [11.0], "asked again a wait later"
    await _answers_again(released)
    for _ in range(3):
        clock[0] += 6.0
        await watching._sweep_pending()
    assert not watching._pending
    assert len(await job_queue.queued_payloads(jobs.SCAN)) == 1


async def test_where_a_folder_is_is_said_while_its_drive_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # By its name: the package's own `router` is the routes.
    router = importlib.import_module("sift.slices.library_roots.router")
    (tmp_path / "clips").mkdir()
    made = (await router._on_the_disk(tmp_path, "clips"))[1]
    assert made is not None
    drive = SilentDisk(monkeypatch, drive=tmp_path)
    drive.hangs(router, "_created_at", about=tmp_path)
    assert await router._on_the_disk(tmp_path, "clips") == (tmp_path / "clips", None)
    await drive.answers()
