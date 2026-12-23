# SPDX-License-Identifier: AGPL-3.0-or-later
"""A moved file's copy is read back from its disk, past this machine's cache, before it is named:
a check answered from memory would compare the copy with itself."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from blake3 import blake3

from sift.kernel import uncached
from sift.kernel.storage_waits import Waited, digest_past_cache
from sift.slices.organize import transfer

windows = pytest.mark.skipif(sys.platform != "win32", reason="the unbuffered open is Windows'")


def test_a_whole_file_reads_back_with_its_size_and_digest_past_the_cache(tmp_path: Path) -> None:
    # Two whole stretches and a short one, so the last read ends off the boundary.
    body = bytes(range(256)) * 80
    path = tmp_path / "copy.bin"
    path.write_bytes(body)

    size, digested, past = uncached.digest(path, stretch=8192)

    assert (size, digested) == (len(body), blake3(body).hexdigest())
    assert past is (sys.platform == "win32" or uncached.AVAILABLE)


def test_an_empty_file_reads_back_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    assert uncached.digest(path)[:2] == (0, blake3(b"").hexdigest())


class _Refusing:
    """A system that will not open the file unbuffered, or will not read it once open."""

    def __init__(self, *, opens: bool) -> None:
        self.opens = opens
        self.closed = 0

    def CreateFileW(self, *_args: Any) -> int | None:
        return 7 if self.opens else None

    def ReadFile(self, *_args: Any) -> int:
        return 0

    def CloseHandle(self, _handle: int) -> int:
        self.closed += 1
        return 1


@windows
def test_where_the_file_cannot_be_opened_past_the_cache_an_ordinary_read_answers_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"share")
    monkeypatch.setattr(uncached, "kernel32", lambda: _Refusing(opens=False))

    assert uncached.digest(path) == (5, blake3(b"share").hexdigest(), False)


@windows
def test_a_read_that_fails_part_way_is_a_failure_not_an_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"share")
    system = _Refusing(opens=True)
    monkeypatch.setattr(uncached, "kernel32", lambda: system)

    with pytest.raises(OSError):
        uncached.digest(path)
    assert system.closed == 1


def test_the_read_back_of_a_move_goes_past_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"moved")
    asked: list[Path] = []

    def spied(where: Path, side: Waited) -> tuple[int, str, bool]:
        asked.append(where)
        return digest_past_cache(where, side)

    monkeypatch.setattr("sift.slices.organize.transfer.digest_past_cache", spied)

    assert transfer.read_back(path) == (5, blake3(b"moved").hexdigest())
    assert asked == [path]


def test_a_read_back_the_cache_answered_is_still_an_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"moved")
    monkeypatch.setattr(
        "sift.slices.organize.transfer.digest_past_cache", lambda where, side: (5, "d", False)
    )
    assert transfer.read_back(path) == (5, "d")


class _Seeks(_Refusing):
    """A system that opens the file unbuffered and moves where it is asked, then will not read."""

    def SetFilePointerEx(self, *_args: Any) -> int:
        return 1


class _NoSeek(_Refusing):
    """A system that opens the file unbuffered and will not move to where the tail starts."""

    def SetFilePointerEx(self, *_args: Any) -> int:
        return 0


@windows
def test_where_the_ends_cannot_be_read_past_the_cache_an_ordinary_read_answers_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"share")
    monkeypatch.setattr(uncached, "kernel32", lambda: _Refusing(opens=False))

    assert uncached.ends(path) == (5, b"share", b"share", False)


@windows
@pytest.mark.parametrize("system", [_Seeks(opens=True), _NoSeek(opens=True)])
def test_an_end_that_fails_to_read_is_a_failure_not_an_answer(
    system: _Refusing, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "copy.bin"
    path.write_bytes(b"share")
    monkeypatch.setattr(uncached, "kernel32", lambda: system)

    with pytest.raises(OSError):
        uncached.ends(path)
    assert system.closed == 1


@pytest.mark.parametrize(("copy", "right"), [(b"moved", True), (b"mover", False)])
def test_ends_the_cache_answered_still_judge_the_copy(
    copy: bytes, right: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"moved")
    staging = tmp_path / "staging.bin"
    staging.write_bytes(copy)
    monkeypatch.setattr(uncached, "ends", lambda where: (5, copy, copy, False))

    assert transfer.copy_is_right(staging, source, 5, "unread", whole=False) is right
