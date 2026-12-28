# SPDX-License-Identifier: AGPL-3.0-or-later
"""What cannot be measured for a lasting reason is remembered with the library's folders: neither a
Build nor the storage watch asks again until a folder is added, it is said once, and a press of Run
now still runs it."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.performance import choosing, rates, selftest, selftest_reads
from sift.slices.performance import runner as running
from sift.slices.performance.benchmark import GONE
from sift.slices.performance.budget import STORAGE, Budget
from sift.slices.performance.rates import FailedRun, RatesStore
from sift.slices.performance.selftest import (
    OUT_OF_TIME,
    TOO_FEW_FOUND,
    TOO_FEW_LARGE,
    StorageCurve,
)
from sift.slices.performance.storage_watch import (
    NOT_AGAIN,
    NOT_MEASURED,
    READ_BY_OTHERS,
    READ_NOW,
    RETRY_SECONDS,
    STORAGE_KEPT,
    TRIES_AGAIN,
    WAITING,
)
from sift.slices.performance.tests.a_small_library import Folder, Library, a_library
from sift.slices.performance.tests.test_runner import a_machine

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("first_folder_benchmarks")]

#: The whole sentence a storage of small files is told about with.
SAID = f"{NOT_MEASURED} {TOO_FEW_LARGE}. {NOT_AGAIN}."
#: And one whose files Sift did not find this time.
PASSING = f"{NOT_MEASURED} {TOO_FEW_FOUND}. {TRIES_AGAIN}."


@pytest.fixture
async def library(tmp_path: Path, job_queue: JobQueue, monkeypatch: pytest.MonkeyPatch) -> Library:
    return await a_library(tmp_path, job_queue, monkeypatch)


async def _remembered(library: Library) -> FailedRun | None:
    (one,) = await library.runner.storages()
    return await library.runner._rates.failed_run(a_machine().profile, one.storage)


def _told(library: Library) -> int:
    return sum(NOT_MEASURED in said for said in library.first.ends)


# --- a storage of small files --------------------------------------------------------------------


async def test_three_small_files_are_measured_once_and_said_once(library: Library) -> None:
    clips = library.folder("clips")
    await library.add(clips)

    assert [(one.failed, one.lasting) for one in library.measured] == [(TOO_FEW_LARGE, True)]
    assert len(library.first.ends) == 1 and library.first.ends[0].endswith(f" {SAID}")
    kept = await _remembered(library)
    assert kept is not None and kept.folders == (str(clips),)
    assert await library.runner.answered(), "a Build asks for nothing"

    await library.hours_pass()
    await library.started()
    await library.hours_pass()

    assert (len(library.measured), library.pauses, len(library.first.ends)) == (1, 1, 1)
    assert list(library.runner.unmeasured.values()) == [f"{TOO_FEW_LARGE}. {NOT_AGAIN}"]


async def test_the_watch_s_own_run_of_it_is_said_once(library: Library) -> None:
    """A device measured by a version that kept no storage's failure: one more run, and no more."""
    await library.add(library.folder("clips"))
    (one,) = await library.runner.storages()
    await library.runner._rates.remember_failed(a_machine().profile, None, one.storage)
    before = len(library.first.ends)

    await library.hours_pass()

    assert (len(library.measured), library.pauses) == (2, 2)
    assert library.first.ends[before:] == [SAID]


async def test_a_folder_added_asks_again_once(library: Library) -> None:
    await library.add(library.folder("clips"))
    await library.add(library.folder("more"))

    assert (len(library.measured), library.pauses) == (2, 2), "a run of the storage alone"
    assert library.first.ends[1:] == [SAID], "what comes next is said once, not twice"
    assert READ_NOW not in SAID
    await library.hours_pass()
    assert (len(library.measured), _told(library)) == (2, 2)


async def test_a_folder_added_beside_another_run_is_asked_for_by_the_watch(
    library: Library,
) -> None:
    await library.add(library.folder("clips"))
    await library.hours_pass(1)
    more = library.folder("more")
    library.folders.append(Folder(more.name, str(more)))

    await library.watch.look()
    assert list(library.runner.unmeasured.values()) == [WAITING]
    await library.hours_pass()

    assert (len(library.measured), _told(library)) == (2, 2)


