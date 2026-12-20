# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which storage a folder is on, asked of the system once per storage rather than once per folder."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.kernel import storage_memory
from sift.kernel.content.mounts import Storage

#: What the stand-in system says of a path, where a test sets it; its drive, local, otherwise.
ANSWERS: dict[str, Storage] = {}


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Path]]:
    """Every folder the system is asked about."""
    said: list[Path] = []

    def storage_of_known(path: Path) -> tuple[Storage, bool]:
        said.append(path)
        return ANSWERS.get(str(path), Storage(key=path.anchor, remote=False)), True

    monkeypatch.setattr(storage_memory, "storage_of_known", storage_of_known)
    storage_memory.forget()
    yield said
    storage_memory.forget()
    ANSWERS.clear()


def _walk(root: Path, folders: int) -> list[Path]:
    made = [root / f"{n // 100:02d}" / f"{n:04d}" for n in range(folders)]
    for one in made:
        one.mkdir(parents=True)
    return made


def test_a_second_folder_on_the_same_storage_asks_the_system_nothing(
    tmp_path: Path, asked: list[Path]
) -> None:
    folders = _walk(tmp_path / "library", 1000)

    first = storage_memory.storage_of_folder(str(folders[0]))
    asked_once = len(asked)

    assert all(storage_memory.storage_of_folder(str(one)) == first for one in folders)
    assert asked_once == 1 and len(asked) == 1


def test_a_folder_that_is_a_link_is_asked_of_the_system_itself(
    tmp_path: Path, asked: list[Path]
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    linked = tmp_path / "linked"
    try:
        os.symlink(elsewhere, linked, target_is_directory=True)
    except OSError:
        # A junction needs no privilege on Windows, where a symbolic link does.
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(elsewhere), str(linked))

    storage_memory.storage_of_folder(str(tmp_path))
    storage_memory.storage_of_folder(str(linked))

    assert asked[-1] == linked


def test_a_share_mapped_again_is_seen_again_once_the_answer_is_old(
    tmp_path: Path, asked: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    anchor = Path(tmp_path.anchor)
    ANSWERS[str(anchor)] = Storage(key="\\\\nas\\first\\", remote=True)
    folder = tmp_path / "photos"

    assert storage_memory.storage_of_folder(str(folder)).key == "\\\\nas\\first\\"
    ANSWERS[str(anchor)] = Storage(key="\\\\nas\\second\\", remote=True)
    assert storage_memory.storage_of_folder(str(folder)).key == "\\\\nas\\first\\"

    monkeypatch.setattr(storage_memory, "KEPT_SECONDS", 0.0)
    assert storage_memory.storage_of_folder(str(folder)).key == "\\\\nas\\second\\"


def test_an_answer_the_system_could_not_give_is_never_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[Path] = []

    def unknown(path: Path) -> tuple[Storage, bool]:
        said.append(path)
        return Storage(key=path.anchor, remote=False), False

    monkeypatch.setattr(storage_memory, "storage_of_known", unknown)
    storage_memory.forget()

    storage_memory.storage_of_folder(str(tmp_path))
    storage_memory.storage_of_folder(str(tmp_path))

    assert said.count(Path(tmp_path.anchor)) == 2
    storage_memory.forget()


async def test_async_code_learns_a_folder_on_a_thread_and_reads_it_kept_after(
    tmp_path: Path, asked: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    threads: list[str] = []
    counted = storage_memory.storage_of_known  # type: ignore[attr-defined]

    def on_which(path: Path) -> tuple[Storage, bool]:
        threads.append(threading.current_thread().name)
        return counted(path)

    monkeypatch.setattr(storage_memory, "storage_of_known", on_which)

    await storage_memory.learn(str(tmp_path))
    await storage_memory.learn(str(tmp_path))
    storage_memory.storage_of_folder(str(tmp_path))

    assert len(threads) == 1 and threads[0] != threading.main_thread().name


@pytest.mark.parametrize("door", ["reading", "watching"])
async def test_a_read_through_the_lanes_never_asks_the_system_on_the_loop(
    tmp_path: Path, asked: list[Path], monkeypatch: pytest.MonkeyPatch, door: str
) -> None:
    import threading

    from sift.kernel import lanes

    threads: list[str] = []
    counted = storage_memory.storage_of_known  # type: ignore[attr-defined]

    def on_which(path: Path) -> tuple[Storage, bool]:
        threads.append(threading.current_thread().name)
        return counted(path)

    monkeypatch.setattr(storage_memory, "storage_of_known", on_which)
    lanes.install(lanes.StorageLanes(seek_penalty=lambda _storage: False))
    try:
        async with getattr(lanes, door)(tmp_path / "a.jpg"):
            pass
    finally:
        lanes.install(None)

    assert threads and threading.main_thread().name not in threads


def test_the_memory_starts_again_once_it_is_full(
    tmp_path: Path, asked: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage_memory, "_KEPT_MOST", 3)
    folders = _walk(tmp_path / "library", 6)

    for one in folders:
        storage_memory.storage_of_folder(str(one))

    assert len(storage_memory._KEPT) <= 3
    assert storage_memory.storage_of_folder(str(folders[-1])) == Storage(
        key=folders[-1].anchor, remote=False
    )


def test_a_folder_that_is_not_there_is_asked_of_the_system_itself(
    tmp_path: Path, asked: list[Path]
) -> None:
    """Nothing can be told from a folder that cannot be looked at, so its parent's answer is not
    taken for it."""
    storage_memory.storage_of_folder(str(tmp_path))
    before = len(asked)
    gone = tmp_path / "gone"

    assert storage_memory.storage_of_folder(str(gone)) == Storage(key=gone.anchor, remote=False)
    assert asked[before:] == [gone]


def test_a_folder_on_another_device_than_its_parent_is_asked_of_the_system_itself(
    tmp_path: Path, asked: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mount point: the folder is there, is no link, and is another volume all the same."""
    mounted = tmp_path / "mounted"
    mounted.mkdir()
    storage_memory.storage_of_folder(str(tmp_path))
    before = len(asked)
    real = os.lstat

    def lstat(path: object) -> object:
        found = real(path)  # type: ignore[arg-type]
        if Path(str(path)) != mounted:
            return found
        return SimpleNamespace(st_mode=found.st_mode, st_dev=found.st_dev + 1, st_file_attributes=0)

    monkeypatch.setattr(os, "lstat", lstat)

    storage_memory.storage_of_folder(str(mounted))

    assert asked[before:] == [mounted]
