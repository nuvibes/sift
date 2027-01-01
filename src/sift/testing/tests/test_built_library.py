# SPDX-License-Identifier: AGPL-3.0-or-later
"""A made library is built once for a size and seed and every ask opens a copy of its own; a build
that fails leaves nothing to copy, and two builds at once leave one whole file."""

from __future__ import annotations

import dataclasses
import hashlib
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from sift.testing import built_library as bl
from sift.testing import fixture_library as made_by
from sift.testing.fixture_library import FixtureLibrary

FILES = 60


@pytest.fixture
def builds(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Every build made, by where it was built."""
    real = made_by.fixture_library
    made: list[Path] = []

    async def counted(
        files: int, seed: int, into: Path, viewer_rows: float = 1.0, one_root: float = 0.0
    ) -> FixtureLibrary:
        made.append(into)
        return await real(files, seed, into, viewer_rows, one_root)

    monkeypatch.setattr(made_by, "fixture_library", counted)
    return made


def _kept(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def _bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _same(one: FixtureLibrary, other: FixtureLibrary) -> bool:
    return dataclasses.replace(one, path=other.path) == other


async def test_a_second_ask_copies_the_first_build(tmp_path: Path, builds: list[Path]) -> None:
    first = await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "one.sqlite3")
    second = await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "two.sqlite3")

    assert len(builds) == 1
    assert first.path == tmp_path / "one.sqlite3" and second.path == tmp_path / "two.sqlite3"
    assert _same(first, second) and first.guests and first.press_files
    assert _bytes(first.path) == _bytes(second.path)


async def test_a_copy_is_the_tests_own(tmp_path: Path, builds: list[Path]) -> None:
    lib = await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "mine.sqlite3")
    kept = tmp_path / f"{bl.kept_as(FILES, 7)}.sqlite3"
    before = _bytes(kept)

    with sqlite3.connect(lib.path) as connection:
        connection.execute("DELETE FROM assets")
    again = await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "theirs.sqlite3")

    assert _bytes(kept) == before
    with sqlite3.connect(again.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone() == (FILES,)
    assert len(builds) == 1


async def test_another_size_seed_or_share_of_rows_is_another_build(
    tmp_path: Path, builds: list[Path]
) -> None:
    for files, seed, rows in (
        (FILES, 7, 1.0),
        (FILES + 20, 7, 1.0),
        (FILES, 3, 1.0),
        (FILES, 7, 0.5),
    ):
        await bl.copy_of_built(tmp_path, files, seed, tmp_path / "library.sqlite3", rows)

    assert len(builds) == 4
    assert len({path.name.rsplit(".", 1)[0] for path in builds}) == 4


async def test_a_build_that_fails_leaves_nothing_to_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, builds: list[Path]
) -> None:
    real = made_by.fixture_library

    async def half(
        files: int, seed: int, into: Path, viewer_rows: float = 1.0, one_root: float = 0.0
    ) -> FixtureLibrary:
        into.write_bytes(b"half a library")
        raise RuntimeError("the build stopped")

    monkeypatch.setattr(made_by, "fixture_library", half)
    with pytest.raises(RuntimeError, match="the build stopped"):
        await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "library.sqlite3")
    assert _kept(tmp_path) == []

    monkeypatch.setattr(made_by, "fixture_library", real)
    lib = await bl.copy_of_built(tmp_path, FILES, 7, tmp_path / "library.sqlite3")
    assert lib.files == FILES


async def test_two_builds_at_once_leave_one_whole_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another worker builds and puts its file in place while this one is still building."""
    real = made_by.fixture_library
    kept = tmp_path / "kept"
    kept.mkdir()
    others: list[FixtureLibrary] = []

    async def overtaken(
        files: int, seed: int, into: Path, viewer_rows: float = 1.0, one_root: float = 0.0
    ) -> FixtureLibrary:
        if not others:
            others.append(
                await real(files, seed, tmp_path / "other.sqlite3", viewer_rows, one_root)
            )
            name = bl.kept_as(files, seed, viewer_rows, one_root)
            (kept / f"{name}.json").write_text(bl._said(others[0]), encoding="utf-8")
            (tmp_path / "other.sqlite3").replace(kept / f"{name}.sqlite3")
        return await real(files, seed, into, viewer_rows, one_root)

    monkeypatch.setattr(made_by, "fixture_library", overtaken)
    lib = await bl.copy_of_built(kept, FILES, 7, tmp_path / "library.sqlite3")

    name = bl.kept_as(FILES, 7)
    assert _kept(kept) == [f"{name}.json", f"{name}.sqlite3"]
    assert _same(dataclasses.replace(lib, build_seconds=others[0].build_seconds), others[0])
    with sqlite3.connect(lib.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM assets").fetchone() == (FILES,)


async def test_a_build_being_read_is_kept_and_the_later_one_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, own = tmp_path / "kept.sqlite3", tmp_path / "own.sqlite3"
    kept.write_bytes(b"the first, whole")
    own.write_bytes(b"the second, whole")

    def refused(source: Path, target: Path) -> None:
        raise PermissionError("being read")

    monkeypatch.setattr(os, "replace", refused)
    bl._put(own, kept)
    assert kept.read_bytes() == b"the first, whole" and not own.exists()

    kept.unlink()
    own.write_bytes(b"the second, whole")
    with pytest.raises(PermissionError):
        bl._put(own, kept)


def test_the_builds_are_kept_beside_every_workers_folder(tmp_path: Path) -> None:
    base = tmp_path / "run" / "popen-gw1"
    base.mkdir(parents=True)
    assert bl.kept_folder(SimpleNamespace(workerinput={}), base) == tmp_path / "run" / bl.KEPT  # type: ignore[arg-type]
    alone = tmp_path / "alone"
    alone.mkdir()

    assert bl.kept_folder(SimpleNamespace(), alone) == alone / bl.KEPT  # type: ignore[arg-type]
