# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from blake3 import blake3

from sift.kernel import lanes, storage_waits, uncached
from sift.kernel.content.mounts import Storage
from sift.kernel.storage_waits import Abandoned, HeardPath, Waited, between, copy_bytes, heard
from sift.testing.eventually import EVENTUALLY_SECONDS

ALLOWED = 0.2


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch) -> Iterator[threading.Event]:

    def storage(path: Path) -> Storage:
        named = next((one for one in ("here", "there") if one in path.parts), "else")
        return Storage(key=named, remote=False)

    monkeypatch.setattr(lanes, "storage_for", storage)
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", ALLOWED)
    monkeypatch.setattr(lanes, "NO_PROGRESS_SECONDS", ALLOWED)
    event = threading.Event()
    yield event
    event.set()


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    for name in ("here", "there"):
        (tmp_path / name).mkdir()
    return tmp_path / "here" / "a.bin", tmp_path / "there" / "a.bin"


async def _until(done: object) -> None:
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while not done():  # type: ignore[operator]
        assert time.monotonic() < give_up
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("silent", [0, 1])
async def test_only_the_side_that_stopped_is_stuck(
    released: threading.Event,
    files: tuple[Path, Path],
    silent: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held: list[Path] = []
    real = lanes._left_out

    def left_out(path: Path, running: asyncio.Future[Any], *, stuck: bool) -> None:
        if not running.done():
            held.append(path)
        real(path, running, stuck=stuck)

    monkeypatch.setattr(lanes, "_left_out", left_out)

    def copies(*sides: Waited) -> None:
        for side in sides:
            with side:
                pass
        with sides[silent]:
            released.wait(EVENTUALLY_SECONDS)

    with pytest.raises(lanes.StoppedAnswering) as stopped:
        await between(*files, copies)
    name = ("here", "there")[silent]
    assert stopped.value.storage == name
    assert lanes.stuck() == {name: 1}
    assert held == [files[silent]], "a place in the other storage's lane is held for nothing"
    assert await lanes.ask(files[1 - silent], lambda: "answers") == "answers"
    with pytest.raises(lanes.StoppedAnswering):
        await between(*files, lambda *_sides: pytest.fail("begun on a storage that is stuck"))
    released.set()
    await _until(lambda: not lanes.stuck())


async def test_work_that_asks_nothing_is_never_given_up(
    released: threading.Event, files: tuple[Path, Path]
) -> None:
    def hashes(source: Waited, target: Waited) -> str:
        with source, target:
            pass
        time.sleep(4 * ALLOWED)
        return "done"

    assert await between(*files, hashes) == "done"
    assert await heard(files[0], lambda one: hashes(one, Waited())) == "done"
    assert lanes.stuck() == {}


async def test_a_slow_copy_whose_every_read_is_answered_is_never_given_up(
    released: threading.Event, files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = 1.0
    monkeypatch.setattr(lanes, "FIRST_ANSWER_SECONDS", allowed)
    monkeypatch.setattr(lanes, "NO_PROGRESS_SECONDS", allowed)

    def copies(source: Waited, _target: Waited) -> str:
        for _ in range(5):
            with source:
                time.sleep(allowed * 0.3)
        return "copied"

    assert await between(*files, copies) == "copied"
    assert lanes.stuck() == {}


async def test_a_question_after_the_give_up_is_not_asked(
    released: threading.Event, files: tuple[Path, Path]
) -> None:
    after: list[str] = []

    def copies(source: Waited, target: Waited) -> None:
        with source:
            released.wait(EVENTUALLY_SECONDS)
        try:
            with target:
                after.append("written")
        except Abandoned:
            after.append("stopped")
            raise

    with pytest.raises(lanes.StoppedAnswering):
        await between(*files, copies)
    released.set()
    await _until(lambda: after)
    assert after == ["stopped"]


async def test_a_cancel_stops_the_copy_and_marks_nothing_stuck(
    released: threading.Event, files: tuple[Path, Path]
) -> None:
    after: list[str] = []
    asked = threading.Event()

    def copies(source: Waited, target: Waited) -> None:
        with source:
            asked.set()
            released.wait(EVENTUALLY_SECONDS)
        try:
            with target:
                after.append("written")
        except Abandoned:
            after.append("stopped")

    running = asyncio.ensure_future(between(*files, copies))
    await _until(asked.is_set)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert lanes.stuck() == {}
    released.set()
    await _until(lambda: after)
    assert after == ["stopped"]


async def test_what_the_work_answers_or_raises_comes_back(
    released: threading.Event, files: tuple[Path, Path]
) -> None:
    class Ended(BaseException):
        pass

    def ends(*_sides: Waited) -> None:
        raise Ended

    assert await between(*files, lambda *_sides: 7) == 7
    with pytest.raises(Ended):
        await between(*files, ends)


async def test_a_heard_path_asks_through_its_waited(
    released: threading.Event, files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    here, _there = files
    here.write_bytes(b"abcdef" * 1000)
    waited = Waited()
    heard_path = HeardPath(here, waited)
    assert heard_path.stat().st_size == 6000
    assert waited.moved
    assert (heard_path.resolve(), heard_path.name) == (here.resolve(), "a.bin")
    with heard_path.open("rb") as reading:
        assert (reading.seek(6), reading.read(3)) == (6, b"abc")
    beside = heard_path.with_name("b.bin")
    with beside.open("xb") as writing:
        writing.write(b"beside")
    assert (tmp := here.with_name("b.bin")).read_bytes() == b"beside"
    waited.asking = False
    assert os.stat(beside).st_size == tmp.stat().st_size
    assert waited.asking, "a path the system was handed is a question under way"
    with pytest.raises(ValueError, match="as bytes"):
        heard_path.open("wb")
    waited.abandoned = True
    for ask in (
        heard_path.stat,
        heard_path.resolve,
        lambda: heard_path.open("rb"),
        lambda: os.stat(heard_path),
    ):
        with pytest.raises(Abandoned):
            ask()


@pytest.mark.parametrize("extra", [0, 5])
@pytest.mark.parametrize("past", [True, False])
def test_a_digest_is_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: int, past: bool
) -> None:
    monkeypatch.setattr(storage_waits, "PAST_CACHE_STRETCH", 2 * uncached.ALIGN)
    if not past:
        monkeypatch.setattr(uncached, "_range", lambda *_: None)
    whole = b"0123456789abcdef" * (uncached.ALIGN // 4) + b"x" * extra
    path = tmp_path / "a.bin"
    path.write_bytes(whole)
    waited = Waited()
    size, digested, went_past = storage_waits.digest_past_cache(path, waited)
    assert (size, digested) == (len(whole), blake3(whole).hexdigest())
    assert went_past is (past and uncached.AVAILABLE)
    assert storage_waits.digest(path, waited, chunk=4096) == (size, digested)


@pytest.mark.parametrize(("quick", "sizes"), [(60.0, [2, 4, 8]), (0.0, [2, 2, 2, 2, 2, 2, 2])])
def test_a_copy_is_written_out_as_it_goes_and_less_often_on_a_quick_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quick: float, sizes: list[int]
) -> None:
    monkeypatch.setattr(storage_waits, "COPY_CHUNK", 1)
    monkeypatch.setattr(storage_waits, "FLUSH_FIRST", 2)
    monkeypatch.setattr(storage_waits, "QUICK", quick)
    source, target = tmp_path / "from", tmp_path / "to"
    held: list[int] = []
    monkeypatch.setattr(os, "fsync", lambda _fd: held.append(target.stat().st_size - sum(held)))
    source.write_bytes(bytes(range(14)))
    with source.open("rb") as reading, target.open("wb") as writing:
        assert copy_bytes(reading, writing, Waited(), Waited()) == 14
    assert held == sizes and target.read_bytes() == source.read_bytes()


async def test_a_change_that_ends_after_the_give_up_is_undone(
    released: threading.Event, files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    here, _there = files
    here.write_bytes(b"")
    renamed = here.with_name("b.bin")
    said: list[str] = []
    monkeypatch.setattr(storage_waits, "log", SimpleNamespace(info=said.append))

    await storage_waits.or_undone(here, lambda: here.rename(renamed), lambda: said.append("undone"))
    assert renamed.exists() and said == [], "one that ends in time stays"

    def renames() -> None:
        released.wait(EVENTUALLY_SECONDS)
        renamed.rename(here)

    with pytest.raises(lanes.StoppedAnswering):
        await storage_waits.or_undone(renamed, renames, lambda: here.rename(renamed))
    released.set()
    await _until(lambda: said)
    assert said == ["storage.late_change_undone"]
    assert renamed.exists() and not here.exists()


def test_a_drive_that_stopped_answering_is_refused_in_sifts_words() -> None:
    with (
        pytest.raises(storage_waits.DriveSilent) as refused,
        storage_waits.said_when_silent(),
    ):
        raise lanes.StoppedAnswering(Path("there"), "there")
    assert (refused.value.status, refused.value.told()) == (409, storage_waits.NOT_ANSWERING)

    with storage_waits.said_when_silent():
        pass