async def test_a_folder_taken_away_asks_for_nothing(library: Library) -> None:
    await library.add(library.folder("clips"))
    await library.add(library.folder("more"))
    library.folders.pop()

    await library.hours_pass()

    assert len(library.measured) == 2


async def test_run_now_asks_again_and_a_number_forgets_the_failure(library: Library) -> None:
    clips = library.folder("clips")
    await library.add(clips)
    await library.press_run()
    assert len(library.measured) == 2 and await _remembered(library) is not None

    for index in range(2):
        with open(clips / f"{index}.mp4", "wb") as video:
            video.truncate(selftest.SAMPLE_FLOOR_BYTES)
    await library.press_run()

    assert len(library.measured) == 3 and library.measured[2].failed is None
    assert await _remembered(library) is None


# --- a passing failure ---------------------------------------------------------------------------


async def test_a_storage_that_did_not_answer_is_tried_again(library: Library) -> None:
    clips = library.folder("clips")
    away = clips.rename(library.tmp_path / "away")
    await library.add(clips)
    assert library.measured[0].failed == selftest.TOO_FEW_FOUND
    assert await _remembered(library) is None

    await library.hours_pass()

    assert len(library.measured) == 1 + len(RETRY_SECONDS) + 1
    assert library.first.ends[1:] == [PASSING], "the folder's own benchmark measured the rest"
    away.rename(clips)


async def test_a_storage_tried_again_is_said_once_and_not_after_a_restart(
    library: Library,
) -> None:
    clips = library.folder("clips")
    away = clips.rename(library.tmp_path / "away")
    await library.add(clips)
    await library.hours_pass()
    tries = len(library.measured)
    starts, ends = len(library.first.starts), list(library.first.ends)

    await library.started()
    await library.hours_pass()

    assert len(library.measured) > tries, "Sift goes on trying"
    assert (len(library.first.starts), library.first.ends) == (starts, ends), "without a word"
    assert TOO_FEW_FOUND in next(iter(library.runner.unmeasured.values())), "Settings says why"
    away.rename(clips)


