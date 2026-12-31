# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a folder that changes location that the library has no row for: each copied, read
back and named without overwriting, or left where it was with the sentence why."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sift.slices.organize import transfer


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    old = tmp_path / "old"
    (old / "inner").mkdir(parents=True)
    (old / "notes.txt").write_text("kept with the folder")
    (old / "inner" / "list.txt").write_text("a list")
    (old / "a.mp4").write_text("has a row")
    new = tmp_path / "new"
    new.mkdir()
    return old, new


def test_every_file_with_no_row_moves_and_a_file_with_one_is_left_alone(
    folders: tuple[Path, Path],
) -> None:
    old, new = folders

    assert _carried(old, new, {"a.mp4"}) == (2, 0, None)

    assert (new / "notes.txt").read_text() == "kept with the folder"
    assert (new / "inner" / "list.txt").read_text() == "a list"
    assert not (old / "notes.txt").exists() and (old / "a.mp4").is_file()
    assert sorted(one.name for one in new.rglob("*")) == ["inner", "list.txt", "notes.txt"]


def test_a_file_already_there_with_the_same_bytes_is_a_stops_work_finished(
    folders: tuple[Path, Path],
) -> None:
    old, new = folders
    (new / "notes.txt").write_text("kept with the folder")

    assert _carried(old, new, {"a.mp4", "inner/list.txt"}) == (1, 0, None)

    assert not (old / "notes.txt").exists()
    assert (new / "notes.txt").read_text() == "kept with the folder"


def test_a_different_file_under_the_same_name_is_never_written_over(
    folders: tuple[Path, Path],
) -> None:
    old, new = folders
    (new / "notes.txt").write_text("somebody else's notes")

    assert _carried(old, new, {"a.mp4", "inner/list.txt"}) == (0, 1, _one("notes.txt"))
    assert (new / "notes.txt").read_text() == "somebody else's notes"
    assert (old / "notes.txt").read_text() == "kept with the folder"


def _carried(old: Path, new: Path, kept: set[str]) -> tuple[int, int, str | None]:
    """How many moved, how many stayed, and what is said of those."""
    moved, stayed = transfer.carry_loose(old, new, "t", kept)
    return moved, stayed.files, stayed.words()


def _one(name: str) -> str:
    return f"1 file wasn't moved. {transfer.name_taken(name)}"


def _changed(source: Path, staging: Path) -> tuple[int, str]:
    staging.write_text("half")
    raise transfer._Changed(source.name)


def _taken(staging: Path, destination: Path) -> None:
    raise FileExistsError(destination)


def _unreadable(source: Path, staging: Path) -> tuple[int, str]:
    raise PermissionError(13, "Access is denied")


#: What goes wrong, what is patched to make it, and the sentence the file stays with.
FAILURES: dict[str, tuple[str, Any, str]] = {
    "a copy that reads back different": (
        "read_back",
        lambda path: (0, "other"),
        transfer.NOT_THE_SAME,
    ),
    "a file that changed while it was copied": ("copy_checked", _changed, transfer.CHANGED),
    "a name taken while it was copied": ("place", _taken, transfer.name_taken("notes.txt")),
    "a file that cannot be read": (
        "copy_checked",
        _unreadable,
        (
            "Sift couldn't copy notes.txt to the destination folder because Sift "
            "doesn't have permission to change the folder, or another app is using the "
            "file."
        ),
    ),
}


@pytest.mark.parametrize("failure", list(FAILURES))
def test_a_file_that_cannot_be_carried_whole_stays_with_its_sentence_and_no_staging_copy(
    failure: str, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = folders
    name, replacement, said = FAILURES[failure]
    monkeypatch.setattr(transfer, name, replacement)

    whole = f"1 file wasn't moved. {said}"
    assert _carried(old, new, {"a.mp4", "inner/list.txt"}) == (0, 1, whole)

    assert (old / "notes.txt").read_text() == "kept with the folder"
    assert list(new.iterdir()) == []


def test_files_that_stay_for_one_reason_are_counted_under_it(
    folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = folders
    monkeypatch.setattr(transfer, "copy_checked", _changed)

    said = f"2 files weren't moved. {transfer.CHANGED}"
    assert _carried(old, new, {"a.mp4"}) == (0, 2, said)