async def test_another_reason_and_another_folder_are_each_said(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    clips = library.folder("clips")
    clips.rename(library.tmp_path / "away")
    await library.add(clips)
    await library.hours_pass(1)
    assert library.first.ends[1:] == [PASSING]

    async def busy(one: selftest.StorageToMeasure, **_how: object) -> StorageCurve:
        return StorageCurve(one.storage, one.label, one.remote, why=choosing.BUSY, sure=False)

    reads = selftest.measure_storage
    monkeypatch.setattr(selftest, "measure_storage", busy)
    await library.hours_pass()
    assert [READ_BY_OTHERS in said for said in library.first.ends[1:]] == [False, True]

    monkeypatch.setattr(selftest, "measure_storage", reads)
    more = library.folder("more")
    more.rename(library.tmp_path / "gone")
    await library.add(more)
    assert TOO_FEW_FOUND in library.first.ends[-1], "a new folder is told of by its own add"
    said = len(library.first.ends)
    assert said == 4
    await library.hours_pass()
    assert len(library.first.ends) == said


async def test_a_try_that_measures_is_said_and_a_later_failure_is_news_again(
    library: Library,
) -> None:
    clips = library.folder("clips")
    away = clips.rename(library.tmp_path / "away")
    await library.add(clips)
    await library.hours_pass(1)
    assert library.first.ends[1:] == [PASSING]
    (one,) = await library.runner.storages()
    assert await library.runner.reasons_told(one.storage) == {TOO_FEW_FOUND}

    away.rename(clips)
    for index in range(2):
        with open(clips / f"{index}.mp4", "wb") as video:
            video.truncate(selftest.SAMPLE_FLOOR_BYTES)
    await library.hours_pass()

    assert library.first.ends[2:] == [STORAGE_KEPT]
    assert await library.runner.reasons_told(one.storage) == frozenset()


async def _tried_and_told(library: Library) -> tuple[Path, str]:
    """A folder whose files are not found, tried by the watch and said once; and its storage."""
    clips = library.folder("clips")
    clips.rename(library.tmp_path / "away")
    await library.add(clips)
    await library.hours_pass(1)
    assert library.first.ends[1:] == [PASSING]
    (one,) = await library.runner.storages()
    return clips, one.storage


async def test_a_folder_taken_away_and_added_again_is_answered_and_the_watch_stays_silent(
    library: Library,
) -> None:
    """Adding a folder is always answered, with a reason said before too; the reason stays the
    one kept, so the tries after it have nothing new to say."""
    clips, storage = await _tried_and_told(library)
    library.folders.clear()
    await library.watch.look()

    await library.add(clips)

    assert len(library.first.ends) == 3 and TOO_FEW_FOUND in library.first.ends[-1]
    assert await library.runner.reasons_told(storage) == {TOO_FEW_FOUND}
    tries = len(library.measured)
    await library.hours_pass()
    assert len(library.measured) > tries, "Sift goes on trying"
    assert len(library.first.ends) == 3, "without a word"


async def test_a_silent_try_whose_folder_goes_meanwhile_ends_without_a_word(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last folder there is removed while the run waits for other work to pause. The task's
    row says there was nothing to measure; the toasts, told of the try before, hear nothing."""
    await _tried_and_told(library)
    said = library.first.run
    pause = library.queue.pause_waiting_for_benchmark
    noted: list[str] = []

    async def folder_goes() -> int:
        library.folders.clear()
        return await pause()

    async def note(_context: JobContext, text: str) -> None:
        noted.append(text)

    monkeypatch.setattr(library.queue, "pause_waiting_for_benchmark", folder_goes)
    monkeypatch.setattr(JobContext, "set_note", note)
    tries = len(library.measured)
    await library.hours_pass()

    assert noted[-1] == GONE
    assert len(library.measured) == tries
    assert library.first.run == said


async def test_reasons_kept_in_a_shape_sift_cannot_read_are_said_again(
    library: Library, temp_db: Database
) -> None:
    """The measured numbers beside them stand; the reason is only told once more."""
    _clips, storage = await _tried_and_told(library)
    store = library.runner._rates
    kept = await store.load(a_machine().profile)
    assert kept is not None and storage in kept.told
    row = await store._db.fetch_one("SELECT measurement FROM machine_rates")
    assert row is not None
    text = json.loads(row["measurement"])
    text["told"] = {storage: ["an older shape"]}
    await store._db.execute("UPDATE machine_rates SET measurement = ?", (json.dumps(text),))

    await library.started()

    again = await library.runner._rates.load(a_machine().profile)
    assert again is not None and again.told == {}
    assert again.measurement == kept.measurement and again.storages == kept.storages
    before = len(library.first.ends)
    await library.hours_pass()
    assert library.first.ends[before:] == [PASSING]


async def test_a_storage_with_no_time_left_fails_in_passing() -> None:
    """The stage's own answer where its time was used before a storage's turn."""
    one = selftest.StorageToMeasure("C:\\", "Clips", False, ())
    spent = Budget(0.0, {STORAGE: 1.0})
    curves = await selftest._read_storages(
        (one,), selftest.measure_storage, 1, spent, lambda _read: None
    )
    assert [(curve.failed, curve.lasting) for curve in curves] == [(OUT_OF_TIME, False)]


@pytest.mark.parametrize(
    "passing",
    [{"failed": OUT_OF_TIME}, {"why": choosing.BUSY, "sure": False}],
    ids=["out of time", "read by something else"],
)
async def test_a_passing_failure_is_never_remembered(
    library: Library, monkeypatch: pytest.MonkeyPatch, passing: dict[str, Any]
) -> None:
    await library.add(library.folder("clips"))

    async def failed(one: selftest.StorageToMeasure, **_how: object) -> StorageCurve:
        return StorageCurve(one.storage, one.label, one.remote, **passing)

    monkeypatch.setattr(selftest, "measure_storage", failed)
    (one,) = await library.runner.storages()
    await library.runner.measure_storage(one.storage)

    assert await _remembered(library) is None, "nor does an older one stand after it"


# --- which walks another walk would only repeat --------------------------------------------------


def _missed(roots: list[Path], **how: Any) -> list[Path]:
    missed: list[Path] = []
    selftest_reads.walk_folders(roots, missed=missed, **how)
    return missed


def test_a_walk_says_which_folders_another_walk_may_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    full, empty, gone = (tmp_path / name for name in ("full", "empty", "gone"))
    for folder in (full, empty, full / "a", full / "b"):
        folder.mkdir()
    (full / "a" / "1.jpg").write_bytes(b"x")

    assert _missed([full]) == [], "an empty folder under a root is only empty"
    assert _missed([full, empty, gone]) == [empty, gone], "an unmounted drive's root looks empty"
    ticks = iter(range(100))
    assert _missed([full], seconds=1.5, clock=lambda: next(ticks)) == [full / "a", full / "b"]
    assert _missed([full], entries=2) == [], "a walk that reached its size reaches it again"

    listing = os.scandir

    def refused(error: OSError) -> None:
        def scandir(folder: Any) -> Any:
            if Path(folder).name == "a":
                raise error
            return listing(folder)

        monkeypatch.setattr(os, "scandir", scandir)

    refused(PermissionError(errno.EACCES, "closed"))
    assert _missed([full]) == [], "a closed folder is closed to every walk"
    assert _missed([full / "a"]) == [full / "a"], "a root that is closed may be a lost sign-in"
    refused(OSError(errno.EIO, "gone away"))
    assert _missed([full]) == [full / "a"]


# --- the whole run -------------------------------------------------------------------------------


async def test_a_device_with_no_encoder_is_asked_about_once_until_a_folder_is_added(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_encoder(*_args: object) -> Path:
        raise OSError("no encoder")

    works = selftest.build_clip
    monkeypatch.setattr(selftest, "build_clip", no_encoder)
    for name in ("clips", "more"):
        path = library.folder(name)
        library.folders.append(Folder(name, str(path)))
    assert not await library.runner.answered(), "never measured: a Build asks first"

    await library.runner.run()

    assert await library.runner.rates() is None, "a failure is never kept as rates"
    assert await library.runner.answered(), "the same folders would fail the same way"
    await library.started()
    assert await library.runner.answered(), "and after a restart"
    taken = library.folders.pop()
    assert await library.runner.answered(), "a folder taken away changes nothing"
    library.folders += [taken, Folder("third", str(library.folder("third")))]
    assert not await library.runner.answered()

    monkeypatch.setattr(selftest, "build_clip", works)
    await library.runner.run()
    assert await library.runner._rates.failed_run(a_machine().profile) is None


async def test_a_whole_run_that_ran_out_of_time_is_asked_again(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(running, "WHOLE_SECONDS", 0.0)
    library.folders.append(Folder("clips", str(library.folder("clips"))))

    await library.runner.run()

    measured = library.runner.state.measurement
    assert measured is not None and measured.failed == OUT_OF_TIME
    assert not await library.runner.answered()


# --- the table -----------------------------------------------------------------------------------

#: The table as version 3 made it: whole runs alone, one row a profile.
_AT_VERSION_3 = """
CREATE TABLE benchmark_failed (
  profile   TEXT PRIMARY KEY,
  failed    TEXT NOT NULL,
  folders   TEXT NOT NULL,
  failed_at INTEGER NOT NULL
)
"""


@pytest.mark.parametrize("on_disk", [2, 3])
async def test_a_library_from_before_keeps_both_kinds_of_failure(
    tmp_path: Path, on_disk: int
) -> None:
    whole, storage = FailedRun("whole", ("C:\\clips",), 5), FailedRun("one", ("C:\\clips",), 6)
    database = Database(tmp_path / "older.sqlite3")
    await database.connect()
    try:
        async with database.write() as connection:
            await connection.execute(rates._CREATE_MACHINE_RATES)
            if on_disk == 3:
                await connection.execute(_AT_VERSION_3)
                await connection.execute(
                    "INSERT INTO benchmark_failed VALUES ('abc', 'whole', '[\"C:\\\\clips\"]', 5)"
                )
            await rates.initialize(connection, on_disk)
        store = RatesStore(database)
        assert await store.failed_run("abc") == (whole if on_disk == 3 else None)
        await store.remember_failed("abc", storage, "C:\\")
        await store.remember_failed("abc", None)
        assert await store.failed_run("abc") is None
        assert await store.failed_run("abc", "C:\\") == storage, "each forgotten by itself"
    finally:
        await database.close()


def test_the_sentence_says_what_a_storage_needs_and_what_sift_does() -> None:
    assert SAID == (
        "Sift couldn't measure the storage your new folder is on: measuring a drive or share takes at least 2 "
        "files of 17 MB or more. Your files there are read with the usual settings, and Sift tries "
        "again when you add a folder there or run the benchmark."
    )
